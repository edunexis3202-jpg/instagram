"""Configuration management for InstaWingman AI."""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from pathlib import Path
from dotenv import load_dotenv


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_int(value: str | None, default: int) -> int:
    if value is None or not value.strip():
        return default
    return int(value.strip())


def _parse_float(value: str | None, default: float) -> float:
    if value is None or not value.strip():
        return default
    return float(value.strip())


def _parse_csv(value: str | None, default: list[str]) -> list[str]:
    if value is None or not value.strip():
        return list(default)
    items = [item.strip().lstrip("#") for item in value.split(",") if item.strip()]
    return items or list(default)


def _parse_int_csv(value: str | None, default: list[int]) -> list[int]:
    if value is None or not value.strip():
        return list(default)
    items: list[int] = []
    for part in value.split(","):
        part = part.strip()
        if part:
            items.append(int(part))
    return items or list(default)


@dataclass
class Settings:
    """Runtime settings loaded from environment variables or defaults."""

    ig_username: str = ""
    ig_password: str = ""
    ig_session_id: str = ""
    ig_verification_code: str = ""
    target_username: str = ""
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    persona_name: str = "Rishi"
    style_examples_file: str = "data/style_examples.json"

    interest_hashtags: list[str] = field(
        default_factory=lambda: [
            "bestfriendmemes",
            "friendshipreels",
            "bestfriendgoals",
            "friendshipmemes",
            "bestfriendsforever",
            "relatablereels",
            "funnycats",
            "indianmemes",
            "engineeringmemes",
            "codingmemes",
            "techhumor",
            "btechmemes",
            "programmerhumor",
            "techreels",
        ]
    )

    active_start_hour: int = 8
    active_end_hour: int = 23
    instant_start_hour: int = 8
    instant_end_hour: int = 21
    daily_reel_start_hour: int = 8
    daily_reel_end_hour: int = 22
    daily_reel_cap: int = 55
    daily_cap_min: int = 45
    daily_cap_max: int = 62
    min_reel_interval_sec: int = 35
    peak_reel_hours: list[int] = field(default_factory=lambda: [8, 13, 14, 20])
    peak_reel_interval_sec: int = 35
    peak_interval_min_sec: int = 25
    peak_interval_max_sec: int = 65
    peak_hourly_cap: int = 15
    peak_hourly_min: int = 11
    peak_hourly_max: int = 21
    offpeak_daily_cap: int = 0
    mutual_reel_window_sec: int = 600

    instant_reply_min_sec: int = 2
    instant_reply_max_sec: int = 8
    min_reply_delay_sec: int = 20
    max_reply_delay_sec: int = 60
    busy_delay_prob: float = 0.05
    busy_min_delay_sec: int = 90
    busy_max_delay_sec: int = 180
    fast_reply_min_sec: int = 5
    fast_reply_max_sec: int = 15
    active_chat_window_sec: int = 300
    poll_min_sec: int = 12
    poll_max_sec: int = 25
    active_poll_min_sec: int = 8
    active_poll_max_sec: int = 16

    session_file: str = "ig_session.json"
    db_file: str = "wingman.db"
    dry_run: bool = False
    startup_sync_amount: int = 120
    sync_token: str = ""

    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    daily_report_hour: int = 22
    dashboard_port: int = 8080

    @classmethod
    def from_env(cls, env_path: str | Path | None = None) -> "Settings":
        """Load settings from `.env` (if present) and process environment."""
        if env_path is not None:
            load_dotenv(dotenv_path=env_path, override=False)
        else:
            load_dotenv(override=False)

        default_tags = [
            "bestfriendmemes",
            "friendshipreels",
            "bestfriendgoals",
            "friendshipmemes",
            "bestfriendsforever",
            "relatablereels",
            "funnycats",
            "indianmemes",
            "engineeringmemes",
            "codingmemes",
            "techhumor",
            "btechmemes",
            "programmerhumor",
            "techreels",
        ]
        return cls(
            ig_username=os.getenv("IG_USERNAME", "").strip(),
            ig_password=os.getenv("IG_PASSWORD", "").strip(),
            ig_session_id=os.getenv("IG_SESSION_ID", "").strip(),
            ig_verification_code=os.getenv("IG_VERIFICATION_CODE", "").strip(),
            target_username=os.getenv("TARGET_USERNAME", "").strip().lstrip("@"),
            gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
            gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
            or "gemini-3.5-flash-lite",
            persona_name=os.getenv("PERSONA_NAME", "Rishi").strip() or "Rishi",
            style_examples_file=os.getenv(
                "STYLE_EXAMPLES_FILE", "data/style_examples.json"
            ).strip()
            or "data/style_examples.json",
            interest_hashtags=_parse_csv(os.getenv("INTEREST_HASHTAGS"), default_tags),
            active_start_hour=_parse_int(os.getenv("ACTIVE_START_HOUR"), 8),
            active_end_hour=_parse_int(os.getenv("ACTIVE_END_HOUR"), 23),
            instant_start_hour=_parse_int(os.getenv("INSTANT_START_HOUR"), 8),
            instant_end_hour=_parse_int(os.getenv("INSTANT_END_HOUR"), 21),
            daily_reel_start_hour=_parse_int(os.getenv("DAILY_REEL_START_HOUR"), 8),
            daily_reel_end_hour=_parse_int(os.getenv("DAILY_REEL_END_HOUR"), 22),
            daily_reel_cap=_parse_int(os.getenv("DAILY_REEL_CAP"), 55),
            daily_cap_min=_parse_int(os.getenv("DAILY_CAP_MIN"), 45),
            daily_cap_max=_parse_int(os.getenv("DAILY_CAP_MAX"), 62),
            min_reel_interval_sec=_parse_int(os.getenv("MIN_REEL_INTERVAL_SEC"), 35),
            peak_reel_hours=_parse_int_csv(os.getenv("PEAK_REEL_HOURS"), [8, 13, 14, 20]),
            peak_reel_interval_sec=_parse_int(os.getenv("PEAK_REEL_INTERVAL_SEC"), 35),
            peak_interval_min_sec=_parse_int(os.getenv("PEAK_INTERVAL_MIN_SEC"), 25),
            peak_interval_max_sec=_parse_int(os.getenv("PEAK_INTERVAL_MAX_SEC"), 65),
            peak_hourly_cap=_parse_int(os.getenv("PEAK_HOURLY_CAP"), 15),
            peak_hourly_min=_parse_int(os.getenv("PEAK_HOURLY_MIN"), 11),
            peak_hourly_max=_parse_int(os.getenv("PEAK_HOURLY_MAX"), 21),
            offpeak_daily_cap=_parse_int(os.getenv("OFFPEAK_DAILY_CAP"), 0),
            mutual_reel_window_sec=_parse_int(
                os.getenv("MUTUAL_REEL_WINDOW_SEC"), 600
            ),
            instant_reply_min_sec=_parse_int(os.getenv("INSTANT_REPLY_MIN_SEC"), 2),
            instant_reply_max_sec=_parse_int(os.getenv("INSTANT_REPLY_MAX_SEC"), 8),
            min_reply_delay_sec=_parse_int(os.getenv("MIN_REPLY_DELAY_SEC"), 20),
            max_reply_delay_sec=_parse_int(os.getenv("MAX_REPLY_DELAY_SEC"), 60),
            busy_delay_prob=_parse_float(os.getenv("BUSY_DELAY_PROB"), 0.05),
            busy_min_delay_sec=_parse_int(os.getenv("BUSY_MIN_DELAY_SEC"), 90),
            busy_max_delay_sec=_parse_int(os.getenv("BUSY_MAX_DELAY_SEC"), 180),
            fast_reply_min_sec=_parse_int(os.getenv("FAST_REPLY_MIN_SEC"), 5),
            fast_reply_max_sec=_parse_int(os.getenv("FAST_REPLY_MAX_SEC"), 15),
            active_chat_window_sec=_parse_int(os.getenv("ACTIVE_CHAT_WINDOW_SEC"), 300),
            poll_min_sec=_parse_int(os.getenv("POLL_MIN_SEC"), 12),
            poll_max_sec=_parse_int(os.getenv("POLL_MAX_SEC"), 25),
            active_poll_min_sec=_parse_int(os.getenv("ACTIVE_POLL_MIN_SEC"), 8),
            active_poll_max_sec=_parse_int(os.getenv("ACTIVE_POLL_MAX_SEC"), 16),
            session_file=os.getenv("SESSION_FILE", "ig_session.json").strip()
            or "ig_session.json",
            db_file=os.getenv("DB_FILE", "wingman.db").strip() or "wingman.db",
            dry_run=_parse_bool(os.getenv("DRY_RUN"), False),
            startup_sync_amount=_parse_int(os.getenv("STARTUP_SYNC_AMOUNT"), 120),
            sync_token=os.getenv("SYNC_TOKEN", "").strip(),
            telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
            telegram_chat_id=os.getenv("TELEGRAM_CHAT_ID", "").strip(),
            daily_report_hour=_parse_int(os.getenv("DAILY_REPORT_HOUR"), 22),
            dashboard_port=_parse_int(
                os.getenv("PORT") or os.getenv("DASHBOARD_PORT"), 8080
            ),
        )

    def compute_sync_token(self) -> str:
        """Return explicit SYNC_TOKEN or a stable hash derived from configured secrets."""
        if self.sync_token:
            return self.sync_token
        secret = self.gemini_api_key or self.ig_session_id or self.ig_password
        if not secret:
            return ""
        return hashlib.sha256(f"instawingman-sync:{secret}".encode("utf-8")).hexdigest()

    def validate_for_live_instagram(self) -> None:
        """Raise ValueError if required live Instagram fields are missing."""
        missing: list[str] = []
        if not self.ig_session_id:
            if not self.ig_username:
                missing.append("IG_USERNAME")
            if not self.ig_password:
                missing.append("IG_PASSWORD")
        if not self.target_username:
            missing.append("TARGET_USERNAME")
        if missing:
            raise ValueError(
                f"Missing required Instagram configuration: {', '.join(missing)}"
            )
