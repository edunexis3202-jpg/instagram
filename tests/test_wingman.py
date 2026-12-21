"""Unit and integration tests for InstaWingman AI."""

from __future__ import annotations

import json
import random
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

import wingman
from instawingman.agents import (
    HerAnalyzerAgent,
    HerProfile,
    MemoryAgent,
    ReelFinderAgent,
    ReelReplyAgent,
    StyleMimicAgent,
)
from instawingman.agents.analyzer_agent import detect_live_tone
from instawingman.agents.reel_finder_agent import ReelCandidate
from instawingman.agents.reel_reply_agent import (
    REACTION_EMOJIS,
    SITUATIONAL_REACTIONS,
    classify_reel_situation,
)
from instawingman.agents.style_mimic_agent import (
    clean_json_list,
    enforce_tum_and_clean_emojis,
)
from instawingman.config import Settings
from instawingman.dashboard import render_dashboard_html, start_dashboard_server
from instawingman.instagram_client import (
    IncomingMessage,
    InstagrapiAdapter,
    normalize_instagrapi_message,
)
from instawingman.orchestrator import WingmanOrchestrator
from instawingman.reporter import DailyReportNotifier, format_daily_report
from instawingman.storage import WingmanDB
from instawingman.style_importer import (
    decode_ig_text,
    parse_instagram_chat_export,
    parse_instagram_chat_export_full,
    retrieve_similar_examples,
)


class FakeGeminiModels:
    def __init__(self, responses: list[str] | None = None) -> None:
        self.responses = list(responses or ['["bhai", "kya scene 😂"]'])
        self.calls: list[dict] = []

    def generate_content(self, model: str, contents):
        self.calls.append({"model": model, "contents": contents})
        text = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        return SimpleNamespace(text=text)


class FakeGeminiFiles:
    def __init__(self) -> None:
        self.uploaded: list[str] = []
        self.deleted: list[str] = []

    def upload(self, file: str):
        self.uploaded.append(file)
        return SimpleNamespace(name="files/fake-video-123")

    def delete(self, name: str):
        self.deleted.append(name)


class FakeGeminiClient:
    def __init__(self, responses: list[str] | None = None) -> None:
        self.models = FakeGeminiModels(responses=responses)
        self.files = FakeGeminiFiles()


class FakeInstagramClient:
    def __init__(
        self,
        messages: list[IncomingMessage] | None = None,
        hashtag_reels: dict[str, list[ReelCandidate]] | None = None,
    ) -> None:
        self.messages = list(messages or [])
        self.hashtag_reels = dict(hashtag_reels or {})
        self.sent_texts: list[tuple[str, str]] = []
        self.reactions: list[tuple[str, str, str]] = []
        self.shared_reels: list[tuple[str, str]] = []

    def fetch_recent_messages(self, thread_id: str, amount: int = 10) -> list[IncomingMessage]:
        return list(self.messages)

    def send_text(self, thread_id: str, text: str) -> None:
        self.sent_texts.append((thread_id, text))

    def react_message(self, thread_id: str, msg_id: str, emoji: str) -> None:
        self.reactions.append((thread_id, msg_id, emoji))

    def fetch_hashtag_reels(self, tag: str, amount: int = 15) -> list[ReelCandidate]:
        return list(self.hashtag_reels.get(tag, []))

    def share_reel(self, media_id: str, target_user_id: str) -> None:
        self.shared_reels.append((media_id, target_user_id))


class FixedRandom(random.Random):
    """Deterministic Random stub returning queued float values from random()."""

    def __init__(self, floats: list[float]) -> None:
        super().__init__(42)
        self._floats = list(floats)

    def random(self) -> float:
        if self._floats:
            return self._floats.pop(0)
        return super().random()


def test_clean_json_list_normalizes_and_strips_banned_phrases():
    raw = '```json\n["Definitely Bhai.", "That\'s so relatable 😂.", "extra ignored"]\n```'
    result = clean_json_list(raw)
    assert result == ["bhai", "😂"]


def test_enforce_tum_and_clean_emojis():
    assert enforce_tum_and_clean_emojis("tu aur tera mood 💀💀") == "tum aur tumhara mood"
    assert enforce_tum_and_clean_emojis("tujhe teri hoodie dilaunga 💀") == "tumhe tumhari hoodie dilaunga"
    assert clean_json_list('["tu bata 💀."]') == ["tum bata"]


def test_settings_from_env_and_validation(tmp_path: Path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "IG_USERNAME=alt_user\n"
        "IG_PASSWORD=secret\n"
        "TARGET_USERNAME=@bestie\n"
        'INTEREST_HASHTAGS="#memes, #cats"\n'
        "DRY_RUN=true\n",
        encoding="utf-8",
    )
    for key in ("IG_USERNAME", "IG_PASSWORD", "TARGET_USERNAME", "INTEREST_HASHTAGS", "DRY_RUN"):
        monkeypatch.delenv(key, raising=False)

    settings = Settings.from_env(env_file)
    settings.validate_for_live_instagram()
    assert settings.target_username == "bestie"
    assert settings.interest_hashtags == ["memes", "cats"]
    assert settings.dry_run is True

    monkeypatch.delenv("DASHBOARD_PORT", raising=False)
    monkeypatch.setenv("PORT", "10000")
    port_settings = Settings.from_env(env_file)
    assert port_settings.dashboard_port == 10000

    empty = Settings()
    with pytest.raises(ValueError, match="IG_USERNAME"):
        empty.validate_for_live_instagram()


def test_storage_and_chat_importer(tmp_path: Path):
    mojibake = "😂".encode("utf-8").decode("latin-1")
    assert decode_ig_text(mojibake) == "😂"

    export_file = tmp_path / "message_1.json"
    export_payload = {
        "messages": [
            {"sender_name": "Rishi", "timestamp_ms": 4000, "content": "bas chill"},
            {"sender_name": "Rishi", "timestamp_ms": 3000, "content": f"same {mojibake}"},
            {"sender_name": "Bestie", "timestamp_ms": 2000, "content": "bore ho rahi hu"},
            {"sender_name": "Bestie", "timestamp_ms": 1500, "content": "Liked a message"},
            {"sender_name": "Bestie", "timestamp_ms": 1000, "content": "oye"},
        ]
    }
    export_file.write_text(json.dumps(export_payload), encoding="utf-8")

    pairs = parse_instagram_chat_export(export_file, my_name="Rishi", her_name="Bestie")
    assert pairs == [("oye | bore ho rahi hu", "same 😂 | bas chill")]

    with WingmanDB(tmp_path / "test.db") as db:
        inserted = db.add_style_pairs(pairs)
        assert inserted == 1
        assert db.add_style_pairs(pairs) == 0  # Deduplicated

        top = retrieve_similar_examples("bahut bore ho rahi hu", db.get_all_style_pairs(), top_k=2)
        assert top == pairs

        db.mark_msg_seen("m1")
        assert db.is_msg_seen("m1") is True
        assert db.is_msg_seen("m2") is False

        today = "2026-12-21"
        assert db.get_daily_reels_sent_count(today) == 0
        assert db.increment_daily_reels_sent(today) == 1
        assert db.get_daily_reels_sent_count(today) == 1


