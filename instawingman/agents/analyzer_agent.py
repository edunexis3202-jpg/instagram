"""Past Chat & Reel Analyzer Agent: profiles her tone, emojis, and reel interests."""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import Any

from instawingman.storage import WingmanDB

INTEREST_HASHTAG_MAP: dict[str, list[str]] = {
    "cat": ["funnycats", "catreels", "catmemes"],
    "dog": ["funnydogs", "dogreels", "cutedogs"],
    "puppy": ["cutedogs", "dogreels"],
    "pet": ["petreels", "funnyanimals"],
    "exam": ["collegememes", "studentlife", "examstress"],
    "college": ["collegememes", "collegehumor"],
    "study": ["studentmemes", "relatablereels"],
    "coffee": ["coffeelover", "coffeereels"],
    "chai": ["chailover", "indianmemes"],
    "food": ["foodreels", "foodieindia"],
    "travel": ["travelreels", "wanderlust"],
    "trip": ["travelreels", "roadtripreels"],
    "music": ["musicreels", "bollywoodmemes"],
    "song": ["songlyrics", "musicreels"],
    "bestfriend": ["bestfriendmemes", "friendshipreels"],
    "friend": ["bestfriendmemes", "relatablereels"],
    "gym": ["gymmemes", "fitnesshumor"],
    "cricket": ["cricketmemes", "indianmemes"],
    "bollywood": ["bollywoodmemes", "indianmemes"],
    "sleep": ["relatablereels", "lazymemes"],
    "office": ["corporatememes", "workmemes"],
    "job": ["corporatememes", "relatablereels"],
    "coding": ["codingmemes", "techhumor", "programmerhumor"],
    "engineering": ["engineeringmemes", "btechmemes", "techreels"],
    "btech": ["btechmemes", "engineeringmemes"],
    "tech": ["techreels", "techhumor", "codingmemes"],
    "developer": ["programmerhumor", "codingmemes"],
    "software": ["programmerhumor", "techhumor"],
}

HINGLISH_MARKERS = {
    "yaar",
    "bhai",
    "aaj",
    "kal",
    "kya",
    "hai",
    "hu",
    "ho",
    "nahi",
    "nhi",
    "kar",
    "raha",
    "rahi",
    "dekh",
    "oye",
    "sun",
    "acha",
    "sahi",
    "bahut",
    "bhot",
    "mast",
    "scene",
    "tu",
    "tum",
    "tera",
    "teri",
    "mera",
    "meri",
}

EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001F6FF"
    "\U0001F900-\U0001FAFF"
    "\u2600-\u27BF"
    "]+"
)


@dataclass
class HerProfile:
    """Structured persona, tone, and reel-interest profile learned from her history."""

    dominant_tone: str = "playful_casual"
    language_style: str = "hinglish_casual"
    top_emojis: list[str] = field(default_factory=lambda: ["😂", "🥹", "❤️", "✨"])
    interests: list[str] = field(default_factory=lambda: ["friendship", "relatable memes"])
    recommended_hashtags: list[str] = field(
        default_factory=lambda: ["bestfriendmemes", "relatablereels", "indianmemes"]
    )
    reply_guidance: str = (
        "keep it light, teasing, lowercase hinglish, and match her energy without over-explaining"
    )
    chat_summary: str = ""
    sample_count: int = 0

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

    @classmethod
    def from_json(cls, raw: str) -> "HerProfile":
        data = json.loads(raw)
        return cls(
            dominant_tone=str(data.get("dominant_tone", "playful_casual")),
            language_style=str(data.get("language_style", "hinglish_casual")),
            top_emojis=list(data.get("top_emojis", [])) or ["😂", "😭"],
            interests=list(data.get("interests", [])) or ["relatable memes"],
            recommended_hashtags=[
                str(t).strip().lstrip("#")
                for t in data.get("recommended_hashtags", [])
                if str(t).strip()
            ]
            or ["bestfriendmemes", "relatablereels"],
            reply_guidance=str(
                data.get(
                    "reply_guidance",
                    "keep it casual and match her vibe",
                )
            ),
            chat_summary=str(data.get("chat_summary", "")),
            sample_count=int(data.get("sample_count", 0)),
        )

    def format_for_prompt(self) -> str:
        emojis = " ".join(self.top_emojis[:5])
        interests = ", ".join(self.interests[:6])
        summary_part = f" | Chat vibe summary: {self.chat_summary}" if self.chat_summary else ""
        return (
            f"Her dominant tone: {self.dominant_tone} | "
            f"Language style: {self.language_style} | "
            f"Her usual emojis: {emojis} | "
            f"Her interests/reel vibes: {interests} | "
            f"How to reply: {self.reply_guidance}{summary_part}"
        )


