"""Application settings, loaded from environment variables and the `.env` file.

Every tunable value (API keys, model names, chunk sizes, thresholds) lives here so
that no secret or magic number is hard-coded elsewhere. Use `get_settings()` to
read them; the result is cached for the lifetime of the process.
"""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """All configuration values, with the defaults from `.env.example`."""

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    master_admin_key: str = "change-me"
    embed_model: str = "BAAI/bge-small-en-v1.5"
    data_dir: Path = Path("./data")
    top_k: int = 5
    min_relevance: float = 0.50
    chunk_size: int = 800
    chunk_overlap: int = 150
    max_upload_mb: int = 20
    rate_limit_per_min: int = 20
    public_base_url: str = "http://localhost:8000"
    demo_mode: bool = False

    @property
    def data_path(self) -> Path:
        """Absolute data directory. Relative paths are resolved from the project root."""
        path = self.data_dir
        return path if path.is_absolute() else (PROJECT_ROOT / path).resolve()

    @property
    def db_path(self) -> Path:
        return self.data_path / "app.db"

    @property
    def chroma_path(self) -> Path:
        return self.data_path / "chroma"


@lru_cache
def get_settings() -> Settings:
    """Return the cached settings object (call `get_settings.cache_clear()` in tests)."""
    return Settings()
