"""
config.py — environment & constants
"""
from __future__ import annotations

import os
import logging
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)

DB_PATH = DATA_DIR / "firebase_links.db"
SESSION_FILE = DATA_DIR / "user.session"          # fallback file session
STRING_SESSION_ENV = "TELETHON_SESSION"


@dataclass(frozen=True)
class Settings:
    api_id: int
    api_hash: str
    bot_token: str
    admin_id: int
    telethon_session: str | None
    fernet_key: str | None
    log_level: str
    db_path: Path = DB_PATH

    @classmethod
    def from_env(cls) -> "Settings":
        api_id = os.getenv("API_ID", "").strip()
        api_hash = os.getenv("API_HASH", "").strip()
        bot_token = os.getenv("BOT_TOKEN", "").strip()
        admin_id = os.getenv("ADMIN_ID", "").strip()

        missing = []
        if not api_id:
            missing.append("API_ID")
        if not api_hash:
            missing.append("API_HASH")
        if not bot_token:
            missing.append("BOT_TOKEN")
        if not admin_id:
            missing.append("ADMIN_ID")
        if missing:
            raise RuntimeError(f"Missing required env vars: {', '.join(missing)}")

        return cls(
            api_id=int(api_id),
            api_hash=api_hash,
            bot_token=bot_token,
            admin_id=int(admin_id),
            telethon_session=os.getenv(STRING_SESSION_ENV, "").strip() or None,
            fernet_key=os.getenv("FERNET_KEY", "").strip() or None,
            log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
        )


def setup_logging(level: str = "INFO") -> None:
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    # quiet noisy libs
    logging.getLogger("telethon").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
