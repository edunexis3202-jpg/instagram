"""Multimodal Reel Reply & Reaction Agent for incoming reels and media fallbacks."""

from __future__ import annotations

import os
import random
import tempfile
from dataclasses import dataclass, field
from typing import Any, Callable

from instawingman.agents.style_mimic_agent import clean_json_list

SHORT_REEL_REPLIES_BY_SITUATION: dict[str, list[str]] = {
    "funny": [
        "areee 😂",
        "hahaha sahi hai 🤣",
        "ye toh tum hi ho 😜",
        "itna accurate kaise 🤭",
        "lol kya tha ye 😂",
    ],
    "cute": [
        "so cute yaar 🥹",
        "aww ❤️",
        "kitna pyara hai ✨",
        "wholesome ho gaya 🫶",
        "tumhari tarah cute 🥰",
    ],
    "sad_or_relatable": [
        "relatable yaar 😭",
        "sahi baat hai 😅",
        "areee koi na 🫂",
        "true hai yaar 🥹",
        "haan na 😅",
    ],
    "hype": [
        "kya baat hai 🔥",
        "mast hai yaar 😎",
        "solid vibes ✨",
        "ekdum badiya 👌",
    ],
    "default": [
        "areee 😂",
        "sahi hai yaar 😊",
        "haha badiya hai 🤣",
        "itna relatable 😭",
        "tum bhi na 😜",
        "cute hai 🥹",
    ],
}

SHORT_REEL_REPLIES = SHORT_REEL_REPLIES_BY_SITUATION["default"]

SITUATIONAL_REACTIONS: dict[str, list[str]] = {
    "funny": ["😂", "🤣", "😜", "🤭", "😏"],
    "cute": ["❤️", "🥹", "🫶", "😍", "✨", "🥰"],
    "sad_or_relatable": ["🥹", "🫂", "❤️", "😭", "😅"],
    "hype": ["🔥", "🥳", "🙌", "😍", "✨"],
    "default": ["❤️", "😂", "🥹", "🤣", "✨", "😍", "🔥", "🫶"],
}
REACTION_EMOJIS = SITUATIONAL_REACTIONS["default"]

FALLBACK_MEDIA_TYPES = {
    "voice_media",
    "media",
    "raven_media",
    "like",
    "animated_media",
}


def classify_reel_situation(caption: str = "", live_tone: str = "casual") -> str:
    """Pick a situational mood bucket from caption keywords and live tone."""
    lower = caption.lower()
    if any(w in lower for w in ("cute", "love", "couple", "cat", "dog", "aww", "sweet", "hug", "🥹", "❤️", "🥰")):
        return "cute"
    if any(w in lower for w in ("sad", "cry", "stress", "exam", "tired", "miss", "alone", "pain", "😭", "😔")):
        return "sad_or_relatable"
    if any(w in lower for w in ("party", "trip", "dance", "vibe", "win", "goal", "gym", "music", "🔥", "🥳")):
        return "hype"
    if any(w in lower for w in ("funny", "meme", "comedy", "joke", "laugh", "roast", "prank", "😂", "🤣")):
        return "funny"
    tone_map = {
        "wholesome": "cute",
        "stressed_or_venting": "sad_or_relatable",
        "excited": "hype",
        "playful_teasing": "funny",
        "flirty_banter": "cute",
    }
    return tone_map.get(live_tone, "default")


@dataclass
class ReelAction:
    """Decision returned by ReelReplyAgent for an incoming reel or non-text message."""

    action_type: str  # "react" | "text" | "skip"
    reaction: str | None = None
    bubbles: list[str] = field(default_factory=list)
    reason: str = ""