def test_memory_and_style_mimic_agent(tmp_path: Path):
    with WingmanDB(tmp_path / "mem.db") as db:
        memory = MemoryAgent(db=db, style_examples_file="data/style_examples.json")
        assert memory.assess_energy("hmm") == "low"
        assert memory.assess_energy("kal kya scene hai?") == "normal"
        assert memory.assess_energy("x" * 100) == "high"

        memory.record_her_message("exam hai kal")
        memory.record_my_reply(["all nighter lag raha 💀"])
        ctx = memory.build_context("kal exam hai")
        assert "all nighter" in ctx["recent_memory"]
        assert "Her:" in ctx["style_examples"]

        gemini = FakeGeminiClient(['["bhai", "padh le thoda 💀."]'])
        style = StyleMimicAgent(gemini_client=gemini)
        bubbles = style.generate_reply("kal exam hai", ctx)
        assert bubbles == ["bhai", "padh le thoda"]


def test_normalize_instagrapi_message_handles_clip_and_media_share():
    clip_msg = SimpleNamespace(
        id="101",
        user_id=999,
        item_type="clip",
        text=None,
        clip=SimpleNamespace(code="ABC123", caption_text="funny dog"),
        media_share=None,
    )
    normalized_clip = normalize_instagrapi_message(clip_msg)
    assert normalized_clip.reel_code == "ABC123"
    assert normalized_clip.reel_caption == "funny dog"

    share_msg = SimpleNamespace(
        id="102",
        user_id=999,
        item_type="media_share",
        text=None,
        clip=None,
        media_share=SimpleNamespace(code="XYZ789", caption_text="relatable"),
    )
    normalized_share = normalize_instagrapi_message(share_msg)
    assert normalized_share.reel_code == "XYZ789"
    assert normalized_share.reel_caption == "relatable"

    xma_msg = SimpleNamespace(
        id="103",
        user_id=999,
        item_type="xma_clip",
        text=None,
        clip=None,
        media_share=None,
        xma_share=SimpleNamespace(
            video_url="https://www.instagram.com/reel/XMA999/?igsh=123",
            title="hoodie winter meme",
            header_title_text="memer",
        ),
    )
    normalized_xma = normalize_instagrapi_message(xma_msg)
    assert normalized_xma.reel_code == "XMA999"
    assert normalized_xma.reel_caption == "hoodie winter meme"


def test_reel_reply_agent_branches_and_cleanup(tmp_path: Path):
    gemini = FakeGeminiClient(['["the cat jumped 😂."]'])
    downloaded_urls: list[str] = []

    def fake_downloader(url: str, output_path: str) -> str:
        downloaded_urls.append(url)
        Path(output_path).write_bytes(b"fake-mp4-bytes")
        return output_path

    # 1) roll=0.10 -> situational emoji reaction (cute caption -> cute emojis, no skull)
    agent_react = ReelReplyAgent(
        gemini_client=gemini,
        downloader=fake_downloader,
        rng=FixedRandom([0.10] * 5),
    )
    act1 = agent_react.handle_reel("CODE1", "cute cat love", "Her: hi\nMe: hey")
    assert act1.action_type == "react"
    assert act1.reaction in SITUATIONAL_REACTIONS["cute"]
    assert classify_reel_situation("funny comedy meme 😂", "casual") == "funny"
    assert classify_reel_situation("party trip vibes 🔥", "excited") == "hype"
    assert classify_reel_situation("exam stress cry 😭", "stressed_or_venting") == "sad_or_relatable"

    # 2) roll=0.45 -> situational react + short slang reply (after choice consumes first 0.10)
    agent_slang = ReelReplyAgent(
        gemini_client=gemini,
        downloader=fake_downloader,
        rng=FixedRandom([0.10, 0.45]),
    )
    act2 = agent_slang.handle_reel("CODE2", "cap", "Her: hi\nMe: hey")
    assert act2.action_type == "text"
    assert act2.reaction in REACTION_EMOJIS
    assert act2.reason == "short_slang_reply"

    # 3) roll=0.80 -> multimodal video download + Gemini upload + delete + temp cleanup
    agent_video = ReelReplyAgent(
        gemini_client=gemini,
        downloader=fake_downloader,
        rng=FixedRandom([0.10, 0.80]),
    )
    act3 = agent_video.handle_reel("CODE3", "cat jump", "Her: hi\nMe: hey")
    assert act3.action_type == "text"
    assert act3.bubbles == ["the cat jumped 😂"]
    assert downloaded_urls == ["https://www.instagram.com/reel/CODE3/"]
    assert len(gemini.files.uploaded) == 1
    assert gemini.files.deleted == ["files/fake-video-123"]
    assert not Path(gemini.files.uploaded[0]).exists()

    # 4) fallback media
    act4 = agent_react.handle_fallback_media("voice_media")
    assert act4.action_type == "react"
    assert act4.reaction in {"❤️", "😂", "🥹", "✨", "🫶", "👌"}


def test_reel_finder_agent_dedup_and_daily_cap(tmp_path: Path):
    with WingmanDB(tmp_path / "finder.db") as db:
        db.record_sent_reel("pk_old", code="OLD", hashtag="memes")
        ig = FakeInstagramClient(
            hashtag_reels={
                "memes": [
                    ReelCandidate(media_id="m_old", pk="pk_old", code="OLD", caption="old", hashtag="memes"),
                    ReelCandidate(media_id="m_new", pk="pk_new", code="NEW1", caption="cat meme", hashtag="memes"),
                ]
            }
        )
        gemini = FakeGeminiClient(['{"index": 0}'])
        finder = ReelFinderAgent(
            gemini_client=gemini,
            daily_start_hour=14,
            daily_end_hour=20,
            daily_cap=1,
            peak_hours=[16],
        )

        # Outside window -> None
        outside = finder.pick_and_send(ig, db, "999", ["memes"], now=datetime(2026, 12, 21, 11, 0))
        assert outside is None

        # Inside window -> sends NEW1
        sent = finder.pick_and_send(ig, db, "999", ["memes"], now=datetime(2026, 12, 21, 16, 0))
        assert sent is not None
        assert sent.code == "NEW1"
        assert ig.shared_reels == [("m_new", "999")]
        assert db.is_reel_sent("pk_new") is True

        # Daily cap reached -> second attempt returns None
        second = finder.pick_and_send(ig, db, "999", ["memes"], now=datetime(2026, 12, 21, 17, 0))
        assert second is None


