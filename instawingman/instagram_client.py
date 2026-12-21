"""Instagram Private API adapter wrapping instagrapi with dry-run support."""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from typing import Any

from instawingman.agents.reel_finder_agent import ReelCandidate

logger = logging.getLogger(__name__)

REEL_ITEM_TYPES = frozenset(
    {"clip", "media_share", "xma_clip", "xma_media_share", "felix_share"}
)
_REEL_CODE_RE = re.compile(r"/(?:reel|reels|p)/([A-Za-z0-9_-]+)")


@dataclass
class IncomingMessage:
    """Normalized Instagram DM message."""

    msg_id: str
    user_id: str
    item_type: str
    text: str = ""
    reel_code: str | None = None
    reel_caption: str = ""


def normalize_instagrapi_message(msg: Any) -> IncomingMessage:
    """Convert an instagrapi DirectMessage object into an IncomingMessage."""
    item_type = str(getattr(msg, "item_type", "") or "")
    text = str(getattr(msg, "text", "") or "").strip()

    reel_code: str | None = None
    reel_caption = ""
    media_obj = getattr(msg, "clip", None) or getattr(msg, "media_share", None)
    if media_obj is not None:
        reel_code = getattr(media_obj, "code", None)
        reel_caption = str(getattr(media_obj, "caption_text", "") or "")
    else:
        xma_obj = getattr(msg, "xma_share", None)
        if xma_obj is None:
            generic_xma = getattr(msg, "generic_xma", None) or []
            if generic_xma:
                xma_obj = generic_xma[0]
        if xma_obj is not None:
            video_url = str(getattr(xma_obj, "video_url", "") or "")
            match = _REEL_CODE_RE.search(video_url)
            if match:
                reel_code = match.group(1)
            title = str(getattr(xma_obj, "title", "") or "").strip()
            header = str(getattr(xma_obj, "header_title_text", "") or "").strip()
            reel_caption = title or header

    return IncomingMessage(
        msg_id=str(getattr(msg, "id", "")),
        user_id=str(getattr(msg, "user_id", "")),
        item_type=item_type,
        text=text,
        reel_code=str(reel_code) if reel_code else None,
        reel_caption=reel_caption,
    )


