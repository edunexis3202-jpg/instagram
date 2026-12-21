"""Reel Finder & Sender Agent: discovers fresh reels and sends them within daily limits."""

from __future__ import annotations

import json
import random
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from instawingman.agents.analyzer_agent import HerProfile
from instawingman.agents.style_mimic_agent import clean_json_list
from instawingman.storage import WingmanDB


@dataclass
class ReelCandidate:
    """Normalized Instagram reel candidate returned by hashtag search."""

    media_id: str
    pk: str
    code: str
    caption: str = ""
    hashtag: str = ""


class ReelFinderAgent:
    """Finds unseen reels matching her interests and sends them safely."""

    def __init__(
        self,
        gemini_client: Any | None = None,
        model: str = "gemini-3.5-flash-lite",
        daily_start_hour: int = 8,
        daily_end_hour: int = 22,
        daily_cap: int = 55,
        daily_cap_min: int | None = None,
        daily_cap_max: int | None = None,
        min_interval_sec: int = 35,
        peak_hours: list[int] | None = None,
        peak_interval_sec: int = 35,
        peak_interval_min_sec: int | None = None,
        peak_interval_max_sec: int | None = None,
        peak_hourly_cap: int = 15,
        peak_hourly_min: int | None = None,
        peak_hourly_max: int | None = None,
        offpeak_daily_cap: int = 0,
        offpeak_interval_sec: int = 0,
        mutual_window_sec: int = 600,
        offpeak_prob: float = 1.0,
        rng: random.Random | None = None,
    ) -> None:
        self.gemini = gemini_client
        self.model = model
        self.daily_start_hour = daily_start_hour
        self.daily_end_hour = daily_end_hour
        self.daily_cap = daily_cap
        self.daily_cap_min = daily_cap_min
        self.daily_cap_max = daily_cap_max
        self.min_interval_sec = min_interval_sec
        self.peak_hours = set(peak_hours) if peak_hours is not None else {8, 13, 14, 20}
        self.peak_interval_sec = peak_interval_sec
        self.peak_interval_min_sec = peak_interval_min_sec
        self.peak_interval_max_sec = peak_interval_max_sec
        self.peak_hourly_cap = peak_hourly_cap
        self.peak_hourly_min = peak_hourly_min
        self.peak_hourly_max = peak_hourly_max
        self.offpeak_daily_cap = offpeak_daily_cap
        self.offpeak_interval_sec = offpeak_interval_sec
        self.mutual_window_sec = mutual_window_sec
        self.offpeak_prob = offpeak_prob
        self.rng = rng or random.Random()

    def get_effective_daily_cap(self, today_str: str, db: WingmanDB) -> int:
        """Return today's cap (randomized within [min, max] when configured, cached per day)."""
        if self.daily_cap_min is not None and self.daily_cap_max is not None:
            key = f"daily_reel_target_{today_str}"
            cached = db.get_meta(key)
            if cached is not None:
                return int(cached)
            low = min(self.daily_cap_min, self.daily_cap_max)
            high = max(self.daily_cap_min, self.daily_cap_max)
            chosen = self.rng.randint(low, high)
            db.set_meta(key, str(chosen))
            return chosen
        return self.daily_cap

    def get_effective_peak_hourly_cap(self, now: datetime, db: WingmanDB) -> int:
        """Return this peak hour's cap (randomized within [min, max] when configured)."""
        if self.peak_hourly_min is not None and self.peak_hourly_max is not None:
            key = f"peak_hour_target_{now.strftime('%Y-%m-%d-%H')}"
            cached = db.get_meta(key)
            if cached is not None:
                return int(cached)
            low = min(self.peak_hourly_min, self.peak_hourly_max)
            high = max(self.peak_hourly_min, self.peak_hourly_max)
            chosen = self.rng.randint(low, high)
            db.set_meta(key, str(chosen))
            return chosen
        return self.peak_hourly_cap

    def _get_effective_interval(self, db: WingmanDB) -> int:
        if self.peak_interval_min_sec is not None and self.peak_interval_max_sec is not None:
            cached = db.get_meta("next_reel_interval_sec")
            if cached is not None:
                return int(cached)
            low = min(self.peak_interval_min_sec, self.peak_interval_max_sec)
            high = max(self.peak_interval_min_sec, self.peak_interval_max_sec)
            return self.rng.randint(low, high)
        return self.peak_interval_sec if self.peak_interval_sec > 0 else self.min_interval_sec

    def is_peak_hour(self, now: datetime) -> bool:
        return now.hour in self.peak_hours

    @staticmethod
    def record_her_reel_activity(db: WingmanDB, now: datetime | None = None) -> int:
        """Record timestamp of an incoming reel from her and return recent streak count."""
        current = now or datetime.now()
        raw = db.get_meta("her_recent_reel_times", "[]") or "[]"
        try:
            times = json.loads(raw)
        except Exception:
            times = []
        recent: list[str] = []
        for ts in times:
            try:
                dt = datetime.fromisoformat(str(ts))
                if (current - dt).total_seconds() <= 900:
                    recent.append(dt.isoformat())
            except ValueError:
                continue
        recent.append(current.isoformat())
        recent = recent[-10:]
        db.set_meta("her_recent_reel_times", json.dumps(recent))
        return len(recent)

    def _recent_her_reel_count(self, now: datetime, db: WingmanDB) -> int:
        raw = db.get_meta("her_recent_reel_times", "[]") or "[]"
        try:
            times = json.loads(raw)
        except Exception:
            return 0
        count = 0
        for ts in times:
            try:
                dt = datetime.fromisoformat(str(ts))
                if dt.tzinfo is None and now.tzinfo is not None:
                    dt = dt.replace(tzinfo=now.tzinfo)
                elif dt.tzinfo is not None and now.tzinfo is None:
                    dt = dt.replace(tzinfo=None)
                if 0 <= (now - dt).total_seconds() <= self.mutual_window_sec:
                    count += 1
            except ValueError:
                continue
        return count

    def _seconds_since_last_reel(self, now: datetime, db: WingmanDB) -> float | None:
        last_raw = db.get_meta("last_reel_sent_at")
        if not last_raw:
            return None
        try:
            last_dt = datetime.fromisoformat(last_raw)
        except ValueError:
            return None
        if last_dt.tzinfo is None and now.tzinfo is not None:
            last_dt = last_dt.replace(tzinfo=now.tzinfo)
        elif last_dt.tzinfo is not None and now.tzinfo is None:
            last_dt = last_dt.replace(tzinfo=None)
        return (now - last_dt).total_seconds()

    def _get_hourly_count(self, now: datetime, db: WingmanDB) -> int:
        key = f"reel_hour_count_{now.strftime('%Y-%m-%d-%H')}"
        return int(db.get_meta(key, "0") or "0")

    def _get_offpeak_count(self, now: datetime, db: WingmanDB) -> int:
        key = f"offpeak_reel_count_{now.strftime('%Y-%m-%d')}"
        return int(db.get_meta(key, "0") or "0")

    def should_send_now(self, now: datetime, db: WingmanDB) -> bool:
        """Send during peak hours OR mirror her when she sends reels continuously."""
        if not (self.daily_start_hour <= now.hour <= self.daily_end_hour):
            return False
        today_str = now.strftime("%Y-%m-%d")
        if db.get_daily_reels_sent_count(today_str) >= self.get_effective_daily_cap(today_str, db):
            return False

        elapsed = self._seconds_since_last_reel(now, db)
        interval = self._get_effective_interval(db)

        if self.is_peak_hour(now):
            hour_cap = self.get_effective_peak_hourly_cap(now, db)
            if hour_cap > 0 and self._get_hourly_count(now, db) >= hour_cap:
                return False
            if elapsed is not None and interval > 0 and elapsed < interval:
                return False
            return True

        # Outside peak hours: if she is continuously sending reels (2+ in mutual_window_sec), mirror her!
        her_streak = self._recent_her_reel_count(now, db)
        if her_streak >= 2:
            if elapsed is not None and interval > 0 and elapsed < interval:
                return False
            return True

        # Otherwise no unsolicited off-peak reels when offpeak_daily_cap == 0
        if self._get_offpeak_count(now, db) >= self.offpeak_daily_cap:
            return False
        if elapsed is not None and self.offpeak_interval_sec > 0 and elapsed < self.offpeak_interval_sec:
            return False
        return self.rng.random() < self.offpeak_prob

    def rank_best_candidate(
        self,
        candidates: list[ReelCandidate],
        her_profile: HerProfile | None = None,
        live_tone: str = "casual",
    ) -> ReelCandidate:
        """Pick the best reel matching her analyzed interests and current tone."""
        if len(candidates) == 1 or self.gemini is None:
            return candidates[0]

        captioned = [c for c in candidates if c.caption.strip()]
        if not captioned:
            return candidates[0]

        sample = captioned[:5]
        options_text = "\n".join(
            f"{idx}: #{c.hashtag} - {c.caption[:140]}" for idx, c in enumerate(sample)
        )
        profile_summary = (
            her_profile.format_for_prompt()
            if her_profile is not None
            else "funny, relatable, cute, friendship vibes"
        )
        prompt = f"""Pick the single best Instagram reel index to send to my female best friend—prioritizing genuine best-friendship vibes, her analyzed tone/interests, or fun relatable engineering/tech humor.
Her profile: {profile_summary}
Her recent mood/tone: {live_tone}

Candidates:
{options_text}

Return ONLY JSON like {{"index": 0}}."""
        try:
            res = self.gemini.models.generate_content(model=self.model, contents=prompt)
            raw = (getattr(res, "text", "") or "").strip()
            raw = raw.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
            idx = int(json.loads(raw)["index"])
            if 0 <= idx < len(sample):
                return sample[idx]
        except Exception:
            pass
        return candidates[0]

    def generate_companion_note(
        self,
        chosen: ReelCandidate,
        her_profile: HerProfile | None = None,
        live_tone: str = "casual",
    ) -> str | None:
        """Optionally generate a short tone-matched caption bubble to send with the reel."""
        note_prob = 0.15 if self.daily_cap >= 20 else 0.6
        if self.gemini is None or self.rng.random() >= note_prob:
            return None
        profile_summary = (
            her_profile.format_for_prompt() if her_profile is not None else "casual hinglish"
        )
        prompt = f"""I just sent my female best friend this Instagram reel (hashtag #{chosen.hashtag}, caption: "{chosen.caption[:120]}").
Her tone & profile: {profile_summary}
Recent mood/tone: {live_tone}

Write 1 super short casual Hinglish DM note (max 6 words, no period) to go with it, e.g. ["ye dekho tum 😂"] or ["so cute yaar 🥹"].
Rules:
- ALWAYS address her as "tum" (tum, tumhe, tumhara, tumhari) — NEVER use "tu", "tera", "teri".
- NEVER use skull emojis (💀, ☠️); pick an emoji matching the reel's situation (😂, 🤣, 🥹, ❤️, ✨, 😜, 😭, 🔥, 🫶, etc.).
Return ONLY a JSON list with 1 short string."""
        try:
            res = self.gemini.models.generate_content(model=self.model, contents=prompt)
            bubbles = clean_json_list(getattr(res, "text", "") or "", fallback="")
            return bubbles[0] if bubbles and bubbles[0] else None
        except Exception:
            return None

    def resolve_hashtags(
        self,
        default_hashtags: list[str],
        her_profile: HerProfile | None = None,
    ) -> list[str]:
        """Blend hashtags from her analyzed profile with configured interest/engineering tags."""
        profile_tags = [
            tag.strip().lstrip("#")
            for tag in (her_profile.recommended_hashtags if her_profile else [])
            if tag.strip().lstrip("#")
        ]
        base_tags = [
            tag.strip().lstrip("#")
            for tag in default_hashtags
            if tag.strip().lstrip("#")
        ]
        self.rng.shuffle(profile_tags)
        self.rng.shuffle(base_tags)

        merged: list[str] = []
        max_len = max(len(profile_tags), len(base_tags))
        for idx in range(max_len):
            if idx < len(profile_tags) and profile_tags[idx] not in merged:
                merged.append(profile_tags[idx])
            if idx < len(base_tags) and base_tags[idx] not in merged:
                merged.append(base_tags[idx])
        return merged

    def pick_and_send(
        self,
        ig_client: Any,
        db: WingmanDB,
        target_user_id: str,
        hashtags: list[str],
        now: datetime | None = None,
        her_profile: HerProfile | None = None,
        live_tone: str = "casual",
        thread_id: str | None = None,
        force: bool = False,
    ) -> ReelCandidate | None:
        """Find one unseen reel matching her tone/interests, send it, and log it in SQLite."""
        current_time = now or datetime.now()
        if not force and not self.should_send_now(current_time, db):
            return None

        ordered_tags = self.resolve_hashtags(hashtags, her_profile=her_profile)
        if not ordered_tags:
            return None

        # Keep top personalized tags first, with slight randomness among them
        head = ordered_tags[:4]
        tail = ordered_tags[4:]
        self.rng.shuffle(head)
        self.rng.shuffle(tail)
        search_tags = (head + tail)[:6]

        for tag in search_tags:
            candidates = ig_client.fetch_hashtag_reels(tag, amount=35)
            unsent = [c for c in candidates if not db.is_reel_sent(c.pk, code=c.code)]
            if not unsent:
                continue

            self.rng.shuffle(unsent)
            chosen = self.rank_best_candidate(
                unsent,
                her_profile=her_profile,
                live_tone=live_tone,
            )
            return self._send_candidate(
                ig_client=ig_client,
                db=db,
                target_user_id=target_user_id,
                chosen=chosen,
                current_time=current_time,
                her_profile=her_profile,
                live_tone=live_tone,
                thread_id=thread_id,
            )

        if hasattr(ig_client, "fetch_explore_reels"):
            explore_candidates = ig_client.fetch_explore_reels(amount=40)
            unsent_explore = [
                c for c in explore_candidates if not db.is_reel_sent(c.pk, code=c.code)
            ]
            if unsent_explore:
                self.rng.shuffle(unsent_explore)
                chosen = self.rank_best_candidate(
                    unsent_explore,
                    her_profile=her_profile,
                    live_tone=live_tone,
                )
                return self._send_candidate(
                    ig_client=ig_client,
                    db=db,
                    target_user_id=target_user_id,
                    chosen=chosen,
                    current_time=current_time,
                    her_profile=her_profile,
                    live_tone=live_tone,
                    thread_id=thread_id,
                )

        return None

    def _send_candidate(
        self,
        ig_client: Any,
        db: WingmanDB,
        target_user_id: str,
        chosen: ReelCandidate,
        current_time: datetime,
        her_profile: HerProfile | None,
        live_tone: str,
        thread_id: str | None,
    ) -> ReelCandidate:
        ig_client.share_reel(chosen.media_id, target_user_id)
        db.record_sent_reel(chosen.pk, code=chosen.code, hashtag=chosen.hashtag)
        db.increment_daily_reels_sent(current_time.strftime("%Y-%m-%d"))
        db.set_meta("last_reel_sent_at", current_time.isoformat())
        if self.peak_interval_min_sec is not None and self.peak_interval_max_sec is not None:
            low = min(self.peak_interval_min_sec, self.peak_interval_max_sec)
            high = max(self.peak_interval_min_sec, self.peak_interval_max_sec)
            db.set_meta("next_reel_interval_sec", str(self.rng.randint(low, high)))
        hour_key = f"reel_hour_count_{current_time.strftime('%Y-%m-%d-%H')}"
        db.set_meta(hour_key, str(self._get_hourly_count(current_time, db) + 1))
        if not self.is_peak_hour(current_time):
            offpeak_key = f"offpeak_reel_count_{current_time.strftime('%Y-%m-%d')}"
            db.set_meta(offpeak_key, str(self._get_offpeak_count(current_time, db) + 1))
        db.add_memory(
            "me",
            f"[sent reel {chosen.code} from #{chosen.hashtag}]",
            msg_type="reel_share",
        )
        db.log_activity(
            event_type="reel_sent",
            her_input=f"#{chosen.hashtag} {chosen.caption[:80]}".strip(),
            bot_output=f"{chosen.code} (#{chosen.hashtag})",
            local_date=current_time.strftime("%Y-%m-%d"),
        )
        if thread_id:
            note = self.generate_companion_note(
                chosen,
                her_profile=her_profile,
                live_tone=live_tone,
            )
            if note:
                ig_client.send_text(thread_id, note)
                db.add_memory("me", note, msg_type="text")
        return chosen
