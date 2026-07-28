"""Хранилище. На старте — SQLite (файл на D:, ноль инфраструктуры).

Когда освободится место под Docker — переключаемся на Postgres+pgvector
сменой DATABASE_URL (схема и compose лежат в db/ и docker-compose.yml).
Векторный поиск сейчас выключен (EMBEDDINGS=none), поэтому SQLite полностью
закрывает Блок 3 (наполнение базы знаний).
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from .config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS formats (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    slug        TEXT UNIQUE NOT NULL,
    title       TEXT NOT NULL,
    description TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS reference_videos (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    format_id     INTEGER NOT NULL REFERENCES formats(id) ON DELETE CASCADE,
    source_url    TEXT,
    platform      TEXT,
    title         TEXT,
    duration_sec  REAL,
    transcript    TEXT,
    status        TEXT NOT NULL DEFAULT 'new',
    error         TEXT,
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS shot_breakdowns (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    reference_video_id  INTEGER NOT NULL REFERENCES reference_videos(id) ON DELETE CASCADE,
    format_id           INTEGER NOT NULL REFERENCES formats(id) ON DELETE CASCADE,
    shots               TEXT NOT NULL,      -- JSON
    embedding           TEXT,               -- зарезервировано под вектор
    created_at          TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS scripts (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    reference_video_id  INTEGER NOT NULL REFERENCES reference_videos(id) ON DELETE CASCADE,
    format_id           INTEGER NOT NULL REFERENCES formats(id) ON DELETE CASCADE,
    structure           TEXT NOT NULL,      -- JSON
    full_text           TEXT,
    embedding           TEXT,
    created_at          TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_refvideo_format ON reference_videos(format_id);
CREATE INDEX IF NOT EXISTS idx_shot_format    ON shot_breakdowns(format_id);
CREATE INDEX IF NOT EXISTS idx_script_format  ON scripts(format_id);
"""


def _db_path() -> Path:
    url = settings.database_url
    if url.startswith("sqlite:///"):
        return Path(url[len("sqlite:///") :])
    if url.startswith("sqlite://"):
        return Path(url[len("sqlite://") :])
    raise ValueError(
        f"Текущий db.py поддерживает только sqlite:///. Получено: {url}. "
        f"Для Postgres подключи extra [pg] и ветку psycopg."
    )


def connect() -> sqlite3.Connection:
    p = _db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_schema() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)


def _one(cur: sqlite3.Cursor) -> dict[str, Any] | None:
    r = cur.fetchone()
    return dict(r) if r else None


def _all(cur: sqlite3.Cursor) -> list[dict[str, Any]]:
    return [dict(r) for r in cur.fetchall()]


def upsert_format(slug: str, title: str, description: str | None = None) -> int:
    with connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO formats (slug, title, description)
            VALUES (?, ?, ?)
            ON CONFLICT (slug) DO UPDATE
                SET title = excluded.title,
                    description = COALESCE(excluded.description, formats.description)
            RETURNING id
            """,
            (slug, title, description),
        )
        return _one(cur)["id"]


def get_format_by_slug(slug: str) -> dict[str, Any] | None:
    with connect() as conn:
        return _one(conn.execute("SELECT * FROM formats WHERE slug = ?", (slug,)))


def list_formats() -> list[dict[str, Any]]:
    with connect() as conn:
        return _all(conn.execute("SELECT * FROM formats ORDER BY id"))


def create_reference_video(
    format_id: int,
    *,
    source_url: str | None = None,
    platform: str | None = None,
    title: str | None = None,
) -> int:
    with connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO reference_videos (format_id, source_url, platform, title)
            VALUES (?, ?, ?, ?)
            RETURNING id
            """,
            (format_id, source_url, platform, title),
        )
        return _one(cur)["id"]


def update_reference_video(video_id: int, **fields: Any) -> None:
    if not fields:
        return
    cols = ", ".join(f"{k} = ?" for k in fields)
    with connect() as conn:
        conn.execute(
            f"UPDATE reference_videos SET {cols} WHERE id = ?",
            (*fields.values(), video_id),
        )


def save_breakdown(video_id: int, format_id: int, shots: list[dict[str, Any]]) -> int:
    with connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO shot_breakdowns (reference_video_id, format_id, shots)
            VALUES (?, ?, ?)
            RETURNING id
            """,
            (video_id, format_id, json.dumps(shots, ensure_ascii=False)),
        )
        return _one(cur)["id"]


def save_script(
    video_id: int,
    format_id: int,
    structure: dict[str, Any],
    full_text: str,
) -> int:
    with connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO scripts (reference_video_id, format_id, structure, full_text)
            VALUES (?, ?, ?, ?)
            RETURNING id
            """,
            (video_id, format_id, json.dumps(structure, ensure_ascii=False), full_text),
        )
        return _one(cur)["id"]