def test_orchestrator_end_to_end_batching_and_no_double_reply(tmp_path: Path):
    settings = Settings(
        target_username="bestie",
        interest_hashtags=["funnycats"],
        daily_reel_start_hour=14,
        daily_reel_end_hour=20,
        daily_reel_cap=1,
    )
    messages = [
        IncomingMessage(msg_id="1", user_id="111", item_type="text", text="ignore me (my own msg)"),
        IncomingMessage(msg_id="2", user_id="999", item_type="text", text="oye sun"),
        IncomingMessage(msg_id="3", user_id="999", item_type="text", text="bahut bore ho rahi hu"),
        IncomingMessage(msg_id="4", user_id="999", item_type="clip", reel_code="REEL42", reel_caption="dog"),
        IncomingMessage(msg_id="5", user_id="999", item_type="voice_media"),
    ]
    ig = FakeInstagramClient(
        messages=messages,
        hashtag_reels={
            "funnycats": [
                ReelCandidate(media_id="cat_1", pk="pk_cat_1", code="CAT1", caption="cute cat", hashtag="funnycats")
            ]
        },
    )
    gemini = FakeGeminiClient(['["haan bol", "kya plan hai 😂"]'])

    with WingmanDB(tmp_path / "orch.db") as db:
        memory = MemoryAgent(db=db, style_examples_file="data/style_examples.json")
        style = StyleMimicAgent(gemini_client=gemini)
        reel_reply = ReelReplyAgent(gemini_client=gemini, rng=FixedRandom([0.10, 0.10, 0.10]))
        reel_finder = ReelFinderAgent(gemini_client=None, daily_start_hour=14, daily_end_hour=20, daily_cap=1, peak_hours=[15])

        sleeps: list[float] = []
        orch = WingmanOrchestrator(
            settings=settings,
            db=db,
            ig_client=ig,
            memory_agent=memory,
            style_agent=style,
            reel_reply_agent=reel_reply,
            reel_finder_agent=reel_finder,
            sleep_fn=sleeps.append,
        )

        report = orch.run_once(
            thread_id="thread_1",
            target_user_id="999",
            now=datetime(2026, 12, 21, 15, 30),
            apply_delays=False,
        )
        assert report.processed_messages == 4
        assert report.sent_text_bubbles == ["haan bol", "kya plan hai"]
        assert report.sent_daily_reel_code == "CAT1"
        assert ig.sent_texts == [
            ("thread_1", "haan bol"),
            ("thread_1", "kya plan hai"),
        ]
        assert len(ig.reactions) == 2  # 1 reel reaction + 1 voice_media fallback reaction
        assert ig.reactions[0][2] in REACTION_EMOJIS
        assert ig.shared_reels == [("cat_1", "999")]

        # Re-running with same inbox must NOT duplicate any reply or reel
        second_report = orch.run_once(
            thread_id="thread_1",
            target_user_id="999",
            now=datetime(2026, 12, 21, 16, 0),
            apply_delays=False,
        )
        assert second_report.processed_messages == 0
        assert second_report.sent_text_bubbles == []
        assert second_report.sent_daily_reel_code is None