class InstagrapiAdapter:
    """Thin adapter around instagrapi.Client supporting session reuse and dry-run."""

    def __init__(
        self,
        username: str = "",
        password: str = "",
        session_file: str = "ig_session.json",
        dry_run: bool = False,
        session_id: str = "",
        verification_code: str = "",
    ) -> None:
        self.username = username
        self.password = password
        self.session_file = session_file
        self.dry_run = dry_run
        self.session_id = session_id
        self.verification_code = verification_code
        self._client: Any = None

    def _create_client(self) -> Any:
        from instagrapi import Client  # Lazy import

        return Client()

    def login(self) -> None:
        """Authenticate with Instagram, reusing saved session settings when available."""
        cl = self._create_client()
        if os.path.exists(self.session_file):
            try:
                cl.load_settings(self.session_file)
            except Exception as exc:
                logger.warning("Failed to load session file %s: %s", self.session_file, exc)

        if self.session_id:
            cl.login_by_sessionid(self.session_id)
        else:
            try:
                cl.login(
                    self.username,
                    self.password,
                    verification_code=self.verification_code,
                )
            except Exception as exc:
                logger.warning(
                    "Standard CAA login failed (%s); falling back to legacy login...",
                    exc,
                )
                try:
                    cl.login_legacy(
                        self.username,
                        self.password,
                        verification_code=self.verification_code,
                    )
                except Exception as legacy_exc:
                    raise RuntimeError(
                        "Instagram rejected automated password login "
                        "(CAA USDID registration failed and legacy login returned out-of-date/blocked). "
                        "Use IG_SESSION_ID in .env (copy your logged-in 'sessionid' cookie from "
                        "instagram.com in your browser) and re-run."
                    ) from legacy_exc

        cl.dump_settings(self.session_file)
        self._client = cl

    def _require_client(self) -> Any:
        if self._client is None:
            raise RuntimeError("Instagram client is not logged in. Call login() first.")
        return self._client

    def resolve_target_thread(self, target_username: str) -> tuple[str, str]:
        """Return (target_user_id, thread_id) for the given Instagram username."""
        cl = self._require_client()
        target_user_id = str(cl.user_id_from_username(target_username))
        thread_info = cl.direct_thread_by_participants([int(target_user_id)])
        thread_id = str(thread_info["thread"]["thread_id"])
        return target_user_id, thread_id

    def fetch_recent_messages(
        self, thread_id: str, amount: int = 10
    ) -> list[IncomingMessage]:
        """Return recent messages in chronological order (oldest first)."""
        cl = self._require_client()
        thread = cl.direct_thread(thread_id, amount=amount)
        raw_messages = list(reversed(getattr(thread, "messages", []) or []))
        return [normalize_instagrapi_message(m) for m in raw_messages]

    def send_text(self, thread_id: str, text: str) -> None:
        if self.dry_run:
            logger.info("[DRY-RUN][SEND] thread=%s text=%r", thread_id, text)
            return
        cl = self._require_client()
        cl.direct_answer(thread_id, text)

    def react_message(self, thread_id: str, msg_id: str, emoji: str) -> None:
        if self.dry_run:
            logger.info(
                "[DRY-RUN][REACT] thread=%s msg_id=%s emoji=%s",
                thread_id,
                msg_id,
                emoji,
            )
            return
        cl = self._require_client()
        cl.direct_message_react(thread_id, msg_id, emoji)

    def fetch_hashtag_reels(self, tag: str, amount: int = 15) -> list[ReelCandidate]:
        cl = self._require_client()
        for label, fetcher in (
            ("clips", lambda: cl.hashtag_medias_v1(tag, amount=amount, tab_key="clips")),
            ("top", lambda: cl.hashtag_medias_top(tag, amount=amount)),
            ("recent", lambda: cl.hashtag_medias_recent_v1(tag, amount=amount)),
        ):
            try:
                medias = fetcher()
            except Exception as exc:
                logger.warning("hashtag %s fetch failed for #%s: %s", label, tag, exc)
                continue
            candidates = self._extract_clip_candidates(medias, tag)
            if candidates:
                return candidates
        return []

    def fetch_explore_reels(self, amount: int = 15) -> list[ReelCandidate]:
        """Fallback to Instagram's Reels / Explore Reels feed when hashtag tabs lack clips."""
        cl = self._require_client()
        for label, fetcher in (
            ("explore_reels", lambda: cl.explore_reels(amount=amount)),
            ("reels", lambda: cl.reels(amount=amount)),
            ("friends_reels", lambda: cl.friends_reels(amount=amount)),
        ):
            try:
                medias = fetcher()
            except Exception as exc:
                logger.warning("%s fetch failed: %s", label, exc)
                continue
            candidates = self._extract_clip_candidates(medias, label)
            if candidates:
                return candidates
        return []

    @staticmethod
    def _extract_clip_candidates(medias: Any, tag: str) -> list[ReelCandidate]:
        clips: list[ReelCandidate] = []
        videos: list[ReelCandidate] = []
        for m in medias or []:
            if getattr(m, "media_type", None) != 2:
                continue
            candidate = ReelCandidate(
                media_id=str(getattr(m, "id", "")),
                pk=str(getattr(m, "pk", "")),
                code=str(getattr(m, "code", "")),
                caption=str(getattr(m, "caption_text", "") or ""),
                hashtag=tag,
            )
            if getattr(m, "product_type", None) == "clips":
                clips.append(candidate)
            else:
                videos.append(candidate)
        return clips or videos

    def share_reel(self, media_id: str, target_user_id: str) -> None:
        if self.dry_run:
            logger.info(
                "[DRY-RUN][SHARE-REEL] user=%s media_id=%s",
                target_user_id,
                media_id,
            )
            return
        cl = self._require_client()
        cl.direct_media_share(
            media_id,
            user_ids=[int(target_user_id)],
            media_type="video",
        )
