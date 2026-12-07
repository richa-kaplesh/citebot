"""FastAPI application: creates the app, prepares the database, and wires up
routes, CORS and the static pages.

Run locally with:  uvicorn app.main:app --reload

CORS: only the public endpoints the widget calls from other websites get
`Access-Control-Allow-Origin: *`. The real gate for chat is the per-bot origin
check in `routes/chat.py`. Admin routes get no CORS headers, so browsers only
allow them from our own pages.
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import PROJECT_ROOT
from app.db import init_db
from app.routes import admin, chat, widget

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

STATIC_DIR = PROJECT_ROOT / "static"
PUBLIC_CORS_PATHS = {"/api/chat", "/api/widget/config", "/widget.js"}


class PublicCORSMiddleware:
    """Apply permissive CORS to the public widget paths only."""

    def __init__(self, app) -> None:
        self.app = app
        self.cors_app = CORSMiddleware(
            app, allow_origins=["*"], allow_methods=["GET", "POST"], allow_headers=["Content-Type"]
        )

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http" and scope["path"] in PUBLIC_CORS_PATHS:
            await self.cors_app(scope, receive, send)
        else:
            await self.app(scope, receive, send)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(title="CiteBot", version="1.0.0", lifespan=lifespan)
app.add_middleware(PublicCORSMiddleware)
app.include_router(chat.router)
app.include_router(admin.router)
app.include_router(widget.router)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/widget.js", include_in_schema=False)
def widget_js() -> FileResponse:
    return FileResponse(
        STATIC_DIR / "widget.js",
        media_type="application/javascript",
        headers={"Cache-Control": "public, max-age=300"},
    )


@app.get("/admin", include_in_schema=False)
def admin_page() -> FileResponse:
    return FileResponse(STATIC_DIR / "admin" / "index.html")


@app.get("/", include_in_schema=False)
def landing_page() -> FileResponse:
    return FileResponse(STATIC_DIR / "landing" / "index.html")
