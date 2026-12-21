"""Style Mimic Agent: generates natural Hinglish/English multi-bubble DM replies."""

from __future__ import annotations

import json
import re
from typing import Any

BANNED_PHRASES = (
    "that's so relatable",
    "thats so relatable",
    "definitely",
    "absolutely",
    "haha yes",
    "tell me more",
    "as an ai",
    "i understand",
)

FORBIDDEN_EMOJIS = ("💀", "☠️", "☠")

_TU_TO_TUM_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\btumhare\b", re.IGNORECASE), "tumhare"),
    (re.compile(r"\btera\b", re.IGNORECASE), "tumhara"),
    (re.compile(r"\bteri\b", re.IGNORECASE), "tumhari"),
    (re.compile(r"\btere\b", re.IGNORECASE), "tumhare"),
    (re.compile(r"\btujhe\b", re.IGNORECASE), "tumhe"),
    (re.compile(r"\btujhko\b", re.IGNORECASE), "tumko"),
    (re.compile(r"\btujhse\b", re.IGNORECASE), "tumse"),
    (re.compile(r"\btujhme\b", re.IGNORECASE), "tumme"),
    (re.compile(r"\btune\b", re.IGNORECASE), "tumne"),
    (re.compile(r"\btu\b", re.IGNORECASE), "tum"),
]


_EMOJI_STRIP_RE = re.compile(
    "["
    "\U0001F300-\U0001F6FF"
    "\U0001F900-\U0001FAFF"
    "\u2600-\u27BF"
    "\uFE0F"
    "\u200D"
    "]+"
)


def strip_all_emojis(text: str) -> str:
    """Remove emojis from plain-text casual chat replies."""
    cleaned = _EMOJI_STRIP_RE.sub("", text)
    return re.sub(r"\s{2,}", " ", cleaned).strip(" ,")


def enforce_tum_and_clean_emojis(text: str) -> str:
    """Replace 'tu' forms with 'tum' forms and strip forbidden skull emojis."""
    cleaned = text
    for bad in FORBIDDEN_EMOJIS:
        cleaned = cleaned.replace(bad, "")
    for pattern, repl in _TU_TO_TUM_PATTERNS:
        cleaned = pattern.sub(repl, cleaned)
    return re.sub(r"\s{2,}", " ", cleaned).strip(" ,")


def clean_json_list(
    raw_text: str,
    fallback: str = "sahi hai",
    strip_emojis: bool = False,
) -> list[str]:
    """Parse Gemini output into 1-2 clean bubbles without trailing periods or skull emojis."""
    cleaned = raw_text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned).strip()

    items: list[str] = []
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, list):
            items = [str(x).strip() for x in parsed if str(x).strip()]
    except (json.JSONDecodeError, TypeError, ValueError):
        if cleaned:
            items = [line.strip() for line in cleaned.splitlines() if line.strip()]

    normalized: list[str] = []
    for item in items[:2]:
        text = item.lower().rstrip(".")
        for phrase in BANNED_PHRASES:
            text = text.replace(phrase, "").strip()
        text = enforce_tum_and_clean_emojis(text)
        if strip_emojis:
            text = strip_all_emojis(text)
        if text:
            normalized.append(text)

    return normalized or [fallback]


class StyleMimicAgent:
    """Generates replies in the user's exact Hinglish texting style."""

    def __init__(
        self,
        gemini_client: Any,
        model: str = "gemini-3.5-flash-lite",
        persona_name: str = "Rishi",
    ) -> None:
        self.gemini = gemini_client
        self.model = model
        self.persona_name = persona_name

    def build_prompt(self, batched_text: str, context: dict[str, str]) -> str:
        energy = context.get("energy", "normal")
        live_tone = context.get("live_tone", "casual")
        her_profile = context.get("her_profile", "(none)")
        energy_rule = (
            "Her message is very short/low-energy, so reply with just 1 tiny casual bubble."
            if energy == "low"
            else "Split your reply into 1 to 2 VERY short messages (like real Instagram DMs)."
        )
        tone_rules = {
            "stressed_or_venting": "She sounds stressed/venting right now—be casually supportive and validating like a close friend without sounding preachy.",
            "playful_teasing": "She is teasing/roasting—banter back playfully in your natural voice.",
            "flirty_banter": "Lean into playful, warm, slightly flirty teasing banter matching your real past exchanges.",
            "excited": "She sounds excited—match her hype naturally in 1-2 short bubbles.",
            "wholesome": "She is being sweet/wholesome—match that warmth lightly without getting cheesy.",
        }
        tone_hint = tone_rules.get(
            live_tone,
            tone_rules.get("flirty_banter", "Match her current chill vibe naturally.")
            if "flirty_banter" in her_profile
            else "Match her current chill vibe naturally.",
        )
        allow_emoji = self._should_allow_emoji(batched_text, live_tone)
        emoji_rule = (
            "You may include at most 1 warm/situational emoji (like 😂 🥹 ❤️ ✨) ONLY if it fits naturally, NEVER 💀."
            if allow_emoji
            else "Do NOT use ANY emojis in this chat reply — keep it pure, natural Hinglish text like 'ha ha' or 'areee nhi'."
        )
        return f"""You are texting my female best friend on Instagram pretending to be me ({self.persona_name}).
Match my EXACT Hinglish/English slang, casual tone, and natural rhythm from these examples:
{context.get("style_examples", "")}

Analyzed profile of her tone & interests:
{her_profile}

Recent conversation context:
{context.get("recent_memory", "(none)")}

Current incoming tone: {live_tone}
Tone instruction: {tone_hint}

Rules:
- {energy_rule}
- ALWAYS address her as "tum" (tum, tumhe, tumhara, tumhari, tumko, tumne) — NEVER use "tu", "tera", "teri", "tujhe", or "tune".
- {emoji_rule}
- Match the exact Hinglish/English mix, inside jokes, and natural vibe shown in the real chat examples above (NO periods at the end, NO robotic punctuation).
- NEVER sound polite, formal, robotic, or like an AI assistant.
- Banned phrases: "that's so relatable", "definitely", "haha yes", "tell me more".

Her message(s):
"{batched_text}"

Return ONLY a valid JSON list of 1 or 2 short strings, e.g. ["areee", "tum bhi na"]."""

    @staticmethod
    def _should_allow_emoji(batched_text: str, live_tone: str) -> bool:
        """Keep normal text chat emoji-free; allow emojis only for emotional/emoji-only turns."""
        if live_tone in ("wholesome", "stressed_or_venting"):
            return True
        stripped_text = strip_all_emojis(batched_text).strip()
        # If her message was basically just an emoji (e.g. "😂"), an expressive emoji fits
        return bool(batched_text.strip()) and not stripped_text

    def generate_reply(
        self,
        batched_text: str,
        context: dict[str, str],
    ) -> list[str]:
        """Generate 1-2 short DM bubbles matching the user's style."""
        live_tone = context.get("live_tone", "casual")
        allow_emoji = self._should_allow_emoji(batched_text, live_tone)
        prompt = self.build_prompt(batched_text, context)
        res = self.gemini.models.generate_content(model=self.model, contents=prompt)
        raw_text = getattr(res, "text", "") or ""
        return clean_json_list(
            raw_text,
            fallback="sahi hai",
            strip_emojis=not allow_emoji,
        )
