"""SQLite persistence layer for InstaWingman AI."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class WingmanDB:
    """Manages seen messages, sent reels, rolling chat memory, and style pairs."""

    def __init__(self, db_path: str | Path = "wingman.db") -> None:
        self.db_path = str(db_path)
        self.conn = sqlite3.connect(self.db_path, timeout=15.0)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        cur = self.conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS seen_msgs (
                msg_id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS sent_reels (
                media_id TEXT PRIMARY KEY,
                code TEXT,
                hashtag TEXT,
                sent_at TEXT NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS chat_memory (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                msg_type TEXT NOT NULL DEFAULT 'text',
                created_at TEXT NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS style_pairs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                her_text TEXT NOT NULL,
                my_reply TEXT NOT NULL,
                source TEXT NOT NULL DEFAULT 'seed',
                UNIQUE(her_text, my_reply)
            )
            """
        )
        cols = {
            row["name"]
            for row in cur.execute("PRAGMA table_info(style_pairs)").fetchall()
        }
        if "source" not in cols:
            cur.execute(
                "ALTER TABLE style_pairs ADD COLUMN source TEXT NOT NULL DEFAULT 'seed'"
            )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS her_reels (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                reel_code TEXT,
                caption TEXT NOT NULL,
                source TEXT NOT NULL DEFAULT 'dm',
                created_at TEXT NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                val TEXT NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS activity_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                local_date TEXT NOT NULL,
                event_type TEXT NOT NULL,
                her_input TEXT NOT NULL DEFAULT '',
                bot_output TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """
        )
        self.conn.commit()

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        self.conn.close()

    def __enter__(self) -> "WingmanDB":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    # --- Seen messages ---
    def is_msg_seen(self, msg_id: str) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM seen_msgs WHERE msg_id = ?", (str(msg_id),)
        ).fetchone()
        return row is not None

    def mark_msg_seen(self, msg_id: str) -> None:
        self.conn.execute(
            "INSERT OR IGNORE INTO seen_msgs (msg_id, created_at) VALUES (?, ?)",
            (str(msg_id), _utc_now_iso()),
        )
        self.conn.commit()

    # --- Sent reels ---
    def is_reel_sent(self, media_id: str, code: str = "") -> bool:
        clean_id = str(media_id).strip()
        clean_code = str(code).strip()
        if clean_code:
            row = self.conn.execute(
                """
                SELECT 1 FROM sent_reels
                WHERE media_id = ? OR code = ? OR media_id = ?
                """,
                (clean_id, clean_code, clean_code),
            ).fetchone()
        else:
            row = self.conn.execute(
                "SELECT 1 FROM sent_reels WHERE media_id = ? OR code = ?",
                (clean_id, clean_id),
            ).fetchone()
        return row is not None

    def record_sent_reel(
        self, media_id: str, code: str = "", hashtag: str = ""
    ) -> None:
        self.conn.execute(
            """
            INSERT OR IGNORE INTO sent_reels (media_id, code, hashtag, sent_at)
            VALUES (?, ?, ?, ?)
            """,
            (str(media_id), code, hashtag, _utc_now_iso()),
        )
        self.conn.commit()

    # --- Metadata ---
    def get_meta(self, key: str, default: str | None = None) -> str | None:
        row = self.conn.execute(
            "SELECT val FROM meta WHERE key = ?", (key,)
        ).fetchone()
        return str(row["val"]) if row else default

    def set_meta(self, key: str, val: str) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO meta (key, val) VALUES (?, ?)", (key, str(val))
        )
        self.conn.commit()

    def get_daily_reels_sent_count(self, today_str: str) -> int:
        last_date = self.get_meta("last_reel_date")
        if last_date != today_str:
            return 0
        raw_count = self.get_meta("daily_reel_count", "0") or "0"
        return int(raw_count)

    def increment_daily_reels_sent(self, today_str: str) -> int:
        new_count = self.get_daily_reels_sent_count(today_str) + 1
        self.set_meta("last_reel_date", today_str)
        self.set_meta("daily_reel_count", str(new_count))
        return new_count

    # --- Rolling memory ---
    def add_memory(self, role: str, content: str, msg_type: str = "text") -> None:
        cleaned = content.strip()
        if not cleaned:
            return
        self.conn.execute(
            """
            INSERT INTO chat_memory (role, content, msg_type, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (role, cleaned, msg_type, _utc_now_iso()),
        )
        self.conn.commit()

    def get_recent_memory(self, limit: int = 12) -> list[dict[str, str]]:
        rows = self.conn.execute(
            """
            SELECT role, content, msg_type, created_at
            FROM chat_memory
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(row) for row in reversed(rows)]

    # --- Style examples ---
    def add_style_pairs(
        self, pairs: list[tuple[str, str]], source: str = "json_export"
    ) -> int:
        inserted = 0
        for her_text, my_reply in pairs:
            her_clean = her_text.strip()
            me_clean = my_reply.strip()
            if not her_clean or not me_clean:
                continue
            cur = self.conn.execute(
                """
                INSERT OR IGNORE INTO style_pairs (her_text, my_reply, source)
                VALUES (?, ?, ?)
                """,
                (her_clean, me_clean, source),
            )
            if cur.rowcount == 0 and source != "seed":
                self.conn.execute(
                    """
                    UPDATE style_pairs SET source = ?
                    WHERE her_text = ? AND my_reply = ? AND source = 'seed'
                    """,
                    (source, her_clean, me_clean),
                )
            inserted += cur.rowcount
        self.conn.commit()
        return inserted

    def get_all_style_pairs(self, prefer_real: bool = False) -> list[tuple[str, str]]:
        if prefer_real:
            real_rows = self.conn.execute(
                """
                SELECT her_text, my_reply FROM style_pairs
                WHERE source != 'seed'
                ORDER BY id ASC
                """
            ).fetchall()
            if real_rows:
                return [(str(r["her_text"]), str(r["my_reply"])) for r in real_rows]
        rows = self.conn.execute(
            "SELECT her_text, my_reply FROM style_pairs ORDER BY id ASC"
        ).fetchall()
        return [(str(r["her_text"]), str(r["my_reply"])) for r in rows]

    def get_real_style_pairs(self) -> list[tuple[str, str]]:
        rows = self.conn.execute(
            """
            SELECT her_text, my_reply FROM style_pairs
            WHERE source != 'seed'
            ORDER BY id ASC
            """
        ).fetchall()
        return [(str(r["her_text"]), str(r["my_reply"])) for r in rows]

    def get_stats(self) -> dict[str, int]:
        return {
            "real_style_pairs": int(
                self.conn.execute(
                    "SELECT COUNT(*) FROM style_pairs WHERE source != 'seed'"
                ).fetchone()[0]
            ),
            "her_messages": int(
                self.conn.execute(
                    "SELECT COUNT(*) FROM chat_memory WHERE role = 'her' AND msg_type = 'text'"
                ).fetchone()[0]
            ),
            "my_messages": int(
                self.conn.execute(
                    "SELECT COUNT(*) FROM chat_memory WHERE role = 'me' AND msg_type = 'text'"
                ).fetchone()[0]
            ),
            "her_reels": int(
                self.conn.execute("SELECT COUNT(*) FROM her_reels").fetchone()[0]
            ),
        }

    # --- Daily activity log & reporting ---
    def log_activity(
        self,
        event_type: str,
        her_input: str = "",
        bot_output: str = "",
        local_date: str | None = None,
    ) -> None:
        date_str = local_date or datetime.now().strftime("%Y-%m-%d")
        self.conn.execute(
            """
            INSERT INTO activity_log (local_date, event_type, her_input, bot_output, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (date_str, event_type, her_input.strip(), bot_output.strip(), _utc_now_iso()),
        )
        self.conn.commit()

    def get_daily_summary(
        self, local_date: str | None = None, limit: int = 200
    ) -> dict[str, object]:
        date_str = local_date or datetime.now().strftime("%Y-%m-%d")
        rows = self.conn.execute(
            """
            SELECT event_type, her_input, bot_output, created_at
            FROM activity_log
            WHERE local_date = ?
            ORDER BY id ASC
            """,
            (date_str,),
        ).fetchall()
        entries = [dict(r) for r in rows]
        reels_sent = [e for e in entries if e["event_type"] == "reel_sent"]
        text_replies = [e for e in entries if e["event_type"] == "text_reply"]
        reel_replies = [e for e in entries if e["event_type"] == "reel_reply"]
        reactions = [
            e for e in entries if e["event_type"] in ("reel_react", "fallback_react")
        ]
        # Fall back to sent_reels count if reels were sent before activity_log existed
        meta_reel_count = self.get_daily_reels_sent_count(date_str)
        return {
            "date": date_str,
            "reels_sent_count": max(len(reels_sent), meta_reel_count),
            "text_replies_count": len(text_replies),
            "reel_replies_count": len(reel_replies),
            "reactions_count": len(reactions),
            "reels_sent": reels_sent[-limit:],
            "entries": entries[-limit:],
        }

    def get_multi_day_stats(self, days: int = 7) -> list[dict[str, object]]:
        """Aggregate daily activity counts across recent dates for charts."""
        rows = self.conn.execute(
            """
            SELECT local_date,
                   SUM(CASE WHEN event_type = 'reel_sent' THEN 1 ELSE 0 END) AS reels_sent,
                   SUM(CASE WHEN event_type = 'text_reply' THEN 1 ELSE 0 END) AS text_replies,
                   SUM(CASE WHEN event_type = 'reel_reply' THEN 1 ELSE 0 END) AS reel_replies,
                   SUM(CASE WHEN event_type IN ('reel_react', 'fallback_react') THEN 1 ELSE 0 END) AS reactions
            FROM activity_log
            GROUP BY local_date
            ORDER BY local_date DESC
            LIMIT ?
            """,
            (days,),
        ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def get_sent_reels_history(self, limit: int = 100) -> list[dict[str, str]]:
        rows = self.conn.execute(
            """
            SELECT media_id, code, hashtag, sent_at
            FROM sent_reels
            ORDER BY sent_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    def search_real_style_pairs(
        self, query: str = "", limit: int = 100
    ) -> list[dict[str, str]]:
        q = query.strip()
        if q:
            like_q = f"%{q}%"
            rows = self.conn.execute(
                """
                SELECT her_text, my_reply, source
                FROM style_pairs
                WHERE source != 'seed' AND (her_text LIKE ? OR my_reply LIKE ?)
                ORDER BY id DESC
                LIMIT ?
                """,
                (like_q, like_q, limit),
            ).fetchall()
        else:
            rows = self.conn.execute(
                """
                SELECT her_text, my_reply, source
                FROM style_pairs
                WHERE source != 'seed'
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    # --- Her sent/shared reels history ---
    def add_her_reel(
        self, reel_code: str = "", caption: str = "", source: str = "dm"
    ) -> None:
        clean_caption = caption.strip()
        clean_code = reel_code.strip()
        if not clean_caption and not clean_code:
            return
        if clean_code:
            existing = self.conn.execute(
                "SELECT 1 FROM her_reels WHERE reel_code = ?", (clean_code,)
            ).fetchone()
            if existing:
                return
        self.conn.execute(
            """
            INSERT INTO her_reels (reel_code, caption, source, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (clean_code, clean_caption or f"reel:{clean_code}", source, _utc_now_iso()),
        )
        self.conn.commit()

    def get_her_reels(self, limit: int = 30) -> list[dict[str, str]]:
        rows = self.conn.execute(
            """
            SELECT reel_code, caption, source, created_at
            FROM her_reels
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def get_her_messages(self, limit: int = 60) -> list[str]:
        rows = self.conn.execute(
            """
            SELECT content FROM chat_memory
            WHERE role = 'her' AND msg_type = 'text'
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [str(r["content"]) for r in reversed(rows)]

    # --- Snapshot Export / Restore (cloud persistence sync) ---
    def export_snapshot(self, memory_limit: int = 2000) -> dict[str, object]:
        """Export database state as a JSON-serializable snapshot for cloud restore."""
        seen_msgs = [
            {"msg_id": str(r["msg_id"]), "created_at": str(r["created_at"])}
            for r in self.conn.execute("SELECT msg_id, created_at FROM seen_msgs").fetchall()
        ]
        sent_reels = [
            dict(r)
            for r in self.conn.execute(
                "SELECT media_id, code, hashtag, sent_at FROM sent_reels"
            ).fetchall()
        ]
        chat_memory = [
            dict(r)
            for r in reversed(
                self.conn.execute(
                    """
                    SELECT role, content, msg_type, created_at
                    FROM chat_memory
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (memory_limit,),
                ).fetchall()
            )
        ]
        style_pairs = [
            dict(r)
            for r in self.conn.execute(
                "SELECT her_text, my_reply, source FROM style_pairs ORDER BY id ASC"
            ).fetchall()
        ]
        her_reels = [
            dict(r)
            for r in self.conn.execute(
                "SELECT reel_code, caption, source, created_at FROM her_reels ORDER BY id ASC"
            ).fetchall()
        ]
        meta = {
            str(r["key"]): str(r["val"])
            for r in self.conn.execute("SELECT key, val FROM meta").fetchall()
        }
        activity_log = [
            dict(r)
            for r in self.conn.execute(
                """
                SELECT local_date, event_type, her_input, bot_output, created_at
                FROM activity_log
                ORDER BY id ASC
                """
            ).fetchall()
        ]
        return {
            "seen_msgs": seen_msgs,
            "sent_reels": sent_reels,
            "chat_memory": chat_memory,
            "style_pairs": style_pairs,
            "her_reels": her_reels,
            "meta": meta,
            "activity_log": activity_log,
        }

    def import_snapshot(self, snapshot: dict[str, object]) -> dict[str, int]:
        """Merge a snapshot idempotently into this database and return inserted counts."""
        counts = {
            "seen_msgs": 0,
            "sent_reels": 0,
            "chat_memory": 0,
            "style_pairs": 0,
            "her_reels": 0,
            "meta": 0,
            "activity_log": 0,
        }
        cur = self.conn.cursor()

        for row in snapshot.get("seen_msgs") or []:
            if not isinstance(row, dict) or not row.get("msg_id"):
                continue
            res = cur.execute(
                "INSERT OR IGNORE INTO seen_msgs (msg_id, created_at) VALUES (?, ?)",
                (str(row["msg_id"]), str(row.get("created_at") or _utc_now_iso())),
            )
            counts["seen_msgs"] += res.rowcount

        for row in snapshot.get("sent_reels") or []:
            if not isinstance(row, dict) or not row.get("media_id"):
                continue
            res = cur.execute(
                """
                INSERT OR IGNORE INTO sent_reels (media_id, code, hashtag, sent_at)
                VALUES (?, ?, ?, ?)
                """,
                (
                    str(row["media_id"]),
                    str(row.get("code") or ""),
                    str(row.get("hashtag") or ""),
                    str(row.get("sent_at") or _utc_now_iso()),
                ),
            )
            counts["sent_reels"] += res.rowcount

        existing_mem = {
            (str(r["role"]), str(r["content"]), str(r["msg_type"]), str(r["created_at"]))
            for r in cur.execute(
                "SELECT role, content, msg_type, created_at FROM chat_memory"
            ).fetchall()
        }
        for row in snapshot.get("chat_memory") or []:
            if not isinstance(row, dict) or not row.get("content"):
                continue
            key = (
                str(row.get("role") or "her"),
                str(row["content"]),
                str(row.get("msg_type") or "text"),
                str(row.get("created_at") or _utc_now_iso()),
            )
            if key in existing_mem:
                continue
            cur.execute(
                """
                INSERT INTO chat_memory (role, content, msg_type, created_at)
                VALUES (?, ?, ?, ?)
                """,
                key,
            )
            existing_mem.add(key)
            counts["chat_memory"] += 1

        pairs_tuples = [
            (str(row["her_text"]), str(row["my_reply"]), str(row.get("source") or "snapshot"))
            for row in (snapshot.get("style_pairs") or [])
            if isinstance(row, dict) and row.get("her_text") and row.get("my_reply")
        ]
        for her_text, my_reply, source in pairs_tuples:
            res = cur.execute(
                """
                INSERT OR IGNORE INTO style_pairs (her_text, my_reply, source)
                VALUES (?, ?, ?)
                """,
                (her_text.strip(), my_reply.strip(), source),
            )
            if res.rowcount == 0 and source != "seed":
                cur.execute(
                    """
                    UPDATE style_pairs SET source = ?
                    WHERE her_text = ? AND my_reply = ? AND source = 'seed'
                    """,
                    (source, her_text.strip(), my_reply.strip()),
                )
            counts["style_pairs"] += res.rowcount

        existing_reel_codes = {
            str(r["reel_code"])
            for r in cur.execute(
                "SELECT reel_code FROM her_reels WHERE reel_code IS NOT NULL AND reel_code != ''"
            ).fetchall()
        }
        for row in snapshot.get("her_reels") or []:
            if not isinstance(row, dict):
                continue
            code = str(row.get("reel_code") or "").strip()
            caption = str(row.get("caption") or "").strip()
            if not code and not caption:
                continue
            if code and code in existing_reel_codes:
                continue
            cur.execute(
                """
                INSERT INTO her_reels (reel_code, caption, source, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (
                    code,
                    caption or f"reel:{code}",
                    str(row.get("source") or "dm_history"),
                    str(row.get("created_at") or _utc_now_iso()),
                ),
            )
            if code:
                existing_reel_codes.add(code)
            counts["her_reels"] += 1

        meta_in = snapshot.get("meta")
        if isinstance(meta_in, dict):
            incoming_date = str(meta_in.get("last_reel_date") or "")
            existing_date = self.get_meta("last_reel_date") or ""
            for k, v in meta_in.items():
                key = str(k)
                val = str(v)
                if key == "daily_reel_count" and incoming_date and existing_date == incoming_date:
                    existing_count = int(self.get_meta("daily_reel_count", "0") or "0")
                    val = str(max(existing_count, int(val or "0")))
                cur.execute(
                    "INSERT OR REPLACE INTO meta (key, val) VALUES (?, ?)",
                    (key, val),
                )
                counts["meta"] += 1

        existing_logs = {
            (str(r["local_date"]), str(r["event_type"]), str(r["bot_output"]), str(r["created_at"]))
            for r in cur.execute(
                "SELECT local_date, event_type, bot_output, created_at FROM activity_log"
            ).fetchall()
        }
        for row in snapshot.get("activity_log") or []:
            if not isinstance(row, dict) or not row.get("event_type"):
                continue
            local_date = str(row.get("local_date") or datetime.now().strftime("%Y-%m-%d"))
            event_type = str(row["event_type"])
            her_input = str(row.get("her_input") or "")
            bot_output = str(row.get("bot_output") or "")
            created_at = str(row.get("created_at") or _utc_now_iso())
            dedup_key = (local_date, event_type, bot_output, created_at)
            if dedup_key in existing_logs:
                continue
            cur.execute(
                """
                INSERT INTO activity_log (local_date, event_type, her_input, bot_output, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (local_date, event_type, her_input, bot_output, created_at),
            )
            existing_logs.add(dedup_key)
            counts["activity_log"] += 1

        self.conn.commit()
        return counts
