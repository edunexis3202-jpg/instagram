"""Main multi-agent orchestrator for InstaWingman AI."""

from __future__ import annotations

import logging
import random
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from instawingman.agents.analyzer_agent import HerAnalyzerAgent, detect_live_tone
from instawingman.agents.memory_agent import MemoryAgent
from instawingman.agents.reel_finder_agent import ReelFinderAgent
from instawingman.agents.reel_reply_agent import (
    FALLBACK_MEDIA_TYPES,
    SITUATIONAL_REACTIONS,
    ReelAction,
    ReelReplyAgent,
    classify_reel_situation,
)
from instawingman.agents.style_mimic_agent import StyleMimicAgent
from instawingman.config import Settings
from instawingman.instagram_client import REEL_ITEM_TYPES, IncomingMessage
from instawingman.reporter import DailyReportNotifier
from instawingman.storage import WingmanDB

logger = logging.getLogger(__name__)


@dataclass
class CycleReport:
    """Summary of actions executed in a single orchestrator cycle."""

    processed_messages: int = 0
    sent_text_bubbles: list[str] = field(default_factory=list)
    reel_actions: list[str] = field(default_factory=list)
    sent_daily_reel_code: str | None = None


class WingmanOrchestrator:
    """Coordinates inbox polling, message batching, AI replies, reactions, and daily reels."""

    def __init__(
        self,
        settings: Settings,
        db: WingmanDB,
        ig_client: Any,
        memory_agent: MemoryAgent,
        style_agent: StyleMimicAgent,
        reel_reply_agent: ReelReplyAgent,
        reel_finder_agent: ReelFinderAgent,
        analyzer_agent: HerAnalyzerAgent | None = None,
        notifier: DailyReportNotifier | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        rng: random.Random | None = None,
    ) -> None:
        self.settings = settings
        self.db = db
        self.ig = ig_client
        self.memory = memory_agent
        self.style = style_agent
        self.reel_reply = reel_reply_agent
        self.reel_finder = reel_finder_agent
        self.analyzer = analyzer_agent or HerAnalyzerAgent()
        self.notifier = notifier or DailyReportNotifier()
        self.sleep = sleep_fn
        self.rng = rng or random.Random()

    def is_active_hour(self, now: datetime | None = None) -> bool:
        """Check whether current local hour falls inside the active human window."""
        current = now or datetime.now()
        start = self.settings.active_start_hour
        end = self.settings.active_end_hour
        if start <= end:
            return start <= current.hour <= end
        return current.hour >= start or current.hour <= end

    def is_instant_hour(self, now: datetime | None = None) -> bool:
        """Return True during morning/afternoon/evening hours when instant replies are wanted."""
        current = now or datetime.now()
        start = self.settings.instant_start_hour
        end = self.settings.instant_end_hour
        if start <= end:
            return start <= current.hour <= end
        return current.hour >= start or current.hour <= end

    def is_in_active_chat(self, now: datetime | None = None) -> bool:
        """Return True if we replied recently (active back-and-forth conversation)."""
        raw = self.db.get_meta("last_reply_at")
        if not raw:
            return False
        try:
            last_dt = datetime.fromisoformat(raw)
        except ValueError:
            return False
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        if last_dt.tzinfo is None:
            last_dt = last_dt.replace(tzinfo=timezone.utc)
        elapsed = (current - last_dt).total_seconds()
        return 0 <= elapsed <= self.settings.active_chat_window_sec

    def _touch_last_reply(self, now: datetime | None = None) -> None:
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        self.db.set_meta("last_reply_at", current.isoformat())

    def compute_reply_delay(self, now: datetime | None = None) -> int:
        """Use instant delays during morning/afternoon/evening, else situation-based delays."""
        if self.is_instant_hour(now=now):
            return self.rng.randint(
                self.settings.instant_reply_min_sec,
                self.settings.instant_reply_max_sec,
            )
        if self.is_in_active_chat(now=now):
            return self.rng.randint(
                self.settings.fast_reply_min_sec,
                self.settings.fast_reply_max_sec,
            )
        if self.rng.random() < self.settings.busy_delay_prob:
            return self.rng.randint(
                self.settings.busy_min_delay_sec,
                self.settings.busy_max_delay_sec,
            )
        return self.rng.randint(
            self.settings.min_reply_delay_sec,
            self.settings.max_reply_delay_sec,
        )

    def compute_poll_interval(self, now: datetime | None = None) -> int:
        """Poll fast during instant hours or active chatting, slightly slower late at night."""
        if self.is_instant_hour(now=now) or self.is_in_active_chat(now=now):
            return self.rng.randint(
                self.settings.active_poll_min_sec,
                self.settings.active_poll_max_sec,
            )
        return self.rng.randint(
            self.settings.poll_min_sec,
            self.settings.poll_max_sec,
        )

    def send_human_bubbles(
        self,
        thread_id: str,
        bubbles: list[str],
        msg_type: str = "text",
        apply_delays: bool = True,
    ) -> None:
        """Send 1-2 short bubbles with a natural typing pause between them."""
        for idx, text in enumerate(bubbles):
            self.ig.send_text(thread_id, text)
            if apply_delays and idx < len(bubbles) - 1:
                self.sleep(self.rng.uniform(1.2, 2.8))
        self.memory.record_my_reply(bubbles, msg_type=msg_type)
        self._touch_last_reply()

    def _filter_unseen(
        self, messages: list[IncomingMessage], target_user_id: str
    ) -> list[IncomingMessage]:
        unseen: list[IncomingMessage] = []
        for msg in messages:
            if msg.user_id != str(target_user_id):
                continue
            if not msg.msg_id or self.db.is_msg_seen(msg.msg_id):
                continue
            unseen.append(msg)
        return unseen

    def sync_past_history(
        self,
        thread_id: str,
        target_user_id: str,
        amount: int | None = None,
        force: bool = False,
    ) -> int:
        """Bootstrap style pairs, her reels, and tone profile from DM thread history."""
        if not force and self.db.get_meta("history_synced") == "1":
            return 0

        fetch_amount = (
            self.settings.startup_sync_amount if amount is None else amount
        )
        history = self.ig.fetch_recent_messages(thread_id, amount=fetch_amount)
        target_id = str(target_user_id)

        # Find the last message sent by me; everything up to it is past history.
        last_my_idx = -1
        for idx, msg in enumerate(history):
            if msg.user_id != target_id:
                last_my_idx = idx

        past_slice = history[: last_my_idx + 1] if last_my_idx >= 0 else []
        turns: list[tuple[str, str]] = []
        imported_items = 0

        for msg in past_slice:
            was_seen = bool(msg.msg_id and self.db.is_msg_seen(msg.msg_id))
            if msg.msg_id and not was_seen:
                self.db.mark_msg_seen(msg.msg_id)
            role = "her" if msg.user_id == target_id else "me"

            if msg.item_type == "text" and msg.text:
                if not was_seen:
                    if role == "her":
                        self.memory.record_her_message(msg.text, msg_type="text")
                    else:
                        self.memory.record_my_reply([msg.text], msg_type="text")
                if turns and turns[-1][0] == role:
                    turns[-1] = (role, f"{turns[-1][1]} | {msg.text}")
                else:
                    turns.append((role, msg.text))
                imported_items += 1
            elif msg.item_type in REEL_ITEM_TYPES:
                if role == "her":
                    self.db.add_her_reel(
                        msg.reel_code or "",
                        msg.reel_caption,
                        source="dm_history",
                    )
                elif msg.reel_code:
                    self.db.record_sent_reel(
                        media_id=msg.reel_code,
                        code=msg.reel_code,
                        hashtag="dm_history",
                    )
                imported_items += 1

        pairs: list[tuple[str, str]] = []
        for i in range(len(turns) - 1):
            if turns[i][0] == "her" and turns[i + 1][0] == "me":
                pairs.append((turns[i][1], turns[i + 1][1]))
        if pairs:
            self.db.add_style_pairs(pairs, source="dm_history")

        self.db.set_meta("history_synced", "1")
        if force or imported_items > 0 or self.analyzer.load_profile(self.db) is None:
            self.analyzer.analyze(self.db, self.settings.interest_hashtags)
        return imported_items

    def _maybe_refresh_profile(self) -> None:
        """Re-analyze her tone & reel profile when enough new data accumulates."""
        current_count = len(self.db.get_her_messages(limit=200)) + len(
            self.db.get_her_reels(limit=100)
        )
        if self.analyzer.load_profile(self.db) is None:
            self.analyzer.analyze(self.db, self.settings.interest_hashtags)
            return
        last_raw = self.db.get_meta("last_analyzed_count", "0") or "0"
        if current_count - int(last_raw) >= 10:
            self.analyzer.analyze(self.db, self.settings.interest_hashtags)

    def process_unseen_messages(
        self,
        thread_id: str,
        target_user_id: str,
        apply_delays: bool = True,
    ) -> CycleReport:
        """Fetch unseen DMs from target user, batch texts, and reply/react naturally."""
        report = CycleReport()
        recent = self.ig.fetch_recent_messages(thread_id, amount=10)
        unseen = self._filter_unseen(recent, target_user_id)
        if not unseen:
            return report

        # Persist seen IDs upfront so a transient crash never triggers duplicate replies.
        for msg in unseen:
            self.db.mark_msg_seen(msg.msg_id)
        report.processed_messages = len(unseen)

        if apply_delays:
            delay = self.compute_reply_delay()
            logger.info("[WAIT] %d new message(s); waiting %ds...", len(unseen), delay)
            self.sleep(delay)

        text_batch: list[str] = []
        reel_msgs = [m for m in unseen if m.item_type in REEL_ITEM_TYPES]
        reel_idx = 0

        for msg in unseen:
            if msg.item_type == "text" and msg.text:
                text_batch.append(msg.text)
                self.memory.record_her_message(msg.text, msg_type="text")
            elif msg.item_type in REEL_ITEM_TYPES:
                reel_idx += 1
                ReelFinderAgent.record_her_reel_activity(self.db)
                self.db.add_her_reel(
                    msg.reel_code or "",
                    msg.reel_caption,
                    source="dm",
                )
                reel_summary = f"[sent reel {msg.reel_code or 'unknown'}]"
                if msg.reel_caption:
                    reel_summary += f" {msg.reel_caption[:100]}"
                self.memory.record_her_message(reel_summary, msg_type="reel")

                ctx = self.memory.build_context(msg.reel_caption or "reel")
                # If she sent multiple reels in one burst, react naturally to earlier ones
                # and save a specific text/video reply for the latest reel like a real human.
                if len(reel_msgs) >= 2 and reel_idx < len(reel_msgs):
                    situation = classify_reel_situation(
                        msg.reel_caption, ctx["live_tone"]
                    )
                    action = ReelAction(
                        action_type="react",
                        reaction=self.rng.choice(SITUATIONAL_REACTIONS[situation]),
                        reason=f"burst_react_{situation}",
                    )
                else:
                    action = self.reel_reply.handle_reel(
                        reel_code=msg.reel_code,
                        caption=msg.reel_caption,
                        style_examples=ctx["style_examples"],
                        her_profile=ctx["her_profile"],
                        live_tone=ctx["live_tone"],
                    )
                if action.reaction:
                    self.ig.react_message(thread_id, msg.msg_id, action.reaction)
                    self.memory.record_my_reply([action.reaction], msg_type="reaction")
                    self._touch_last_reply()
                    self.db.log_activity(
                        event_type="reel_react",
                        her_input=reel_summary,
                        bot_output=action.reaction,
                    )
                    report.reel_actions.append(f"react:{action.reaction}")
                if action.action_type == "text" and action.bubbles:
                    self.send_human_bubbles(
                        thread_id,
                        action.bubbles,
                        msg_type="reel_reply",
                        apply_delays=apply_delays,
                    )
                    self.db.log_activity(
                        event_type="reel_reply",
                        her_input=reel_summary,
                        bot_output=" | ".join(action.bubbles),
                    )
                    report.reel_actions.append(f"reply:{'|'.join(action.bubbles)}")
            elif msg.item_type in FALLBACK_MEDIA_TYPES:
                self.memory.record_her_message(f"[{msg.item_type}]", msg_type=msg.item_type)
                action = self.reel_reply.handle_fallback_media(msg.item_type)
                if action.action_type == "react" and action.reaction:
                    self.ig.react_message(thread_id, msg.msg_id, action.reaction)
                    self.db.log_activity(
                        event_type="fallback_react",
                        her_input=msg.item_type,
                        bot_output=action.reaction,
                    )
                    report.reel_actions.append(f"fallback_react:{action.reaction}")
                else:
                    report.reel_actions.append(f"fallback_skip:{msg.item_type}")

        if text_batch:
            combined = "\n".join(text_batch)
            ctx = self.memory.build_context(combined)
            bubbles = self.style.generate_reply(combined, ctx)
            self.send_human_bubbles(
                thread_id,
                bubbles,
                msg_type="text",
                apply_delays=apply_delays,
            )
            self.db.log_activity(
                event_type="text_reply",
                her_input=combined,
                bot_output=" | ".join(bubbles),
            )
            report.sent_text_bubbles.extend(bubbles)

        self._maybe_refresh_profile()
        return report

    def run_once(
        self,
        thread_id: str,
        target_user_id: str,
        now: datetime | None = None,
        apply_delays: bool = True,
    ) -> CycleReport:
        """Execute history bootstrap (once), one inbox poll, and daily reel cycle."""
        try:
            self.sync_past_history(thread_id=thread_id, target_user_id=target_user_id)
        except Exception as exc:
            logger.warning(
                "Startup history sync skipped due to error (%s); proceeding with live loop.",
                exc,
            )
            self.db.set_meta("history_synced", "1")
        report = self.process_unseen_messages(
            thread_id=thread_id,
            target_user_id=target_user_id,
            apply_delays=apply_delays,
        )
        her_profile = self.analyzer.load_profile(self.db)
        recent_her = self.db.get_her_messages(limit=3)
        live_tone = detect_live_tone(" ".join(recent_her)) if recent_her else "casual"
        sent_reel = self.reel_finder.pick_and_send(
            ig_client=self.ig,
            db=self.db,
            target_user_id=target_user_id,
            hashtags=self.settings.interest_hashtags,
            now=now,
            her_profile=her_profile,
            live_tone=live_tone,
            thread_id=thread_id,
        )
        if sent_reel is not None:
            report.sent_daily_reel_code = sent_reel.code
        self.notifier.maybe_send_daily_report(
            self.db,
            daily_cap=self.settings.daily_reel_cap,
            target_username=self.settings.target_username,
            now=now,
        )
        return report

    def run_forever(
        self,
        thread_id: str,
        target_user_id: str,
        apply_delays: bool = True,
    ) -> None:
        """Run the 24/7 active-hour polling loop until interrupted."""
        logger.info(
            "InstaWingman AI running for @%s (dry_run=%s)...",
            self.settings.target_username,
            self.settings.dry_run,
        )
        while True:
            try:
                if not self.is_active_hour():
                    self.sleep(300)
                    continue
                report = self.run_once(
                    thread_id=thread_id,
                    target_user_id=target_user_id,
                    apply_delays=apply_delays,
                )
                if report.processed_messages or report.sent_daily_reel_code:
                    logger.info("Cycle report: %s", report)
            except KeyboardInterrupt:
                logger.info("Shutting down InstaWingman AI...")
                break
            except Exception as exc:
                logger.exception("Cycle error: %s", exc)

            poll_wait = self.compute_poll_interval()
            self.sleep(poll_wait)
