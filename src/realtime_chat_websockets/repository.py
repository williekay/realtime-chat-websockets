"""SQLite persistence for chat history and room metadata.

The live hub is in-memory (presence only makes sense live), but message
history should survive a restart, so the service layer writes every
accepted message through to SQLite and can page/search it later.
"""
from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

from .errors import ValidationError


class ChatRepository:
    def __init__(self, db_path: str = ":memory:") -> None:
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock, self._conn:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    room TEXT NOT NULL,
                    sender TEXT NOT NULL,
                    text TEXT NOT NULL,
                    at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_messages_room_seq
                    ON messages(room, seq);
                CREATE TABLE IF NOT EXISTS rooms (
                    name TEXT PRIMARY KEY,
                    topic TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT (datetime('now'))
                );
                """
            )

    def save_message(self, message: dict) -> int:
        """Persist and return the durable sequence. The hub in-memory seq
        resets on restart, so the database assigns the lasting one."""
        with self._lock, self._conn:
            cur = self._conn.execute(
                "INSERT INTO messages(room, sender, text, at) VALUES (?, ?, ?, ?)",
                (message["room"], message["from"], message["text"], message["at"]))
            seq = cur.lastrowid
            self._conn.execute(
                "INSERT OR IGNORE INTO rooms(name) VALUES (?)", (message["room"],))
        return seq

    def set_topic(self, room: str, topic: str) -> dict:
        if len(topic) > 200:
            raise ValidationError("topic must be at most 200 characters")
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO rooms(name, topic) VALUES (?, ?)"
                " ON CONFLICT(name) DO UPDATE SET topic = excluded.topic",
                (room, topic))
        return {"room": room, "topic": topic}

    def history(self, room: str, *, limit: int = 50, offset: int = 0,
                query: str = "") -> dict:
        if not 1 <= limit <= 200 or offset < 0:
            raise ValidationError("limit must be 1-200 and offset non-negative")
        where, params = "room = ?", [room]
        if query:
            where += " AND text LIKE ?"
            params.append(f"%{query}%")
        with self._lock:
            total = self._conn.execute(
                f"SELECT COUNT(*) FROM messages WHERE {where}", params).fetchone()[0]
            rows = self._conn.execute(
                f"SELECT seq, room, sender, text, at FROM messages WHERE {where}"
                " ORDER BY seq DESC LIMIT ? OFFSET ?",
                [*params, limit, offset]).fetchall()
        items = [{"seq": r["seq"], "room": r["room"], "from": r["sender"],
                  "text": r["text"], "at": r["at"]} for r in reversed(rows)]
        return {"items": items, "total": total, "limit": limit, "offset": offset}

    def rooms(self, *, query: str = "", limit: int = 50, offset: int = 0) -> dict:
        if limit < 1 or offset < 0:
            raise ValidationError("limit must be positive and offset non-negative")
        with self._lock:
            total = self._conn.execute(
                "SELECT COUNT(*) FROM rooms WHERE name LIKE ?",
                (f"%{query}%",)).fetchone()[0]
            rows = self._conn.execute(
                "SELECT r.name, r.topic, COUNT(m.seq) AS messages FROM rooms r"
                " LEFT JOIN messages m ON m.room = r.name"
                " WHERE r.name LIKE ? GROUP BY r.name ORDER BY r.name"
                " LIMIT ? OFFSET ?", (f"%{query}%", limit, offset)).fetchall()
        return {"items": [dict(r) for r in rows], "total": total,
                "limit": limit, "offset": offset}

    def stats(self) -> dict:
        with self._lock:
            messages = self._conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
            rooms = self._conn.execute("SELECT COUNT(*) FROM rooms").fetchone()[0]
        return {"persisted_messages": messages, "persisted_rooms": rooms}

    def close(self) -> None:
        with self._lock:
            self._conn.close()
