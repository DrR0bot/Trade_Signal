"""Project paths and settings loaded from .env."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "db" / "trade_signal.sqlite"
ALERTS_FILE = ROOT / "data" / "alerts.txt"
LOG_DIR = ROOT / "logs"
STOP_FILE = ROOT / "data" / "STOP"  # while this file exists, the trader buys nothing new

PLACEHOLDER_USER_AGENT = "Your Name your@email.com"
DEFAULT_NTFY_SERVER = "https://ntfy.sh"


@dataclass(frozen=True)
class Settings:
    sec_user_agent: str
    ntfy_topic: str
    ntfy_server: str = DEFAULT_NTFY_SERVER
    alpaca_api_key: str = ""
    alpaca_secret_key: str = ""

    def sec_user_agent_problem(self) -> str | None:
        """Return why the SEC contact is unusable, or None if it is fine."""
        if not self.sec_user_agent:
            return "SEC_USER_AGENT is not set in .env (see .env.example)."
        if self.sec_user_agent == PLACEHOLDER_USER_AGENT or "@" not in self.sec_user_agent:
            return "SEC_USER_AGENT in .env must be your own name and contact email."
        return None


def load_settings(env_file: Path | None = None) -> Settings:
    load_dotenv(env_file or ROOT / ".env")
    return Settings(
        sec_user_agent=os.getenv("SEC_USER_AGENT", "").strip(),
        ntfy_topic=os.getenv("NTFY_TOPIC", "").strip(),
        ntfy_server=os.getenv("NTFY_SERVER", "").strip() or DEFAULT_NTFY_SERVER,
        alpaca_api_key=os.getenv("ALPACA_API_KEY", "").strip(),
        alpaca_secret_key=os.getenv("ALPACA_SECRET_KEY", "").strip(),
    )
