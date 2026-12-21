"""Daily activity report formatting and optional once-a-day Telegram digest."""

from __future__ import annotations

import json
import logging
import urllib.request
from datetime import datetime
from typing import Any, Callable

from instawingman.storage import WingmanDB

logger = logging.getLogger(__name__)


def format_daily_report(
    summary: dict[str, Any],
    daily_cap: int = 25,
    target_username: str = "",
) -> str:
    """Format a concise daily summary of replies, reactions, and reels sent."""
    target_label = f"@{target_username}" if target_username else "bestie"
    lines = [
        f"InstaWingman Daily Update ({summary['date']}) — {target_label}",
        f"Reels sent today: {summary['reels_sent_count']} / {daily_cap}",
        f"Text replies sent: {summary['text_replies_count']}",
        f"Reel replies sent: {summary['reel_replies_count']}",
        f"Emoji reactions sent: {summary['reactions_count']}",
    ]

    entries: list[dict[str, str]] = list(summary.get("entries", []))
    reply_entries = [
        e for e in entries if e["event_type"] in ("text_reply", "reel_reply", "reel_react")
    ]
    if reply_entries:
        lines.append("")
        lines.append("Recent replies/reactions:")
        for item in reply_entries[-10:]:
            her = (item.get("her_input") or "")[:60].replace("\n", " | ")
            bot = (item.get("bot_output") or "")[:80]
            lines.append(f"- [{item['event_type']}] Her: {her} -> Me: {bot}")

    reels: list[dict[str, str]] = list(summary.get("reels_sent", []))
    if reels:
        codes = ", ".join(r["bot_output"] for r in reels[-10:])
        lines.append("")
        lines.append(f"Reels shared: {codes}")

    return "\n".join(lines)


def default_telegram_post(url: str, payload: dict[str, Any]) -> None:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        resp.read()


class DailyReportNotifier:
    """Sends a single daily summary notification once per day via Telegram."""

    def __init__(
        self,
        bot_token: str = "",
        chat_id: str = "",
        report_hour: int = 22,
        post_fn: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> None:
        self.bot_token = bot_token.strip()
        self.chat_id = chat_id.strip()
        self.report_hour = report_hour
        self.post_fn = post_fn or default_telegram_post

    @property
    def is_enabled(self) -> bool:
        return bool(self.bot_token and self.chat_id)

    def maybe_send_daily_report(
        self,
        db: WingmanDB,
        daily_cap: int = 25,
        target_username: str = "",
        now: datetime | None = None,
    ) -> bool:
        """Send today's report once when `now.hour >= report_hour`."""
        if not self.is_enabled:
            return False
        current = now or datetime.now()
        if current.hour < self.report_hour:
            return False

        today_str = current.strftime("%Y-%m-%d")
        if db.get_meta("last_daily_report_date") == today_str:
            return False

        summary = db.get_daily_summary(local_date=today_str)
        text = format_daily_report(
            summary,
            daily_cap=daily_cap,
            target_username=target_username,
        )
        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        try:
            self.post_fn(url, {"chat_id": self.chat_id, "text": text})
            db.set_meta("last_daily_report_date", today_str)
            logger.info("Sent daily summary report to Telegram for %s", today_str)
            return True
        except Exception as exc:
            logger.warning("Failed to send Telegram daily report: %s", exc)
            return False