def detect_live_tone(text: str) -> str:
    """Classify the immediate tone of her incoming message(s)."""
    lower = text.strip().lower()
    if not lower:
        return "casual"

    sad_markers = (
        "sad",
        "tired",
        "exhausted",
        "stress",
        "stressed",
        "ro rahi",
        "rona",
        "bura",
        "worst",
        "ugh",
        "hate",
        "pareshan",
        "depress",
        "exam",
        "fail",
        "cry",
        "😭",
        "😔",
        "😞",
    )
    teasing_markers = (
        "dumb",
        "idiot",
        "pagal",
        "chup",
        "gadhe",
        "noob",
        "loser",
        "roast",
        "beizzati",
        "lol",
        "lmao",
        "😜",
        "😂",
        "🤣",
    )
    excited_markers = (
        "yay",
        "omg",
        "crazy",
        "insane",
        "mast",
        "awesome",
        "trip",
        "party",
        "guess what",
        "bata",
        "sun",
        "!!",
        "🔥",
        "🥳",
    )
    wholesome_markers = (
        "miss",
        "miss you",
        "thank",
        "thanks",
        "sweet",
        "cute",
        "bestie",
        "best friend",
        "love you",
        "❤️",
        "🥹",
        "💕",
    )

    if any(m in lower for m in sad_markers):
        return "stressed_or_venting"
    if any(m in lower for m in wholesome_markers):
        return "wholesome"
    if any(m in lower for m in teasing_markers):
        return "playful_teasing"
    if any(m in lower for m in excited_markers):
        return "excited"
    if len(lower) <= 5:
        return "low_energy"
    return "casual"


