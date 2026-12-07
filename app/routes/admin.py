"""Admin API: create bots, edit branding, manage documents, read stats.

- `POST /api/admin/bots` needs the master key (`X-Master-Key`).
- Every other route needs that bot's admin key (`X-Admin-Key`), checked by
  `auth.require_bot_admin`, which also loads the bot.

These routes have no CORS headers, so browsers only allow them from the
admin dashboard on the same origin.
"""

from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field, field_validator

from app import db
from app.auth import require_bot_admin, require_master_key
from app.bots import create_bot_with_keys, is_valid_origin, normalize_origin, public_bot_view
from app.config import get_settings
from app.rag.ingest import check_file_allowed, ingest_document, safe_filename, upload_path
from app.rag.vectorstore import delete_document_vectors

router = APIRouter(prefix="/api/admin")

HEX_COLOR = r"^#[0-9A-Fa-f]{6}$"


class BotSettings(BaseModel):
    """Editable bot fields. On PATCH, only the fields actually sent are changed."""

    name: str | None = Field(default=None, min_length=1, max_length=80)
    brand_color: str | None = Field(default=None, pattern=HEX_COLOR)
    logo_url: str | None = Field(default=None, max_length=500)
    welcome_message: str | None = Field(default=None, min_length=1, max_length=500)
    allowed_origins: list[str] | None = None

    @field_validator("logo_url")
    @classmethod
    def check_logo_url(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        value = value.strip()
        if not value.startswith(("https://", "http://")):
            raise ValueError("logo_url must start with http:// or https://")
        return value

    @field_validator("allowed_origins")
    @classmethod
    def check_origins(cls, origins: list[str] | None) -> list[str] | None:
        if origins is None:
            return None
        cleaned = [normalize_origin(origin) for origin in origins if origin.strip()]
        for origin in cleaned:
            if not is_valid_origin(origin):
                raise ValueError(f"'{origin}' is not an origin like https://example.com")
        return sorted(set(cleaned))


class NewBot(BotSettings):
    name: str = Field(min_length=1, max_length=80)


# ---------- bots ----------

@router.post("/bots", dependencies=[Depends(require_master_key)], status_code=201)
def create_bot(new_bot: NewBot) -> dict:
    """Create a bot. The raw admin key is in this response only; it is never shown again."""
    fields = new_bot.model_dump(exclude_none=True)
    bot, admin_key = create_bot_with_keys(**fields)
    return {**public_bot_view(bot), "admin_key": admin_key}


@router.get("/bots/{bot_id}")
def get_bot(bot: dict = Depends(require_bot_admin)) -> dict:
    return {**public_bot_view(bot), "max_upload_mb": get_settings().max_upload_mb}


@router.patch("/bots/{bot_id}")
def update_bot(changes: BotSettings, bot: dict = Depends(require_bot_admin)) -> dict:
    updated = db.update_bot(bot["id"], changes.model_dump(exclude_unset=True))
    return public_bot_view(updated)


# ---------- documents ----------

@router.post("/bots/{bot_id}/documents", status_code=202)
def upload_documents(
    background_tasks: BackgroundTasks,
    files: list[UploadFile] = File(...),
    bot: dict = Depends(require_bot_admin),
) -> list[dict]:
    """Validate every file first; if all are fine, save them and ingest in the background."""
    max_bytes = get_settings().max_upload_mb * 1024 * 1024
    accepted: list[tuple[str, bytes]] = []
    errors: list[str] = []

    for upload in files:
        filename = safe_filename(upload.filename or "")
        content = upload.file.read(max_bytes + 1)  # read one byte past the limit to detect oversize files
        try:
            check_file_allowed(filename, len(content))
            if not content:
                raise ValueError("File is empty")
            accepted.append((filename, content))
        except ValueError as error:
            errors.append(f"{filename}: {error}")

    if errors:
        raise HTTPException(status_code=400, detail="; ".join(errors))

    documents = []
    for filename, content in accepted:
        document = db.create_document(bot["id"], filename)
        path = upload_path(bot["id"], document["id"], filename)
        path.write_bytes(content)
        background_tasks.add_task(ingest_document, bot["id"], document["id"], path, filename)
        documents.append(document)
    return documents


@router.get("/bots/{bot_id}/documents")
def list_documents(bot: dict = Depends(require_bot_admin)) -> list[dict]:
    return db.list_documents(bot["id"])


@router.delete("/bots/{bot_id}/documents/{document_id}", status_code=204)
def delete_document(document_id: str, bot: dict = Depends(require_bot_admin)) -> None:
    """Delete the document row, its vectors in Chroma, and the stored file."""
    document = db.get_document(document_id)
    if document is None or document["bot_id"] != bot["id"]:
        raise HTTPException(status_code=404, detail="Document not found.")

    delete_document_vectors(bot["id"], document_id)
    stored_file = upload_path(bot["id"], document_id, document["filename"])
    Path(stored_file).unlink(missing_ok=True)
    db.delete_document(document_id)


# ---------- stats ----------

@router.get("/bots/{bot_id}/stats")
def get_stats(bot: dict = Depends(require_bot_admin)) -> dict:
    return db.get_chat_stats(bot["id"])
