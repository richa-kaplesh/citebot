"""Answer generation with Groq, plus citation parsing.

Steps:
1. Number the retrieved chunks [1]..[n] and put them in the prompt with their
   file name and page.
2. Ask the LLM (temperature 0.1) to answer from that context only.
3. Parse the `[n]` markers in the reply, keep only citations that point at a
   real chunk, and renumber them 1..k in order of first appearance.
"""

import logging
import re
from functools import lru_cache

from groq import Groq

from app.config import get_settings
from app.rag.prompts import FALLBACK_ANSWER, SYSTEM_PROMPT, USER_PROMPT_TEMPLATE
from app.rag.retriever import RetrievedChunk

logger = logging.getLogger(__name__)

HISTORY_TURNS_FOR_LLM = 4   # each turn is one {role, content} message
SNIPPET_LENGTH = 200
TEMPERATURE = 0.1
# Reasoning models (gpt-oss) spend tokens "thinking" before they answer, and those
# count toward this cap, so it is set well above the length of a short answer.
MAX_COMPLETION_TOKENS = 2048
REASONING_MODEL_PREFIXES = ("openai/gpt-oss",)

# Matches "[1]" and also "[1, 3]". Some models (e.g. gpt-oss) write full-width
# brackets like "【1】", so those are accepted too and rewritten as "[1]".
CITATION_MARKER = re.compile(r"[\[【](\d+(?:\s*,\s*\d+)*)[\]】]")


def generate_answer(question: str, chunks: list[RetrievedChunk], history: list[dict]) -> dict:
    """Return `{"answer", "citations", "answered"}` for a question and its context chunks."""
    messages = build_messages(question, chunks, history)
    raw_answer = call_llm(messages)
    if is_fallback(raw_answer):
        return {"answer": FALLBACK_ANSWER, "citations": [], "answered": False}
    answer, citations = parse_citations(raw_answer, chunks)
    return {"answer": answer, "citations": citations, "answered": True}


def build_context(chunks: list[RetrievedChunk]) -> str:
    """Format chunks as numbered passages the model can cite."""
    return "\n\n".join(
        f"[{number}] (source: {chunk.filename}, page {chunk.page})\n{chunk.text}"
        for number, chunk in enumerate(chunks, start=1)
    )


def build_messages(question: str, chunks: list[RetrievedChunk], history: list[dict]) -> list[dict]:
    """System prompt, the last few conversation turns, then the context + question."""
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    for turn in history[-HISTORY_TURNS_FOR_LLM:]:
        # Only user/assistant roles are accepted, so a visitor can't inject a system message.
        if turn.get("role") in ("user", "assistant"):
            messages.append({"role": turn["role"], "content": str(turn.get("content", ""))})
    user_prompt = USER_PROMPT_TEMPLATE.format(context=build_context(chunks), question=question)
    messages.append({"role": "user", "content": user_prompt})
    return messages


@lru_cache(maxsize=1)
def _groq_client() -> Groq:
    api_key = get_settings().groq_api_key
    if not api_key:
        raise RuntimeError("GROQ_API_KEY is not set. Add it to your .env file.")
    return Groq(api_key=api_key)


def call_llm(messages: list[dict]) -> str:
    """Send the messages to Groq and return the reply text. Mocked in tests."""
    model = get_settings().groq_model
    options = {}
    if model.startswith(REASONING_MODEL_PREFIXES):
        options["reasoning_effort"] = "low"  # enough for "answer from these passages"; fast and cheap
    response = _groq_client().chat.completions.create(
        model=model,
        messages=messages,
        temperature=TEMPERATURE,
        max_completion_tokens=MAX_COMPLETION_TOKENS,
        **options,
    )
    answer = (response.choices[0].message.content or "").strip()
    if not answer:
        logger.warning("Empty reply from %s (finish_reason=%s)", model, response.choices[0].finish_reason)
    return answer


def is_fallback(answer: str) -> bool:
    """True if the model said the answer isn't in the documents."""
    core = FALLBACK_ANSWER.split(".")[0].lower()  # "i couldn't find that in the provided documents"
    normalized = answer.lower().replace("’", "'")
    return not answer.strip() or core in normalized


def parse_citations(answer: str, chunks: list[RetrievedChunk]) -> tuple[str, list[dict]]:
    """Renumber `[n]` markers to 1..k in order of use and build the citation list.

    Markers that don't point at a provided chunk (e.g. `[9]` with 5 chunks) are removed.
    """
    new_number_for: dict[int, int] = {}   # original chunk number -> new citation number

    def renumber(match: re.Match) -> str:
        markers = []
        for part in match.group(1).split(","):
            original = int(part)
            if not 1 <= original <= len(chunks):
                continue
            if original not in new_number_for:
                new_number_for[original] = len(new_number_for) + 1
            markers.append(f"[{new_number_for[original]}]")
        return "".join(markers)

    renumbered = CITATION_MARKER.sub(renumber, answer)
    renumbered = re.sub(r"[ \t]+([.,;:!?])", r"\1", renumbered).strip()  # tidy "word ." left by removed markers

    citations = []
    for original, new_number in sorted(new_number_for.items(), key=lambda item: item[1]):
        chunk = chunks[original - 1]
        citations.append(
            {
                "n": new_number,
                "filename": chunk.filename,
                "page": chunk.page,
                "snippet": snippet_text(chunk.text),
            }
        )
    return renumbered, citations


def snippet_text(text: str) -> str:
    """First ~200 characters of a chunk as one tidy line (no Markdown heading marks)."""
    text = re.sub(r"(?m)^#+\s*", "", text)
    return " ".join(text.split())[:SNIPPET_LENGTH]