def default_download_reel(reel_url: str, output_path: str) -> str:
    """Download an Instagram reel MP4 locally using yt-dlp."""
    import yt_dlp  # Lazy import so offline tests work without yt-dlp

    ydl_opts = {
        "outtmpl": output_path,
        "quiet": True,
        "no_warnings": True,
        "format": "mp4",
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.download([reel_url])
    return output_path


class ReelReplyAgent:
    """Watches incoming reels with Gemini or reacts naturally like a human."""

    def __init__(
        self,
        gemini_client: Any,
        model: str = "gemini-3.5-flash-lite",
        persona_name: str = "Rishi",
        downloader: Callable[[str, str], str] | None = None,
        rng: random.Random | None = None,
    ) -> None:
        self.gemini = gemini_client
        self.model = model
        self.persona_name = persona_name
        self.downloader = downloader or default_download_reel
        self.rng = rng or random.Random()

    @staticmethod
    def build_reel_url(code: str) -> str:
        clean_code = code.strip().strip("/")
        return f"https://www.instagram.com/reel/{clean_code}/"

    def generate_video_reply(
        self,
        reel_code: str,
        caption: str,
        style_examples: str,
        her_profile: str = "",
        live_tone: str = "casual",
    ) -> list[str]:
        """Download reel temporarily, upload to Gemini, and return a specific reply."""
        reel_url = self.build_reel_url(reel_code)
        fd, video_path = tempfile.mkstemp(prefix="temp_reel_", suffix=".mp4")
        os.close(fd)
        # yt-dlp expects either absent target or overwrite; remove empty placeholder first.
        if os.path.exists(video_path):
            os.remove(video_path)

        uploaded_file = None
        try:
            actual_path = self.downloader(reel_url, video_path)
            uploaded_file = self.gemini.files.upload(file=actual_path)
            profile_line = f"\nHer tone & interests: {her_profile}" if her_profile else ""
            prompt = f"""My female best friend sent me this Instagram reel.
Caption: "{caption}"{profile_line}
Current mood/tone: {live_tone}

Watch the video and react to the SPECIFIC funny, relatable, or cute moment inside it in a tone that fits her vibe.
Match my exact Hinglish/English texting style as {self.persona_name} from these examples:
{style_examples}

Rules:
- React to a concrete detail in the video, NOT the generic caption.
- ALWAYS address her as "tum" (tum, tumhe, tumhara, tumhari) — NEVER use "tu", "tera", "teri", or "tujhe".
- NEVER use skull emojis (💀, ☠️). Pick a natural emoji fitting the reel's mood (e.g. 😂 🤣 😜 🥹 ❤️ 🫶 ✨ 😭 😅 🔥 😍 🤭).
- 1 or 2 very short casual bubbles (under 10 words total), no periods at the end.
- Never sound formal or AI-like.

Return ONLY a valid JSON list of 1 or 2 short strings."""
            res = self.gemini.models.generate_content(
                model=self.model,
                contents=[uploaded_file, prompt],
            )
            raw_text = getattr(res, "text", "") or ""
            situation = classify_reel_situation(caption, live_tone)
            fallback_reply = self.rng.choice(SHORT_REEL_REPLIES_BY_SITUATION[situation])
            return clean_json_list(raw_text, fallback=fallback_reply)
        except Exception:
            if caption.strip() and self.gemini is not None:
                try:
                    cap_prompt = f"""My female best friend sent me an Instagram reel with caption: "{caption[:220]}"
Her profile: {her_profile or "casual hinglish banter"}
Mood/tone: {live_tone}
Examples of my texting style:
{style_examples}

Write 1 short natural Hinglish reply reacting to what the reel is about.
Rules:
- ALWAYS address her as "tum" (NEVER "tu", "tera", "teri").
- NEVER use skull emojis (💀, ☠️); pick an emoji fitting the mood (😂 🤣 😜 🥹 ❤️ ✨ 😭 😅 🔥 😍).
- No periods at the end.
Return ONLY a JSON list with 1 short string."""
                    cap_res = self.gemini.models.generate_content(
                        model=self.model,
                        contents=cap_prompt,
                    )
                    cap_text = getattr(cap_res, "text", "") or ""
                    if cap_text.strip():
                        situation = classify_reel_situation(caption, live_tone)
                        fallback_reply = self.rng.choice(SHORT_REEL_REPLIES_BY_SITUATION[situation])
                        return clean_json_list(cap_text, fallback=fallback_reply)
                except Exception:
                    pass
            situation = classify_reel_situation(caption, live_tone)
            return [self.rng.choice(SHORT_REEL_REPLIES_BY_SITUATION[situation])]
        finally:
            if uploaded_file is not None:
                try:
                    self.gemini.files.delete(name=uploaded_file.name)
                except Exception:
                    pass
            if os.path.exists(video_path):
                try:
                    os.remove(video_path)
                except OSError:
                    pass

    def handle_reel(
        self,
        reel_code: str | None,
        caption: str,
        style_examples: str,
        her_profile: str = "",
        live_tone: str = "casual",
    ) -> ReelAction:
        """Choose naturally between react-only (30%), react+reply (45%), or reply-only (25%)."""
        situation = classify_reel_situation(caption, live_tone)
        emoji = self.rng.choice(SITUATIONAL_REACTIONS[situation])
        roll = self.rng.random()
        if roll < 0.30:
            return ReelAction(
                action_type="react",
                reaction=emoji,
                reason=f"emoji_reaction_{situation}",
            )

        also_react = roll < 0.75
        if roll < 0.60 or not reel_code:
            short_reply = self.rng.choice(SHORT_REEL_REPLIES_BY_SITUATION[situation])
            return ReelAction(
                action_type="text",
                reaction=emoji if also_react else None,
                bubbles=[short_reply],
                reason="short_slang_reply" if reel_code else "missing_code_fallback",
            )

        bubbles = self.generate_video_reply(
            reel_code=reel_code,
            caption=caption,
            style_examples=style_examples,
            her_profile=her_profile,
            live_tone=live_tone,
        )
        return ReelAction(
            action_type="text",
            reaction=emoji if also_react else None,
            bubbles=bubbles,
            reason="multimodal_video_reply",
        )

    def handle_fallback_media(self, item_type: str) -> ReelAction:
        """Safely react with varied emojis or skip voice notes, photos, stickers, and likes."""
        if item_type in FALLBACK_MEDIA_TYPES and self.rng.random() < 0.5:
            emoji = self.rng.choice(["❤️", "😂", "🥹", "✨", "🫶", "👌"])
            return ReelAction(
                action_type="react",
                reaction=emoji,
                reason=f"fallback_react_{item_type}",
            )
        return ReelAction(action_type="skip", reason=f"fallback_skip_{item_type}")
