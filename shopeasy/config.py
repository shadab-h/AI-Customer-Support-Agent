"""Central configuration, read from environment variables / .env."""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


def _path(env_name: str, default: str) -> Path:
    p = Path(os.getenv(env_name, default))
    return p if p.is_absolute() else PROJECT_ROOT / p


@dataclass(frozen=True)
class Settings:
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "")
    model: str = os.getenv("MODEL", "gemini-3.5-flash-lite")
    max_tool_iterations: int = int(os.getenv("MAX_TOOL_ITERATIONS", "8"))

    orders_file: Path = _path("ORDERS_FILE", "data/orders.json")
    returns_file: Path = _path("RETURNS_FILE", "data/returns.json")
    policies_dir: Path = _path("POLICIES_DIR", "data/policies")
    log_dir: Path = _path("LOG_DIR", "logs")

    embedding_model: str = os.getenv("EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5")
    rag_top_k: int = int(os.getenv("RAG_TOP_K", "3"))

    today_date: str = os.getenv("TODAY_DATE", "2026-12-20")

    def today(self) -> date:
        """'Today' as used for return-window maths. Configurable via TODAY_DATE."""
        return date.fromisoformat(self.today_date) if self.today_date else date.today()


settings = Settings()
