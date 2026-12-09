"""SQLite incidents, outbox, kv."""

import json
import sqlite3
import threading
from datetime import datetime

_SCHEMA = """
CREATE TABLE IF NOT EXISTS incidents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    mode TEXT NOT NULL,
    reason TEXT NOT NULL,
    reasons TEXT NOT NULL DEFAULT '[]',
    face TEXT,
    photos TEXT NOT NULL DEFAULT '[]',
    audio TEXT,
    merged INTEGER NOT NULL DEFAULT 0,
    actions TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS incidents_started ON incidents(started_at);
CREATE TABLE IF NOT EXISTS outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    channel TEXT NOT NULL,
    kind TEXT NOT NULL,
    payload TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    next_try_at REAL NOT NULL DEFAULT 0,
    done INTEGER NOT NULL DEFAULT 0,
    error TEXT
);
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
_JSON_COLS = ("reasons", "photos", "actions")
_FIELDS = {"ended_at", "face", "audio", "merged", *_JSON_COLS}


def _incident(row: sqlite3.Row) -> dict:
    d = dict(row)
    for c in _JSON_COLS:
        d[c] = json.loads(d[c])
    return d


class Store:
    def __init__(self, db_path):
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(db_path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.executescript(_SCHEMA)
            self._db.commit()

    def _run(self, sql: str, args=()) -> sqlite3.Cursor:
        with self._lock:
            cur = self._db.execute(sql, args)
            self._db.commit()
            return cur

    def _all(self, sql: str, args=()) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # incidents
    def create_incident(self, started_at: datetime, mode: str, reason: str) -> int:
        cur = self._run(
            "INSERT INTO incidents(started_at, mode, reason, reasons) VALUES (?,?,?,?)",
            (started_at.isoformat(), mode, reason, json.dumps([reason])),
        )
        return cur.lastrowid

    def update_incident(self, id: int, **fields) -> None:
        bad = set(fields) - _FIELDS
        if bad:
            raise ValueError(f"unknown incident fields: {sorted(bad)}")
        if not fields:
            return
        vals = []
        for k, v in fields.items():
            if k == "ended_at" and isinstance(v, datetime):
                v = v.isoformat()
            elif k in _JSON_COLS:
                v = json.dumps(list(v))
            vals.append(v)
        sets = ", ".join(f"{k}=?" for k in fields)
        self._run(f"UPDATE incidents SET {sets} WHERE id=?", (*vals, id))

    def get_incident(self, id: int) -> dict | None:
        rows = self._all("SELECT * FROM incidents WHERE id=?", (id,))
        return _incident(rows[0]) if rows else None

    def recent_incidents(self, n: int) -> list[dict]:
        return [_incident(r) for r in self._all("SELECT * FROM incidents ORDER BY id DESC LIMIT ?", (n,))]

    def count_since(self, dt: datetime) -> int:
        return self._all("SELECT COUNT(*) FROM incidents WHERE started_at >= ?", (dt.isoformat(),))[0][0]

    def purge_before(self, dt: datetime) -> list[str]:
        with self._lock:
            rows = self._db.execute(
                "SELECT id, photos, audio FROM incidents WHERE started_at < ?", (dt.isoformat(),)
            ).fetchall()
            files: list[str] = []
            for r in rows:
                files += json.loads(r["photos"])
                if r["audio"]:
                    files.append(r["audio"])
            self._db.executemany("DELETE FROM incidents WHERE id=?", [(r["id"],) for r in rows])
            self._db.commit()
        return files

    # outbox
    def outbox_add(self, channel: str, kind: str, payload: dict) -> int:
        cur = self._run(
            "INSERT INTO outbox(channel, kind, payload) VALUES (?,?,?)", (channel, kind, json.dumps(payload))
        )
        return cur.lastrowid

    def outbox_due(
        self, now: float, limit: int = 10, channels: tuple[str, ...] = ("telegram", "drive")
    ) -> list[dict]:
        marks = ",".join("?" * len(channels))
        rows = self._all(
            "SELECT id, channel, kind, payload, attempts FROM outbox "
            f"WHERE done=0 AND next_try_at <= ? AND channel IN ({marks}) ORDER BY id LIMIT ?",
            (now, *channels, limit),
        )
        return [{**dict(r), "payload": json.loads(r["payload"])} for r in rows]

    def outbox_done(self, id: int) -> None:
        self._run("UPDATE outbox SET done=1 WHERE id=?", (id,))

    def outbox_retry(self, id: int, next_try_at: float, error: str) -> None:
        self._run(
            "UPDATE outbox SET attempts=attempts+1, next_try_at=?, error=? WHERE id=?",
            (next_try_at, error, id),
        )

    def outbox_pending(self) -> int:
        return self._all("SELECT COUNT(*) FROM outbox WHERE done=0")[0][0]

    # kv
    def get(self, key: str, default=None) -> str | None:
        rows = self._all("SELECT value FROM kv WHERE key=?", (key,))
        return rows[0][0] if rows else default

    def set(self, key: str, value: str) -> None:
        self._run(
            "INSERT INTO kv(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