def test_cli_import_and_simulate(tmp_path: Path, monkeypatch, capsys):
    db_path = tmp_path / "cli.db"
    monkeypatch.setenv("DB_FILE", str(db_path))
    monkeypatch.setenv("STYLE_EXAMPLES_FILE", "data/style_examples.json")

    export_file = tmp_path / "chat.json"
    export_file.write_text(
        json.dumps(
            {
                "messages": [
                    {"sender_name": "Rishi", "timestamp_ms": 2000, "content": "bol bhai"},
                    {"sender_name": "Her", "timestamp_ms": 1000, "content": "sun na"},
                ]
            }
        ),
        encoding="utf-8",
    )

    rc = wingman.main(["--import-chat", str(export_file), "--my-name", "Rishi", "--her-name", "Her"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Imported 1 new style pairs" in out

    rc_missing = wingman.main(["--import-chat", str(tmp_path / "missing.json"), "--my-name", "Rishi"])
    assert rc_missing == 2
    assert "Chat export file not found" in capsys.readouterr().err

    rc_analyze = wingman.main(["--analyze"])
    assert rc_analyze == 0
    analyze_out = capsys.readouterr().out
    assert "dominant_tone" in analyze_out

    monkeypatch.setattr(wingman, "build_gemini_client", lambda api_key: FakeGeminiClient(['["bol kya hua"]']))
    rc2 = wingman.main(["--simulate", "sun na"])
    assert rc2 == 0
    out2 = capsys.readouterr().out
    assert "Rishi: bol kya hua" in out2


def test_her_analyzer_and_export_reel_extraction(tmp_path: Path):
    export_file = tmp_path / "export_with_reels.json"
    export_file.write_text(
        json.dumps(
            {
                "messages": [
                    {
                        "sender_name": "Her",
                        "timestamp_ms": 3000,
                        "share": {
                            "link": "https://www.instagram.com/reel/C9CATREEL/",
                            "share_text": "cute cat sleeping on laptop 😂",
                        },
                    },
                    {
                        "sender_name": "Her",
                        "timestamp_ms": 2000,
                        "content": "tu bahut dumb hai yaar 💀",
                    },
                    {
                        "sender_name": "Rishi",
                        "timestamp_ms": 2500,
                        "content": "chup kar 😂",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )

    parsed = parse_instagram_chat_export_full(export_file, my_name="Rishi", her_name="Her")
    assert parsed.her_reels == [("C9CATREEL", "cute cat sleeping on laptop 😂")]
    assert parsed.style_pairs == [("tu bahut dumb hai yaar 💀", "chup kar 😂")]

    assert detect_live_tone("aaj exam ka bahut stress hai 😭") == "stressed_or_venting"
    assert detect_live_tone("tu kitna dumb hai lol 💀") == "playful_teasing"
    assert detect_live_tone("yayyy trip confirm ho gaya!!") == "excited"

    with WingmanDB(tmp_path / "analyze.db") as db:
        db.add_style_pairs(parsed.style_pairs)
        for text in parsed.her_messages:
            db.add_memory("her", text)
        for code, cap in parsed.her_reels:
            db.add_her_reel(code, cap, source="json_export")

        gemini = FakeGeminiClient(
            [
                json.dumps(
                    {
                        "dominant_tone": "playful_teasing",
                        "language_style": "hinglish_casual",
                        "top_emojis": ["💀", "😂"],
                        "interests": ["cats", "teasing banter"],
                        "recommended_hashtags": ["catmemes", "funnycats"],
                        "reply_guidance": "roast back lightly in lowercase hinglish",
                    }
                )
            ]
        )
        analyzer = HerAnalyzerAgent(gemini_client=gemini)
        profile = analyzer.analyze(db, default_hashtags=["indianmemes"], use_llm=True)
        assert profile.dominant_tone == "playful_teasing"
        assert "catmemes" in profile.recommended_hashtags
        assert "indianmemes" in profile.recommended_hashtags

        loaded = HerAnalyzerAgent.load_profile(db)
        assert loaded is not None
        assert loaded.dominant_tone == "playful_teasing"

        # StyleMimic prompt incorporates her profile + live stressed tone
        memory = MemoryAgent(db=db)
        ctx = memory.build_context("yaar exam ka bahut stress hai 😭")
        assert ctx["live_tone"] == "stressed_or_venting"
        assert "playful_teasing" in ctx["her_profile"]
        prompt = StyleMimicAgent(gemini_client=gemini).build_prompt(
            "yaar exam ka bahut stress hai 😭", ctx
        )
        assert "stressed/venting" in prompt


def test_orchestrator_syncs_past_history_and_sends_tone_matched_reel(tmp_path: Path):
    settings = Settings(
        target_username="bestie",
        interest_hashtags=["fallbacktag"],
        daily_reel_start_hour=14,
        daily_reel_end_hour=20,
        daily_reel_cap=1,
    )
    # Chronological messages: past exchange (1->2->3) followed by new unread message (4)
    messages = [
        IncomingMessage(msg_id="1", user_id="999", item_type="text", text="ye cat reel dekh 😂"),
        IncomingMessage(msg_id="2", user_id="999", item_type="clip", reel_code="OLD_CAT", reel_caption="funny cat sleeping"),
        IncomingMessage(msg_id="3", user_id="111", item_type="text", text="bhai cute hai 😂"),
        IncomingMessage(msg_id="4", user_id="999", item_type="text", text="aaj bahut stress hai yaar 😭"),
    ]
    ig = FakeInstagramClient(
        messages=messages,
        hashtag_reels={
            "funnycats": [
                ReelCandidate(media_id="cat_m1", pk="cat_pk1", code="CAT_TONE_1", caption="cat cheering you up", hashtag="funnycats"),
                ReelCandidate(media_id="cat_m2", pk="cat_pk2", code="CAT_TONE_2", caption="random meme", hashtag="funnycats"),
            ]
        },
    )
    gemini = FakeGeminiClient(
        [
            '{"dominant_tone": "playful_casual", "language_style": "hinglish_casual", "top_emojis": ["😂"], "interests": ["cats"], "recommended_hashtags": ["funnycats"], "reply_guidance": "be supportive when stressed"}',
            '["chill kar yaar", "sab sort ho jayega"]',
            '{"index": 0}',
            '["ye dekh mood thik ho jayega"]',
        ]
    )

    with WingmanDB(tmp_path / "sync.db") as db:
        memory = MemoryAgent(db=db, style_examples_file="data/style_examples.json")
        style = StyleMimicAgent(gemini_client=gemini)
        reel_reply = ReelReplyAgent(gemini_client=gemini)
        reel_finder = ReelFinderAgent(
            gemini_client=gemini,
            daily_start_hour=14,
            daily_end_hour=20,
            daily_cap=1,
            peak_hours=[15],
            rng=FixedRandom([0.10] * 12),
        )
        analyzer = HerAnalyzerAgent(gemini_client=gemini)
        orch = WingmanOrchestrator(
            settings=settings,
            db=db,
            ig_client=ig,
            memory_agent=memory,
            style_agent=style,
            reel_reply_agent=reel_reply,
            reel_finder_agent=reel_finder,
            analyzer_agent=analyzer,
        )

        report = orch.run_once(
            thread_id="thread_1",
            target_user_id="999",
            now=datetime(2026, 12, 21, 15, 0),
            apply_delays=False,
        )

        # Only message "4" should be replied to; "1" and "2" were bootstrapped as past history.
        assert report.processed_messages == 1
        assert report.sent_text_bubbles == ["chill kar yaar", "sab sort ho jayega"]
        assert report.sent_daily_reel_code == "CAT_TONE_1"
        assert db.get_meta("history_synced") == "1"
        assert len(db.get_her_reels()) == 1
        assert db.get_her_reels()[0]["reel_code"] == "OLD_CAT"
        assert ("thread_1", "ye dekh mood thik ho jayega") in ig.sent_texts


def test_instagrapi_adapter_login_falls_back_to_legacy_and_supports_sessionid(tmp_path: Path, monkeypatch):
    class FakeRawClient:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def load_settings(self, path: str) -> None:
            self.calls.append(f"load:{path}")

        def login(self, username: str, password: str, verification_code: str = "") -> bool:
            self.calls.append("login")
            raise RuntimeError("USDID Registration Failed")

        def login_legacy(self, username: str, password: str, verification_code: str = "") -> bool:
            self.calls.append("login_legacy")
            return True

        def login_by_sessionid(self, sessionid: str) -> bool:
            self.calls.append(f"sessionid:{sessionid}")
            return True

        def dump_settings(self, path: str) -> None:
            Path(path).write_text("{}", encoding="utf-8")

    session_file = tmp_path / "sess.json"
    fake_cl = FakeRawClient()
    adapter = InstagrapiAdapter(
        username="u",
        password="p",
        session_file=str(session_file),
    )
    monkeypatch.setattr(adapter, "_create_client", lambda: fake_cl)
    adapter.login()
    assert fake_cl.calls == ["login", "login_legacy"]
    assert session_file.exists()

    fake_cl_sid = FakeRawClient()
    adapter_sid = InstagrapiAdapter(
        session_file=str(session_file),
        session_id="1234567890%3Aabcdef",
    )
    monkeypatch.setattr(adapter_sid, "_create_client", lambda: fake_cl_sid)
    adapter_sid.login()
    assert fake_cl_sid.calls == [f"load:{session_file}", "sessionid:1234567890%3Aabcdef"]


def test_cli_send_reel_force_outside_window(tmp_path: Path, monkeypatch, capsys):
    db_path = tmp_path / "send_reel.db"
    monkeypatch.setenv("DB_FILE", str(db_path))
    monkeypatch.setenv("IG_SESSION_ID", "1234567890%3Aabcdef")
    monkeypatch.setenv("TARGET_USERNAME", "bestie")
    monkeypatch.setenv("INTEREST_HASHTAGS", "bestfriendmemes")
    monkeypatch.setenv("STYLE_EXAMPLES_FILE", str(tmp_path / "no_styles.json"))
    monkeypatch.setenv("DRY_RUN", "false")
    monkeypatch.setenv("DAILY_REEL_START_HOUR", "23")
    monkeypatch.setenv("DAILY_REEL_END_HOUR", "23")

    fake_ig = FakeInstagramClient(
        messages=[IncomingMessage(msg_id="1", user_id="111", item_type="text", text="hey")],
        hashtag_reels={
            "bestfriendmemes": [
                ReelCandidate(media_id="m1", pk="pk1", code="R1", caption="c1", hashtag="bestfriendmemes"),
                ReelCandidate(media_id="m2", pk="pk2", code="R2", caption="c2", hashtag="bestfriendmemes"),
            ]
        },
    )
    fake_ig.login = lambda: None
    fake_ig.resolve_target_thread = lambda username: ("999", "thread_1")

    monkeypatch.setattr(wingman, "InstagrapiAdapter", lambda **kwargs: fake_ig)
    monkeypatch.setattr(wingman, "build_gemini_client", lambda api_key: FakeGeminiClient(['{"index": 0}', '["ye dekh"]']))

    rc = wingman.main(["--send-reel", "--count", "2"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Sent 2 reel(s):" in out
    assert len(fake_ig.shared_reels) == 2


def test_explore_reels_fallback_when_hashtags_empty(tmp_path: Path):
    ig = FakeInstagramClient(messages=[], hashtag_reels={"emptytag": []})
    ig.fetch_explore_reels = lambda amount=15: [
        ReelCandidate(media_id="exp_1", pk="pk_exp_1", code="EXP1", caption="college stress meme", hashtag="explore_reels")
    ]
    with WingmanDB(tmp_path / "explore.db") as db:
        finder = ReelFinderAgent(gemini_client=None)
        sent = finder.pick_and_send(
            ig_client=ig,
            db=db,
            target_user_id="999",
            hashtags=["emptytag"],
            force=True,
        )
        assert sent is not None
        assert sent.code == "EXP1"
        assert ig.shared_reels == [("exp_1", "999")]


def test_real_style_pairs_prioritized_over_seed_and_analyze_full_cli(tmp_path: Path, monkeypatch, capsys):
    db_path = tmp_path / "full_analyze.db"
    monkeypatch.setenv("DB_FILE", str(db_path))
    monkeypatch.setenv("IG_SESSION_ID", "1234567890%3Aabcdef")
    monkeypatch.setenv("TARGET_USERNAME", "bestie")
    monkeypatch.setenv("INTEREST_HASHTAGS", "bestfriendmemes")
    monkeypatch.setenv("STYLE_EXAMPLES_FILE", "data/style_examples.json")

    fake_ig = FakeInstagramClient(
        messages=[
            IncomingMessage(msg_id="1", user_id="999", item_type="text", text="Nhi babuu usse phle"),
            IncomingMessage(msg_id="2", user_id="999", item_type="xma_clip", reel_code="XMA_REEL1", reel_caption="hoodie reel"),
            IncomingMessage(msg_id="3", user_id="111", item_type="text", text="Meri hoodie kab dilaogi"),
        ]
    )
    fake_ig.login = lambda: None
    fake_ig.resolve_target_thread = lambda username: ("999", "thread_1")

    monkeypatch.setattr(wingman, "InstagrapiAdapter", lambda **kwargs: fake_ig)
    monkeypatch.setattr(
        wingman,
        "build_gemini_client",
        lambda api_key: FakeGeminiClient(
            [
                json.dumps(
                    {
                        "dominant_tone": "playful_banter",
                        "language_style": "hinglish_casual",
                        "top_emojis": ["😂", "😜"],
                        "interests": ["hoodie teasing", "playful banter"],
                        "recommended_hashtags": ["bestfriendmemes"],
                        "reply_guidance": "keep playful banter about hoodies",
                        "chat_summary": "She teases affectionately and uses Hinglish banter.",
                    }
                )
            ]
        ),
    )

    rc = wingman.main(["--analyze-full"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Complete Chat & Reel Analysis" in out
    assert "playful_banter" in out

    with WingmanDB(db_path) as db:
        memory = MemoryAgent(db=db, style_examples_file="data/style_examples.json")
        ctx = memory.build_context("hoodie kab")
        # Should use real DM pairs, not seed exam/college pairs
        assert "Meri hoodie kab dilaogi" in ctx["style_examples"]
        assert "all nighter" not in ctx["style_examples"]
        assert len(db.get_her_reels()) == 1
        assert db.get_her_reels()[0]["reel_code"] == "XMA_REEL1"


def test_active_chat_fast_reply_and_adaptive_polling(tmp_path: Path):
    from datetime import timezone

    settings = Settings(
        instant_start_hour=8,
        instant_end_hour=21,
        instant_reply_min_sec=2,
        instant_reply_max_sec=8,
        min_reply_delay_sec=30,
        max_reply_delay_sec=90,
        busy_delay_prob=0.0,
        fast_reply_min_sec=5,
        fast_reply_max_sec=15,
        active_chat_window_sec=300,
        poll_min_sec=120,
        poll_max_sec=240,
        active_poll_min_sec=8,
        active_poll_max_sec=16,
    )
    ig = FakeInstagramClient()
    gemini = FakeGeminiClient(['["haan bolo"]'])
    with WingmanDB(tmp_path / "fast_chat.db") as db:
        orch = WingmanOrchestrator(
            settings=settings,
            db=db,
            ig_client=ig,
            memory_agent=MemoryAgent(db=db),
            style_agent=StyleMimicAgent(gemini_client=gemini),
            reel_reply_agent=ReelReplyAgent(gemini_client=gemini),
            reel_finder_agent=ReelFinderAgent(gemini_client=None),
        )
        # Daytime (11:00) -> instant reply (2..8) and fast poll (8..16)
        t_day = datetime(2026, 12, 21, 11, 0, tzinfo=timezone.utc)
        assert orch.is_instant_hour(now=t_day) is True
        assert 2 <= orch.compute_reply_delay(now=t_day) <= 8
        assert 8 <= orch.compute_poll_interval(now=t_day) <= 16

        # Late night idle (23:00) -> normal situational delay (30..90) and idle poll (120..240)
        t_night = datetime(2026, 12, 21, 23, 0, tzinfo=timezone.utc)
        assert orch.is_instant_hour(now=t_night) is False
        assert 30 <= orch.compute_reply_delay(now=t_night) <= 90
        assert 120 <= orch.compute_poll_interval(now=t_night) <= 240

        # After sending a reply, active chat mode activates even at night
        orch.send_human_bubbles("thread_1", ["bolo"], apply_delays=False)
        t_recent = datetime.now(timezone.utc)
        assert orch.is_in_active_chat(now=t_recent) is True


def test_reel_finder_spacing_and_caption_fallback(tmp_path: Path):
    from datetime import timedelta

    ig = FakeInstagramClient(
        messages=[],
        hashtag_reels={
            "memes": [
                ReelCandidate(media_id="m1", pk="pk1", code="C1", caption="c1", hashtag="memes"),
                ReelCandidate(media_id="m2", pk="pk2", code="C2", caption="c2", hashtag="memes"),
            ]
        },
    )
    with WingmanDB(tmp_path / "spacing.db") as db:
        finder = ReelFinderAgent(
            gemini_client=None,
            daily_start_hour=9,
            daily_end_hour=23,
            daily_cap=25,
            min_interval_sec=600,
            peak_hours=[11],
            peak_interval_sec=600,
        )
        t1 = datetime(2026, 12, 21, 11, 0)
        first = finder.pick_and_send(ig, db, "999", ["memes"], now=t1)
        assert first is not None

        # 2 minutes later -> blocked by min_interval_sec=600
        too_soon = finder.pick_and_send(ig, db, "999", ["memes"], now=t1 + timedelta(minutes=2))
        assert too_soon is None

        # 11 minutes later -> sends 2nd reel
        second = finder.pick_and_send(ig, db, "999", ["memes"], now=t1 + timedelta(minutes=11))
        assert second is not None
        assert len(ig.shared_reels) == 2

    # Peak windows (8, 13, 14, 20) + mutual reel mirroring when she sends reels continuously
    ig_peak = FakeInstagramClient(
        messages=[],
        hashtag_reels={
            "memes": [
                ReelCandidate(media_id=f"pm{i}", pk=f"ppk{i}", code=f"PC{i}", caption=f"cap {i}", hashtag="memes")
                for i in range(1, 10)
            ]
        },
    )
    with WingmanDB(tmp_path / "peak_offpeak.db") as db_peak:
        finder_peak = ReelFinderAgent(
            gemini_client=None,
            daily_start_hour=8,
            daily_end_hour=22,
            daily_cap=55,
            peak_hours=[8, 13, 14, 20],
            peak_interval_sec=35,
            peak_hourly_cap=2,
            offpeak_daily_cap=0,
            mutual_window_sec=600,
        )
        # 8:00 AM (peak): sends 1st, blocked at +15s, sends 2nd at +40s, then hits peak_hourly_cap=2
        t_8am = datetime(2026, 12, 21, 8, 0)
        assert finder_peak.pick_and_send(ig_peak, db_peak, "999", ["memes"], now=t_8am) is not None
        assert finder_peak.pick_and_send(ig_peak, db_peak, "999", ["memes"], now=t_8am + timedelta(seconds=15)) is None
        assert finder_peak.pick_and_send(ig_peak, db_peak, "999", ["memes"], now=t_8am + timedelta(seconds=40)) is not None
        assert finder_peak.pick_and_send(ig_peak, db_peak, "999", ["memes"], now=t_8am + timedelta(seconds=90)) is None

        # 10:00 AM (off-peak, no incoming reels from her): sends nothing
        t_10am = datetime(2026, 12, 21, 10, 0)
        assert finder_peak.pick_and_send(ig_peak, db_peak, "999", ["memes"], now=t_10am) is None

        # She sends 2 reels continuously at 10:05 AM -> bot mirrors her and sends a reel back!
        t_burst = datetime(2026, 12, 21, 10, 5)
        ReelFinderAgent.record_her_reel_activity(db_peak, now=t_burst)
        ReelFinderAgent.record_her_reel_activity(db_peak, now=t_burst + timedelta(seconds=10))
        assert finder_peak.pick_and_send(ig_peak, db_peak, "999", ["memes"], now=t_burst + timedelta(seconds=20)) is not None

        # 1:00 PM (peak): opens fresh peak hourly quota!
        assert finder_peak.pick_and_send(ig_peak, db_peak, "999", ["memes"], now=datetime(2026, 12, 21, 13, 0)) is not None


def test_incoming_reel_burst_reacts_to_earlier_and_replies_to_latest(tmp_path: Path):
    settings = Settings(target_username="bestie", offpeak_daily_cap=0)
    messages = [
        IncomingMessage(msg_id="r1", user_id="999", item_type="clip", reel_code="C1", reel_caption="funny meme 😂"),
        IncomingMessage(msg_id="r2", user_id="999", item_type="clip", reel_code="C2", reel_caption="cute cat 🥹"),
        IncomingMessage(msg_id="r3", user_id="999", item_type="xma_clip", reel_code="C3", reel_caption="comedy"),
    ]
    ig = FakeInstagramClient(messages=messages)
    gemini = FakeGeminiClient(['["ye toh tum hi ho 😂"]'])
    with WingmanDB(tmp_path / "burst.db") as db:
        orch = WingmanOrchestrator(
            settings=settings,
            db=db,
            ig_client=ig,
            memory_agent=MemoryAgent(db=db),
            style_agent=StyleMimicAgent(gemini_client=gemini),
            reel_reply_agent=ReelReplyAgent(gemini_client=gemini, rng=FixedRandom([0.40])),
            reel_finder_agent=ReelFinderAgent(gemini_client=None, offpeak_daily_cap=0),
        )
        report = orch.process_unseen_messages("thread_1", "999", apply_delays=False)
        assert report.processed_messages == 3
        # All 3 reels get situational emoji reactions, and 3rd reel also gets a text reply
        assert len(ig.reactions) == 3
        assert len(ig.sent_texts) == 1


def test_chat_strips_emojis_in_casual_chat_but_allows_for_wholesome_or_emoji_only(tmp_path: Path):
    gemini = FakeGeminiClient(
        [
            '["haan sab badhiya 😂"]',
            '["aww thank you 🥹"]',
            '["kya hua 😂"]',
        ]
    )
    with WingmanDB(tmp_path / "emoji_policy.db") as db:
        memory = MemoryAgent(db=db)
        style = StyleMimicAgent(gemini_client=gemini)

        casual_ctx = memory.build_context("kya kar rahe ho")
        assert style.generate_reply("kya kar rahe ho", casual_ctx) == ["haan sab badhiya"]

        wholesome_ctx = memory.build_context("miss you yaar ❤️")
        assert style.generate_reply("miss you yaar ❤️", wholesome_ctx) == ["aww thank you 🥹"]

        emoji_only_ctx = memory.build_context("😂")
        assert style.generate_reply("😂", emoji_only_ctx) == ["kya hua 😂"]


def test_randomized_daily_and_hourly_reel_caps(tmp_path: Path):
    with WingmanDB(tmp_path / "rand_caps.db") as db:
        finder = ReelFinderAgent(
            gemini_client=None,
            daily_cap_min=45,
            daily_cap_max=62,
            peak_hourly_min=11,
            peak_hourly_max=21,
            peak_interval_min_sec=25,
            peak_interval_max_sec=65,
        )
        day_cap = finder.get_effective_daily_cap("2026-12-21", db)
        assert 45 <= day_cap <= 62
        # Persisted for the same day
        assert finder.get_effective_daily_cap("2026-12-21", db) == day_cap

        hr_cap = finder.get_effective_peak_hourly_cap(datetime(2026, 12, 21, 8, 0), db)
        assert 11 <= hr_cap <= 21
        assert finder.get_effective_peak_hourly_cap(datetime(2026, 12, 21, 8, 0), db) == hr_cap


def test_resolve_hashtags_blends_engineering_and_profile_tags():
    profile = HerProfile(
        recommended_hashtags=[f"ptag{i}" for i in range(8)]
    )
    finder = ReelFinderAgent(gemini_client=None)
    blended = finder.resolve_hashtags(
        ["engineeringmemes", "codingmemes", "techhumor"],
        her_profile=profile,
    )
    top_six = blended[:6]
    assert any(t in top_six for t in ("engineeringmemes", "codingmemes", "techhumor"))
    assert any(t.startswith("ptag") for t in top_six)

    # ReelReplyAgent caption fallback when yt-dlp download fails
    def failing_dl(url: str, path: str) -> str:
        raise RuntimeError("dl blocked")

    gemini = FakeGeminiClient(['["tumhari hoodie wali baat yaad aa gayi 😂"]'])
    reply_agent = ReelReplyAgent(
        gemini_client=gemini,
        downloader=failing_dl,
        rng=FixedRandom([0.10, 0.80]),
    )
    action = reply_agent.handle_reel("CODE_CAP", "winter hoodie couple meme", "Her: hi\nMe: hey")
    assert action.action_type == "text"
    assert action.bubbles == ["tumhari hoodie wali baat yaad aa gayi 😂"]


def test_daily_report_notifier_dashboard_and_cli_report(tmp_path: Path, monkeypatch, capsys):
    import socket
    import urllib.request

    db_path = tmp_path / "report.db"
    today = "2026-12-21"

    with WingmanDB(db_path) as db:
        db.log_activity("text_reply", her_input="kya kar rahe ho", bot_output="bas chill 😂", local_date=today)
        db.log_activity("reel_sent", her_input="#couplecomedy", bot_output="ABC99 (#couplecomedy)", local_date=today)
        db.record_sent_reel("pk99", code="ABC99", hashtag="couplecomedy")
        db.add_style_pairs([("hoodie kab?", "jald hi 😂")], source="dm_history")
        db.add_her_reel("HER1", "funny cat", source="dm_history")

        summary = db.get_daily_summary(local_date=today)
        assert summary["text_replies_count"] == 1
        assert summary["reels_sent_count"] == 1
        assert len(db.get_multi_day_stats(days=7)) == 1
        assert len(db.search_real_style_pairs(query="hoodie")) == 1

        report_text = format_daily_report(summary, daily_cap=25, target_username="bestie")
        assert "Reels sent today: 1 / 25" in report_text
        assert "bas chill 😂" in report_text

        html_page = render_dashboard_html()
        assert "InstaWingman AI" in html_page
        assert "/api/analytics" in html_page

        # Find an ephemeral free port and test live dashboard HTTP endpoints
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            free_port = s.getsockname()[1]

        server = start_dashboard_server(
            db_path=str(db_path),
            target_username="bestie",
            daily_cap=25,
            port=free_port,
        )
        assert server is not None
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{free_port}/") as resp:
                root_html = resp.read().decode("utf-8")
            assert '<div id="root"></div>' in root_html

            with urllib.request.urlopen(f"http://127.0.0.1:{free_port}/api/health") as resp:
                health = json.loads(resp.read().decode("utf-8"))
            assert health == {"status": "ok"}

            with urllib.request.urlopen(f"http://127.0.0.1:{free_port}/api/analytics?date={today}") as resp:
                analytics = json.loads(resp.read().decode("utf-8"))
            assert analytics["summary"]["reels_sent_count"] == 1
            assert analytics["stats"]["real_style_pairs"] == 1

            with urllib.request.urlopen(f"http://127.0.0.1:{free_port}/api/pairs?q=hoodie") as resp:
                pairs_res = json.loads(resp.read().decode("utf-8"))
            assert pairs_res["pairs"][0]["my_reply"] == "jald hi 😂"

            with urllib.request.urlopen(f"http://127.0.0.1:{free_port}/api/reels") as resp:
                reels_res = json.loads(resp.read().decode("utf-8"))
            assert reels_res["sent_reels"][0]["code"] == "ABC99"
            assert reels_res["her_reels"][0]["reel_code"] == "HER1"
        finally:
            server.shutdown()

        sent_payloads: list[tuple[str, dict]] = []
        notifier = DailyReportNotifier(
            bot_token="123:ABC",
            chat_id="999",
            report_hour=22,
            post_fn=lambda url, payload: sent_payloads.append((url, payload)),
        )
        # Before 22:00 -> does not send
        assert notifier.maybe_send_daily_report(db, daily_cap=25, target_username="bestie", now=datetime(2026, 12, 21, 18, 0)) is False
        # At 22:00 -> sends once
        assert notifier.maybe_send_daily_report(db, daily_cap=25, target_username="bestie", now=datetime(2026, 12, 21, 22, 5)) is True
        assert len(sent_payloads) == 1
        assert "Reels sent today: 1 / 25" in sent_payloads[0][1]["text"]
        # Calling again same day -> does not double-send
        assert notifier.maybe_send_daily_report(db, daily_cap=25, target_username="bestie", now=datetime(2026, 12, 21, 22, 30)) is False

    monkeypatch.setenv("DB_FILE", str(db_path))
    monkeypatch.setenv("TARGET_USERNAME", "bestie")
    monkeypatch.setenv("DAILY_REEL_CAP", "25")
    rc = wingman.main(["--report", "--date", today])
    assert rc == 0
    cli_out = capsys.readouterr().out
    assert "Reels sent today: 1 / 25" in cli_out
    assert "bas chill 😂" in cli_out


def test_snapshot_export_import_idempotent_and_reel_code_dedup(tmp_path: Path):
    src_path = tmp_path / "src.db"
    dst_path = tmp_path / "dst.db"

    with WingmanDB(src_path) as src:
        src.mark_msg_seen("m1")
        src.record_sent_reel("pk_100", code="REEL_XYZ", hashtag="engineeringmemes")
        src.add_memory("her", "aaj lab bore thi", msg_type="text")
        src.add_memory("me", "coffee piyo tum", msg_type="text")
        src.add_style_pairs([("aaj lab bore thi", "coffee piyo tum")], source="dm_history")
        src.add_her_reel("HER_99", "funny engineering", source="dm_history")
        src.set_meta("her_profile", '{"dominant_tone":"playful_teasing"}')
        src.set_meta("last_reel_date", "2026-12-21")
        src.set_meta("daily_reel_count", "42")
        src.log_activity("reel_sent", her_input="#engineeringmemes", bot_output="REEL_XYZ", local_date="2026-12-21")
        snap = src.export_snapshot()

    with WingmanDB(dst_path) as dst:
        # Target already sent a higher count today? Wait: higher local count should win on same date.
        dst.set_meta("last_reel_date", "2026-12-21")
        dst.set_meta("daily_reel_count", "5")
        counts1 = dst.import_snapshot(snap)
        assert counts1["style_pairs"] == 1
        assert counts1["activity_log"] == 1
        assert dst.get_meta("daily_reel_count") == "42"
        assert dst.is_reel_sent("different_pk", code="REEL_XYZ") is True
        assert dst.is_reel_sent("REEL_XYZ") is True

        # Second import must be idempotent (0 duplicate rows inserted)
        counts2 = dst.import_snapshot(snap)
        assert counts2["seen_msgs"] == 0
        assert counts2["sent_reels"] == 0
        assert counts2["chat_memory"] == 0
        assert counts2["style_pairs"] == 0
        assert counts2["her_reels"] == 0
        assert counts2["activity_log"] == 0
        assert dst.get_stats()["real_style_pairs"] == 1


def test_startup_sync_uses_configured_limit_records_me_reels_and_survives_error(tmp_path: Path):
    # Case 1: Startup sync uses startup_sync_amount and records "me" sent reels
    calls: list[int] = []

    class HistoryRecordingIG(FakeInstagramClient):
        def fetch_recent_messages(self, thread_id: str, amount: int = 10) -> list[IncomingMessage]:
            calls.append(amount)
            return list(self.messages)

    settings = Settings(
        target_username="bestie",
        dry_run=True,
        startup_sync_amount=120,
        daily_reel_start_hour=14,
        daily_reel_end_hour=20,
        daily_reel_cap=0,
    )
    ig = HistoryRecordingIG(
        messages=[
            IncomingMessage(msg_id="1", user_id="999", item_type="text", text="tum kahan ho"),
            IncomingMessage(msg_id="2", user_id="111", item_type="text", text="room pe hu"),
            IncomingMessage(msg_id="3", user_id="111", item_type="clip", reel_code="MY_OLD_REEL"),
        ]
    )
    gemini = FakeGeminiClient(['{"dominant_tone":"playful","recommended_hashtags":["engineeringmemes"]}'])
    with WingmanDB(tmp_path / "sync_limit.db") as db:
        orch = WingmanOrchestrator(
            settings=settings,
            db=db,
            ig_client=ig,
            memory_agent=MemoryAgent(db=db, style_examples_file="data/style_examples.json"),
            style_agent=StyleMimicAgent(gemini_client=gemini),
            reel_reply_agent=ReelReplyAgent(gemini_client=gemini),
            reel_finder_agent=ReelFinderAgent(gemini_client=gemini, daily_cap=0),
            analyzer_agent=HerAnalyzerAgent(gemini_client=gemini),
        )
        orch.sync_past_history(thread_id="t1", target_user_id="999")
        assert calls == [120]
        assert db.is_reel_sent("any_pk", code="MY_OLD_REEL") is True

    # Case 2: If startup sync raises an error, run_once must still process unseen messages
    class FlakySyncIG(FakeInstagramClient):
        def fetch_recent_messages(self, thread_id: str, amount: int = 10) -> list[IncomingMessage]:
            if amount == 120:
                raise RuntimeError("transient pagination error")
            return list(self.messages)

    flaky_ig = FlakySyncIG(
        messages=[
            IncomingMessage(msg_id="msg_live", user_id="999", item_type="text", text="tum free ho?"),
        ]
    )
    gemini2 = FakeGeminiClient(['["haan bolo"]'])
    with WingmanDB(tmp_path / "flaky.db") as db2:
        orch2 = WingmanOrchestrator(
            settings=settings,
            db=db2,
            ig_client=flaky_ig,
            memory_agent=MemoryAgent(db=db2, style_examples_file="data/style_examples.json"),
            style_agent=StyleMimicAgent(gemini_client=gemini2),
            reel_reply_agent=ReelReplyAgent(gemini_client=gemini2),
            reel_finder_agent=ReelFinderAgent(gemini_client=gemini2, daily_cap=0),
            analyzer_agent=HerAnalyzerAgent(gemini_client=gemini2),
        )
        report = orch2.run_once(
            thread_id="t1",
            target_user_id="999",
            now=datetime(2026, 12, 21, 15, 0),
            apply_delays=False,
        )
        assert db2.get_meta("history_synced") == "1"
        assert report.processed_messages == 1
        assert report.sent_text_bubbles == ["haan bolo"]


def test_dashboard_restore_and_cli_push_sync(tmp_path: Path, monkeypatch, capsys):
    import socket
    import urllib.error
    import urllib.request

    src_db = tmp_path / "laptop.db"
    dst_db = tmp_path / "cloud.db"

    with WingmanDB(src_db) as src:
        src.add_style_pairs([("coding kaisi chal rahi", "mast chal rahi tumhari?")], source="dm_history")
        src.log_activity("reel_sent", her_input="#engineeringmemes", bot_output="ENG_1", local_date="2026-12-21")
        src.set_meta("her_profile", '{"dominant_tone":"playful_teasing"}')

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        free_port = s.getsockname()[1]

    monkeypatch.setenv("GEMINI_API_KEY", "test-secret-key")
    monkeypatch.setenv("DB_FILE", str(src_db))
    monkeypatch.setenv("TARGET_USERNAME", "bestie")
    token = Settings.from_env().compute_sync_token()

    server = start_dashboard_server(
        db_path=str(dst_db),
        target_username="bestie",
        daily_cap=55,
        port=free_port,
        sync_token=token,
    )
    assert server is not None
    try:
        # Wrong token should return 401
        bad_req = urllib.request.Request(
            f"http://127.0.0.1:{free_port}/api/restore",
            data=b"{}",
            headers={"Content-Type": "application/json", "X-Sync-Token": "wrong"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(bad_req)
        assert err.value.code == 401

        # CLI --push-sync should upload laptop snapshot cleanly
        rc = wingman.main(["--push-sync", f"http://127.0.0.1:{free_port}"])
        assert rc == 0
        out = json.loads(capsys.readouterr().out)
        assert out["stats"]["real_style_pairs"] == 1
        assert out["restored"]["activity_log"] == 1

        with urllib.request.urlopen(f"http://127.0.0.1:{free_port}/api/analytics?date=2026-12-21") as resp:
            analytics = json.loads(resp.read().decode("utf-8"))
        assert analytics["stats"]["real_style_pairs"] == 1
        assert analytics["summary"]["reels_sent_count"] == 1
        assert analytics["profile"]["dominant_tone"] == "playful_teasing"
    finally:
        server.shutdown()
