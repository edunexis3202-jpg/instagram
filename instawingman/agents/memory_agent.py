"""Context & Memory Agent: manages rolling chat history, mood cues, and style RAG."""

from __future__ import annotations

from pathlib import Path

from instawingman.agents.analyzer_agent import HerAnalyzerAgent, detect_live_tone
from instawingman.storage import WingmanDB
from instawingman.style_importer import (
    format_style_examples,
    load_style_examples_json,
    retrieve_similar_examples,
)

LOW_ENERGY_MESSAGES = {
    "hmm",
    "hm",
    "hmmm",
    "ok",
    "okay",
    "k",
    "acha",
    "achha",
    "sahi",
    "sahi hai",
    "nice",
    "haan",
    "ha",
    "oh",
    "ohk",
}


class MemoryAgent:
    """Tracks recent conversation state and retrieves matching style examples."""

    def __init__(
        self,
        db: WingmanDB,
        style_examples_file: str | Path | None = None,
    ) -> None:
        self.db = db
        if style_examples_file:
            pairs = load_style_examples_json(style_examples_file)
            if pairs:
                self.db.add_style_pairs(pairs, source="seed")

    def record_her_message(self, content: str, msg_type: str = "text") -> None:
        self.db.add_memory("her", content, msg_type=msg_type)

    def record_my_reply(self, bubbles: list[str], msg_type: str = "text") -> None:
        joined = " | ".join(b.strip() for b in bubbles if b.strip())
        if joined:
            self.db.add_memory("me", joined, msg_type=msg_type)

    def assess_energy(self, message: str) -> str:
        """Classify incoming message energy so replies mirror length naturally."""
        cleaned = message.strip().lower().rstrip(".!?")
        if cleaned in LOW_ENERGY_MESSAGES or len(cleaned) <= 4:
            return "low"
        if len(cleaned) >= 90 or "\n" in cleaned or cleaned.count("?") >= 2:
            return "high"
        return "normal"

    def build_context(
        self,
        incoming_text: str,
        memory_limit: int = 10,
        style_k: int = 6,
    ) -> dict[str, str]:
        """Return formatted style examples, recent memory, and energy hint."""
        all_pairs = self.db.get_all_style_pairs(prefer_real=True)
        top_pairs = retrieve_similar_examples(incoming_text, all_pairs, top_k=style_k)
        style_block = format_style_examples(top_pairs)

        recent = self.db.get_recent_memory(limit=memory_limit)
        memory_lines = [
            f"{'Her' if item['role'] == 'her' else 'Me'} ({item['msg_type']}): {item['content']}"
            for item in recent
        ]
        memory_block = "\n".join(memory_lines) if memory_lines else "(no recent chat history yet)"
        profile = HerAnalyzerAgent.load_profile(self.db)
        profile_block = (
            profile.format_for_prompt()
            if profile is not None
            else "(no analyzed profile yet; keep it playful, casual hinglish)"
        )

        return {
            "style_examples": style_block,
            "recent_memory": memory_block,
            "energy": self.assess_energy(incoming_text),
            "live_tone": detect_live_tone(incoming_text),
            "her_profile": profile_block,
        }
