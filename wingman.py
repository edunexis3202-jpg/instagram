"""CLI entrypoint for InstaWingman AI."""

from __future__ import annotations

import argparse
import json
import logging
import sys
import urllib.error
import urllib.request
from pathlib import Path

from instawingman.agents import (
    HerAnalyzerAgent,
    MemoryAgent,
    ReelFinderAgent,
    ReelReplyAgent,
    StyleMimicAgent,
)
from instawingman.config import Settings
from instawingman.dashboard import start_dashboard_server
from instawingman.instagram_client import InstagrapiAdapter
from instawingman.orchestrator import WingmanOrchestrator
from instawingman.reporter import DailyReportNotifier, format_daily_report
from instawingman.storage import WingmanDB
from instawingman.style_importer import parse_instagram_chat_export_full


def build_gemini_client(api_key: str):
    """Create a google-genai Client lazily."""
    from google import genai

    return genai.Client(api_key=api_key) if api_key else genai.Client()


def build_orchestrator(settings: Settings, db: WingmanDB, ig_client) -> WingmanOrchestrator:
    """Wire all agents and the orchestrator from Settings."""
    gemini = build_gemini_client(settings.gemini_api_key)
    memory = MemoryAgent(db=db, style_examples_file=settings.style_examples_file)
    style = StyleMimicAgent(
        gemini_client=gemini,
        model=settings.gemini_model,
        persona_name=settings.persona_name,
    )
    reel_reply = ReelReplyAgent(
        gemini_client=gemini,
        model=settings.gemini_model,
        persona_name=settings.persona_name,
    )
    reel_finder = ReelFinderAgent(
        gemini_client=gemini,
        model=settings.gemini_model,
        daily_start_hour=settings.daily_reel_start_hour,
        daily_end_hour=settings.daily_reel_end_hour,
        daily_cap=settings.daily_reel_cap,
        daily_cap_min=settings.daily_cap_min,
        daily_cap_max=settings.daily_cap_max,
        min_interval_sec=settings.min_reel_interval_sec,
        peak_hours=settings.peak_reel_hours,
        peak_interval_sec=settings.peak_reel_interval_sec,
        peak_interval_min_sec=settings.peak_interval_min_sec,
        peak_interval_max_sec=settings.peak_interval_max_sec,
        peak_hourly_cap=settings.peak_hourly_cap,
        peak_hourly_min=settings.peak_hourly_min,
        peak_hourly_max=settings.peak_hourly_max,
        offpeak_daily_cap=settings.offpeak_daily_cap,
        mutual_window_sec=settings.mutual_reel_window_sec,
    )
    analyzer = HerAnalyzerAgent(
        gemini_client=gemini,
        model=settings.gemini_model,
    )
    notifier = DailyReportNotifier(
        bot_token=settings.telegram_bot_token,
        chat_id=settings.telegram_chat_id,
        report_hour=settings.daily_report_hour,
    )
    return WingmanOrchestrator(
        settings=settings,
        db=db,
        ig_client=ig_client,
        memory_agent=memory,
        style_agent=style,
        reel_reply_agent=reel_reply,
        reel_finder_agent=reel_finder,
        analyzer_agent=analyzer,
        notifier=notifier,
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="InstaWingman AI — Multi-agent Instagram DM & Reel Wingman"
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single poll + daily reel cycle and exit.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Log Instagram actions instead of sending live DMs or reactions.",
    )
    parser.add_argument(
        "--no-delay",
        action="store_true",
        help="Skip human reply wait delays (best paired with --once --dry-run).",
    )
    parser.add_argument(
        "--import-chat",
        metavar="JSON_PATH",
        help="Import Meta Instagram message_1.json export into style memory.",
    )
    parser.add_argument(
        "--my-name",
        help="Your exact sender_name in the Instagram JSON export (used with --import-chat).",
    )
    parser.add_argument(
        "--her-name",
        default=None,
        help="Her exact sender_name in the Instagram JSON export (optional filter).",
    )
    parser.add_argument(
        "--simulate",
        metavar="HER_MESSAGE",
        help="Test StyleMimic + Memory reply locally without logging into Instagram.",
    )
    parser.add_argument(
        "--analyze",
        action="store_true",
        help="Analyze stored past chats & reels to build/display her tone & interest profile.",
    )
    parser.add_argument(
        "--analyze-full",
        action="store_true",
        help="Fetch the COMPLETE Instagram DM chat & reel history, analyze it, and save her profile.",
    )
    parser.add_argument(
        "--2fa-code",
        dest="twofa_code",
        default="",
        help="Optional 2FA verification code for Instagram login.",
    )
    parser.add_argument(
        "--send-reel",
        action="store_true",
        help="Immediately find and send tone-matched reel(s) now, bypassing the daily hour window.",
    )
    parser.add_argument(
        "--count",
        type=int,
        default=1,
        help="Number of reels to send when using --send-reel (default: 1).",
    )
    parser.add_argument(
        "--report",
        action="store_true",
        help="Print today's summary of replies, reactions, and reels sent.",
    )
    parser.add_argument(
        "--date",
        default=None,
        help="Optional date (YYYY-MM-DD) for --report.",
    )
    parser.add_argument(
        "--ui",
        action="store_true",
        help="Launch the interactive frontend analytics dashboard standalone (no IG login).",
    )
    parser.add_argument(
        "--push-sync",
        metavar="BASE_URL",
        default="",
        help="Push local database snapshot to a deployed dashboard URL (e.g. https://app.onrender.com).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    args = parse_args(argv)
    settings = Settings.from_env()
    if args.dry_run:
        settings.dry_run = True

    with WingmanDB(settings.db_file) as db:
        if args.push_sync:
            token = settings.compute_sync_token()
            if not token:
                print(
                    "Error: No GEMINI_API_KEY / IG_SESSION_ID / SYNC_TOKEN configured to authenticate sync.",
                    file=sys.stderr,
                )
                return 2
            snapshot = db.export_snapshot()
            target_url = args.push_sync.strip().rstrip("/") + "/api/restore"
            body = json.dumps(snapshot, ensure_ascii=False).encode("utf-8")
            req = urllib.request.Request(
                target_url,
                data=body,
                headers={
                    "Content-Type": "application/json; charset=utf-8",
                    "X-Sync-Token": token,
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=60) as resp:
                    result = json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                err_body = exc.read().decode("utf-8", errors="replace")
                print(f"Sync failed ({exc.code}): {err_body}", file=sys.stderr)
                return 1
            except Exception as exc:
                print(f"Sync failed: {exc}", file=sys.stderr)
                return 1
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        if args.ui:
            import time

            port = settings.dashboard_port if settings.dashboard_port > 0 else 8080
            server = start_dashboard_server(
                db_path=settings.db_file,
                target_username=settings.target_username,
                daily_cap=settings.daily_reel_cap,
                port=port,
                sync_token=settings.compute_sync_token(),
            )
            if server is None:
                print(f"Error: Could not start UI server on port {port}.", file=sys.stderr)
                return 1
            print(f"Frontend analytics UI running at http://localhost:{port} (Press Ctrl+C to stop)")
            try:
                while True:
                    time.sleep(1)
            except KeyboardInterrupt:
                server.shutdown()
            return 0

        if args.report:
            summary = db.get_daily_summary(local_date=args.date)
            print(
                format_daily_report(
                    summary,
                    daily_cap=settings.daily_reel_cap,
                    target_username=settings.target_username,
                )
            )
            return 0

        if args.import_chat:
            if not args.my_name:
                print("Error: --my-name is required with --import-chat.", file=sys.stderr)
                return 2
            import_path = Path(args.import_chat)
            if not import_path.is_file():
                print(
                    f"Error: Chat export file not found: {import_path}\n"
                    "Replace 'path\\to\\message_1.json' with your actual Instagram JSON file path, "
                    "or skip --import-chat (the bot auto-syncs recent DM history on first live/dry-run).",
                    file=sys.stderr,
                )
                return 2
            parsed = parse_instagram_chat_export_full(
                json_path=import_path,
                my_name=args.my_name,
                her_name=args.her_name,
            )
            added = db.add_style_pairs(parsed.style_pairs)
            for msg_text in parsed.her_messages[-100:]:
                db.add_memory("her", msg_text, msg_type="text")
            for code, caption in parsed.her_reels:
                db.add_her_reel(code, caption, source="json_export")
            analyzer = HerAnalyzerAgent(
                gemini_client=build_gemini_client(settings.gemini_api_key)
                if settings.gemini_api_key
                else None,
                model=settings.gemini_model,
            )
            profile = analyzer.analyze(
                db,
                settings.interest_hashtags,
                use_llm=bool(settings.gemini_api_key),
            )
            print(
                f"Imported {added} new style pairs ({len(parsed.style_pairs)} turns) "
                f"and {len(parsed.her_reels)} shared reels. Tone profile: {profile.dominant_tone}"
            )
            return 0

        if args.analyze:
            analyzer = HerAnalyzerAgent(
                gemini_client=build_gemini_client(settings.gemini_api_key)
                if settings.gemini_api_key
                else None,
                model=settings.gemini_model,
            )
            profile = analyzer.analyze(
                db,
                settings.interest_hashtags,
                use_llm=bool(settings.gemini_api_key),
            )
            print(profile.to_json())
            return 0

        if args.simulate:
            gemini = build_gemini_client(settings.gemini_api_key)
            memory = MemoryAgent(db=db, style_examples_file=settings.style_examples_file)
            style = StyleMimicAgent(
                gemini_client=gemini,
                model=settings.gemini_model,
                persona_name=settings.persona_name,
            )
            ctx = memory.build_context(args.simulate)
            bubbles = style.generate_reply(args.simulate, ctx)
            memory.record_her_message(args.simulate, msg_type="text")
            memory.record_my_reply(bubbles, msg_type="text")
            print(f"Her: {args.simulate}")
            for b in bubbles:
                print(f"{settings.persona_name}: {b}")
            return 0

        if args.twofa_code:
            settings.ig_verification_code = args.twofa_code.strip()

        settings.validate_for_live_instagram()
        ig = InstagrapiAdapter(
            username=settings.ig_username,
            password=settings.ig_password,
            session_file=settings.session_file,
            dry_run=settings.dry_run,
            session_id=settings.ig_session_id,
            verification_code=settings.ig_verification_code,
        )

        # For one-shot CLI commands, log in and run directly (fail fast if auth fails).
        if args.analyze_full or args.send_reel or args.once:
            ig.login()
            target_user_id, thread_id = ig.resolve_target_thread(settings.target_username)
            orchestrator = build_orchestrator(settings=settings, db=db, ig_client=ig)

            if args.analyze_full:
                imported = orchestrator.sync_past_history(
                    thread_id=thread_id,
                    target_user_id=target_user_id,
                    amount=0,
                    force=True,
                )
                profile = HerAnalyzerAgent.load_profile(db)
                stats = db.get_stats()
                print("=== Complete Chat & Reel Analysis ===")
                print(f"Synced items: {imported} | DB Stats: {stats}")
                if profile is not None:
                    print(profile.to_json())
                return 0

            if args.send_reel:
                orchestrator.sync_past_history(thread_id=thread_id, target_user_id=target_user_id)
                her_profile = HerAnalyzerAgent.load_profile(db)
                recent_her = db.get_her_messages(limit=3)
                from instawingman.agents.analyzer_agent import detect_live_tone

                live_tone = detect_live_tone(" ".join(recent_her)) if recent_her else "casual"
                sent_codes: list[str] = []
                for _ in range(max(1, args.count)):
                    sent = orchestrator.reel_finder.pick_and_send(
                        ig_client=ig,
                        db=db,
                        target_user_id=target_user_id,
                        hashtags=settings.interest_hashtags,
                        her_profile=her_profile,
                        live_tone=live_tone,
                        thread_id=thread_id,
                        force=True,
                    )
                    if sent is None:
                        break
                    sent_codes.append(f"{sent.code} (#{sent.hashtag})")
                if sent_codes:
                    print(f"Sent {len(sent_codes)} reel(s): {', '.join(sent_codes)}")
                else:
                    print("No unseen reels found across the configured hashtags.")
                return 0

            report = orchestrator.run_once(
                thread_id=thread_id,
                target_user_id=target_user_id,
                apply_delays=not args.no_delay,
            )
            print(f"Cycle complete: {report}")
            return 0

        # For 24/7 daemon mode, bind HTTP dashboard FIRST so cloud health checks never hang.
        import time

        db.set_meta("bot_status", "connecting")
        dashboard = start_dashboard_server(
            db_path=settings.db_file,
            target_username=settings.target_username,
            daily_cap=settings.daily_reel_cap,
            port=settings.dashboard_port,
            sync_token=settings.compute_sync_token(),
        )
        try:
            while True:
                try:
                    ig.login()
                    target_user_id, thread_id = ig.resolve_target_thread(
                        settings.target_username
                    )
                    break
                except KeyboardInterrupt:
                    return 0
                except Exception as exc:
                    db.set_meta("bot_status", f"auth_error: {type(exc).__name__}: {exc}")
                    logging.getLogger(__name__).error(
                        "Instagram login failed (%s). Update IG_SESSION_ID in env vars. Retrying in 300s...",
                        exc,
                    )
                    time.sleep(300)

            db.set_meta("bot_status", "running")
            orchestrator = build_orchestrator(settings=settings, db=db, ig_client=ig)
            orchestrator.run_forever(
                thread_id=thread_id,
                target_user_id=target_user_id,
                apply_delays=not args.no_delay,
            )
        finally:
            if dashboard is not None:
                dashboard.shutdown()
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
