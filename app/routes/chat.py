"""Public chat endpoint: `POST /api/chat`.

The website widget sends `{public_key, message, history}` and gets back
`{answer, citations, answered}`. Before answering, the request must pass:
1. the bot exists (404 otherwise);
2. the browser's `Origin` is in the bot's allowed_origins (403 otherwise; skipped
   when the list is empty, and our own site is always allowed for the admin
   preview and the demo page);
3. the visitor is under the rate limit for this bot (429 otherwise).
"""

import logging
from typing import Literal

import groq
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app import db
from app.bots import normalize_origin
from app.config import get_settings
from app.rag.pipeline import answer_question
from app.ratelimit import chat_limiter

logger = logging.getLogger(__name__)
router = APIRouter()

MAX_MESSAGE_CHARS = 1000
MAX_HISTORY_TURNS = 8
RATE_LIMIT_MESSAGE = "You're sending messages a little too fast. Please wait a moment and try again."
ORIGIN_MESSAGE = "This chat isn't enabled for this website."
BUSY_MESSAGE = "The assistant is busy right now. Please try again in a minute."


class HistoryTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=4000)


class ChatRequest(BaseModel):
    public_key: str
    message: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)
    history: list[HistoryTurn] = []


class Citation(BaseModel):
    n: int
    filename: str
    page: int
    snippet: str


class ChatResponse(BaseModel):
    answer: str
    citations: list[Citation]
    answered: bool


def origin_allowed(bot: dict, request: Request) -> bool:
    """True if the request's Origin may use this bot."""
    allowed = set(bot["allowed_origins"])
    if not allowed:
        return True  # empty list = any origin (development only)
    own_origins = {
        normalize_origin(get_settings().public_base_url),
        normalize_origin(str(request.base_url)),
    }
    origin = normalize_origin(request.headers.get("origin", ""))
    return origin in allowed or origin in own_origins


def client_ip(request: Request) -> str:
    # Behind a proxy, run uvicorn with --proxy-headers so this is the visitor's real IP.
    return request.client.host if request.client else "unknown"


@router.post("/api/chat", response_model=ChatResponse)
def chat(body: ChatRequest, request: Request) -> dict:
    """Answer one visitor message. A sync def, so FastAPI runs it in a worker thread
    (embedding and the Groq call are blocking)."""
    bot = db.get_bot_by_public_key(body.public_key)
    if bot is None:
        raise HTTPException(status_code=404, detail="Unknown bot key.")
    if not origin_allowed(bot, request):
        raise HTTPException(status_code=403, detail=ORIGIN_MESSAGE)
    limit = get_settings().rate_limit_per_min
    if not chat_limiter.allow(f"{body.public_key}|{client_ip(request)}", limit):
        raise HTTPException(status_code=429, detail=RATE_LIMIT_MESSAGE)

    message = body.message.strip()
    if not message:
        raise HTTPException(status_code=422, detail="Message is empty.")

    history = [turn.model_dump() for turn in body.history[-MAX_HISTORY_TURNS:]]
    try:
        return answer_question(bot, message, history)
    except groq.RateLimitError:
        logger.warning("Groq rate limit reached for bot %s", bot["id"])
        raise HTTPException(status_code=503, detail=BUSY_MESSAGE)
    except Exception:
        logger.exception("Chat failed for bot %s", bot["id"])
        raise HTTPException(
            status_code=502, detail="Sorry, the assistant is unavailable right now. Please try again."
        )