class HerAnalyzerAgent:
    """Analyzes her past chat messages and shared reels to adapt tone & reel selection."""

    def __init__(
        self,
        gemini_client: Any | None = None,
        model: str = "gemini-3.5-flash-lite",
    ) -> None:
        self.gemini = gemini_client
        self.model = model

    def _heuristic_profile(
        self,
        her_texts: list[str],
        reel_captions: list[str],
        default_hashtags: list[str],
    ) -> HerProfile:
        all_lines = her_texts + reel_captions
        combined_lower = " ".join(all_lines).lower()
        tokens = re.findall(r"[a-z]+", combined_lower)

        hinglish_hits = sum(1 for t in tokens if t in HINGLISH_MARKERS)
        language_style = "hinglish_casual" if hinglish_hits >= 2 else "english_casual"

        emoji_counter: Counter[str] = Counter()
        for line in all_lines:
            for match in EMOJI_RE.findall(line):
                for ch in match:
                    emoji_counter[ch] += 1
        top_emojis = [e for e, _ in emoji_counter.most_common(5)] or ["😂", "🥹", "❤️", "✨"]

        tone_counts: Counter[str] = Counter(detect_live_tone(t) for t in her_texts)
        tone_counts.pop("casual", None)
        tone_counts.pop("low_energy", None)
        dominant_tone = (
            tone_counts.most_common(1)[0][0] if tone_counts else "playful_casual"
        )

        interests: list[str] = []
        tags: list[str] = []
        for keyword, mapped_tags in INTEREST_HASHTAG_MAP.items():
            if keyword in combined_lower:
                interests.append(keyword)
                for tag in mapped_tags:
                    if tag not in tags:
                        tags.append(tag)

        for fallback_tag in default_hashtags:
            clean = fallback_tag.strip().lstrip("#")
            if clean and clean not in tags:
                tags.append(clean)

        if not interests:
            interests = ["relatable memes", "friendship"]

        guidance_map = {
            "playful_teasing": "tease back lightly, keep banter quick and witty in lowercase hinglish",
            "stressed_or_venting": "be warm, validating, and casual without sounding preachy or robotic",
            "wholesome": "match her warmth naturally with friendly best-friend energy",
            "excited": "match her hype briefly and ask or react playfully",
            "playful_casual": "keep replies chill, teasing, and short in lowercase hinglish",
        }
        return HerProfile(
            dominant_tone=dominant_tone,
            language_style=language_style,
            top_emojis=top_emojis,
            interests=interests[:8],
            recommended_hashtags=tags[:8],
            reply_guidance=guidance_map.get(
                dominant_tone, "keep replies natural and match her tone"
            ),
            sample_count=len(her_texts) + len(reel_captions),
        )

    def analyze(
        self,
        db: WingmanDB,
        default_hashtags: list[str],
        use_llm: bool = True,
    ) -> HerProfile:
        """Analyze her past chat history + sent reels and persist the resulting profile."""
        real_pairs = db.get_real_style_pairs()
        pair_texts = [
            her for her, _ in (real_pairs if real_pairs else db.get_all_style_pairs())
        ]
        recent_texts = db.get_her_messages(limit=200)
        # Deduplicate while preserving order
        her_texts = list(dict.fromkeys([*pair_texts, *recent_texts]))
        reel_captions = [r["caption"] for r in db.get_her_reels(limit=60) if r.get("caption")]

        baseline = self._heuristic_profile(her_texts, reel_captions, default_hashtags)
        if not use_llm or self.gemini is None or (len(her_texts) + len(reel_captions)) < 2:
            db.set_meta("her_profile", baseline.to_json())
            db.set_meta("last_analyzed_count", str(baseline.sample_count))
            return baseline

        conversation_pairs = real_pairs[-40:] if real_pairs else db.get_all_style_pairs()[-20:]
        pairs_sample = (
            "\n".join(f"Her: {h[:140]} -> Me: {m[:140]}" for h, m in conversation_pairs)
            or "(none)"
        )
        texts_sample = "\n".join(f"- {t[:160]}" for t in her_texts[-80:]) or "(none)"
        reels_sample = "\n".join(f"- {c[:160]}" for c in reel_captions[-40:]) or "(none)"
        prompt = f"""Analyze my female best friend's complete Instagram chat history with me and the reels she sends to build a precise tone, relationship-vibe, and interest profile.

Past back-and-forth exchanges:
{pairs_sample}

Her messages:
{texts_sample}

Reels she has sent / captions:
{reels_sample}

Return ONLY valid JSON with these keys:
- "dominant_tone": short snake_case label (e.g. "playful_teasing", "flirty_banter", "dramatic_relatable", "wholesome", "chill_sarcastic", "stressed_or_venting")
- "language_style": short label (e.g. "hinglish_casual", "english_slang")
- "top_emojis": list of 3-5 emojis she uses or likes
- "interests": list of 3-6 real topics/jokes/vibes visible in HER actual messages & reels (do NOT invent topics not in the chats)
- "recommended_hashtags": list of 4-6 lowercase Instagram reel hashtags without '#' matching her real vibe and humor
- "reply_guidance": 1-2 concise sentences explaining how I should match her exact tone, inside jokes, and banter style
- "chat_summary": 2-3 sentences summarizing her texting personality, how she talks to me, and what topics/banter come up most"""

        try:
            res = self.gemini.models.generate_content(model=self.model, contents=prompt)
            raw = (getattr(res, "text", "") or "").strip()
            raw = raw.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
            parsed = json.loads(raw)

            merged_tags: list[str] = []
            for t in parsed.get("recommended_hashtags", []):
                clean = str(t).strip().lstrip("#").lower()
                if clean and clean not in merged_tags:
                    merged_tags.append(clean)
            for t in baseline.recommended_hashtags:
                if t not in merged_tags:
                    merged_tags.append(t)

            profile = HerProfile(
                dominant_tone=str(parsed.get("dominant_tone") or baseline.dominant_tone),
                language_style=str(parsed.get("language_style") or baseline.language_style),
                top_emojis=list(parsed.get("top_emojis") or baseline.top_emojis)[:5],
                interests=list(parsed.get("interests") or baseline.interests)[:8],
                recommended_hashtags=merged_tags[:8],
                reply_guidance=str(parsed.get("reply_guidance") or baseline.reply_guidance),
                chat_summary=str(parsed.get("chat_summary") or ""),
                sample_count=baseline.sample_count,
            )
        except Exception:
            profile = baseline

        db.set_meta("her_profile", profile.to_json())
        db.set_meta("last_analyzed_count", str(profile.sample_count))
        return profile

    @staticmethod
    def load_profile(db: WingmanDB) -> HerProfile | None:
        raw = db.get_meta("her_profile")
        if not raw:
            return None
        try:
            return HerProfile.from_json(raw)
        except Exception:
            return None
