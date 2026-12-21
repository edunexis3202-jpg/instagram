"""Utilities for importing Instagram JSON chat exports and retrieving style examples."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass
class ParsedChatExport:
    """Extracted text turns and shared reels from a Meta Instagram chat export."""

    style_pairs: list[tuple[str, str]]
    her_messages: list[str]
    her_reels: list[tuple[str, str]]  # (reel_code, caption_or_text)


def decode_ig_text(text: str) -> str:
    """Fix Meta/Instagram JSON export UTF-8-as-Latin-1 mojibake when present."""
    try:
        return text.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text


def load_style_examples_json(json_path: str | Path) -> list[tuple[str, str]]:
    """Load (her, me) style pairs from a JSON list file."""
    path = Path(json_path)
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    pairs: list[tuple[str, str]] = []
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict):
                her = str(item.get("her", "")).strip()
                me = str(item.get("me", "")).strip()
                if her and me:
                    pairs.append((her, me))
    return pairs


def parse_instagram_chat_export_full(
    json_path: str | Path,
    my_name: str,
    her_name: str | None = None,
) -> ParsedChatExport:
    """Parse Meta's Instagram message_*.json export for style pairs, her texts, and her reels."""
    path = Path(json_path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    messages = raw.get("messages", [])
    if not isinstance(messages, list):
        return ParsedChatExport(style_pairs=[], her_messages=[], her_reels=[])

    # Instagram exports messages newest-first; sort ascending by timestamp_ms.
    ordered = sorted(messages, key=lambda m: int(m.get("timestamp_ms", 0)))

    my_lower = my_name.strip().lower()
    her_lower = her_name.strip().lower() if her_name else None

    turns: list[tuple[str, str]] = []
    her_messages: list[str] = []
    her_reels: list[tuple[str, str]] = []

    for msg in ordered:
        sender = decode_ig_text(str(msg.get("sender_name", ""))).strip()
        sender_lower = sender.lower()
        if sender_lower == my_lower:
            role = "me"
        elif her_lower is None or sender_lower == her_lower:
            role = "her"
        else:
            continue

        share = msg.get("share")
        if role == "her" and isinstance(share, dict):
            link = str(share.get("link", "") or "")
            share_text = decode_ig_text(str(share.get("share_text", "") or "")).strip()
            code_match = re.search(r"/(?:reel|p)/([A-Za-z0-9_-]+)", link)
            reel_code = code_match.group(1) if code_match else ""
            if reel_code or share_text:
                her_reels.append((reel_code, share_text or link))

        content = msg.get("content")
        if not content or not isinstance(content, str):
            continue
        text = decode_ig_text(content).strip()
        if not text:
            continue
        # Skip system notifications that Meta injects as plain text
        if text.startswith("Liked a message") or text.startswith("Reacted "):
            continue

        if role == "her":
            her_messages.append(text)

        if turns and turns[-1][0] == role:
            prev_role, prev_text = turns[-1]
            turns[-1] = (prev_role, f"{prev_text} | {text}")
        else:
            turns.append((role, text))

    pairs: list[tuple[str, str]] = []
    for i in range(len(turns) - 1):
        role_a, text_a = turns[i]
        role_b, text_b = turns[i + 1]
        if role_a == "her" and role_b == "me":
            pairs.append((text_a, text_b))

    return ParsedChatExport(
        style_pairs=pairs,
        her_messages=her_messages,
        her_reels=her_reels,
    )


def parse_instagram_chat_export(
    json_path: str | Path,
    my_name: str,
    her_name: str | None = None,
) -> list[tuple[str, str]]:
    """Parse Meta's Instagram message_*.json export into (her_turn, my_reply) pairs."""
    return parse_instagram_chat_export_full(
        json_path=json_path,
        my_name=my_name,
        her_name=her_name,
    ).style_pairs


def _tokenize(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def retrieve_similar_examples(
    query: str,
    pairs: list[tuple[str, str]],
    top_k: int = 6,
) -> list[tuple[str, str]]:
    """Rank style pairs by lexical overlap with `query`, keeping diverse fallback."""
    if not pairs:
        return []
    q_tokens = _tokenize(query)
    scored: list[tuple[float, int, tuple[str, str]]] = []
    for idx, pair in enumerate(pairs):
        her_tokens = _tokenize(pair[0])
        if q_tokens and her_tokens:
            overlap = len(q_tokens & her_tokens)
            union = len(q_tokens | her_tokens)
            score = overlap / union if union else 0.0
        else:
            score = 0.0
        scored.append((score, idx, pair))

    scored.sort(key=lambda item: (-item[0], item[1]))
    return [pair for _, _, pair in scored[:top_k]]


def format_style_examples(pairs: list[tuple[str, str]]) -> str:
    """Format (her, me) pairs into few-shot prompt lines."""
    lines: list[str] = []
    for her_text, my_reply in pairs:
        lines.append(f"Her: {her_text}")
        for bubble in [b.strip() for b in my_reply.split("|") if b.strip()]:
            lines.append(f"Me: {bubble}")
    return "\n".join(lines)
