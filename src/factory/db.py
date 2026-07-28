"""Хранилище фабрики. SQLite — источник истины, xlsx — экспорт-вид для людей.

Агенты не «пишут тексты в чат»: каждый агент читает и заполняет конкретные
строки этих таблиц. Провенанс фактов (used_in) не хранится отдельной
колонкой — выводится запросом по artifact.cited_fact_ids и unit.fact_ids,
чтобы не рассинхронизировался.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from reels.config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS expert (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    brief      TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS interview (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    expert_id  INTEGER NOT NULL REFERENCES expert(id) ON DELETE CASCADE,
    title      TEXT,
    transcript TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Банк фактуры: ядро анти-галлюцинаций. «Нет карточки — нет факта».
CREATE TABLE IF NOT EXISTS fact_card (
    id             TEXT PRIMARY KEY,           -- F-001
    interview_id   INTEGER REFERENCES interview(id) ON DELETE SET NULL,
    category       TEXT NOT NULL,              -- одна из 37
    claim          TEXT NOT NULL,              -- атомарный тезис
    verbatim_quote TEXT NOT NULL,              -- дословная цитата
    timecode       TEXT,
    status         TEXT NOT NULL DEFAULT 'unverified',
    version        INTEGER NOT NULL DEFAULT 1,
    embedding      TEXT,                       -- JSON list[float]
    created_at     TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS segment (
    id           TEXT PRIMARY KEY,             -- C1..C5
    name         TEXT NOT NULL,
    description  TEXT,
    ltv_rank     INTEGER,                      -- 1 = самый дорогой
    priority     INTEGER,                      -- 1 = первым в работу
    profile_json TEXT,                         -- карта сегмента от аналитика (2.2)
    created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Строка редматрицы. Единственный вход генераторов — утверждённый бриф.
CREATE TABLE IF NOT EXISTS unit (
    id           TEXT PRIMARY KEY,             -- C1-03-01
    segment_id   TEXT NOT NULL REFERENCES segment(id),
    step         INTEGER NOT NULL,             -- 1..10
    goal         TEXT,
    key_meaning  TEXT,
    barrier      TEXT,
    angle        TEXT,
    hook         TEXT,
    format       TEXT,
    rubric       TEXT,
    fact_ids     TEXT NOT NULL DEFAULT '[]',   -- JSON list[str]
    facts_status TEXT NOT NULL DEFAULT 'ok',   -- ok | needs_dobor
    status       TEXT NOT NULL DEFAULT 'draft',
    brief_json   TEXT,
    fix_cycles   INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS artifact (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    unit_id        TEXT NOT NULL REFERENCES unit(id) ON DELETE CASCADE,
    branch         TEXT NOT NULL,              -- A | B
    kind           TEXT NOT NULL,              -- script | post | carousel | announce
    channel        TEXT,                       -- tg | vk | max | shorts
    body           TEXT NOT NULL,
    cited_fact_ids TEXT NOT NULL DEFAULT '[]', -- JSON list[str]
    version        INTEGER NOT NULL DEFAULT 1,
    qa_status      TEXT NOT NULL DEFAULT 'pending', -- pending|green|yellow|red|approved
    created_at     TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS qa_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    artifact_id INTEGER NOT NULL REFERENCES artifact(id) ON DELETE CASCADE,
    checker     TEXT NOT NULL,                 -- Q1 | Q2 | Q3 | gate
    verdict     TEXT NOT NULL,
    score       REAL,
    details     TEXT,                          -- JSON протокол
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Пробелы фактуры: система просит факты у человека, а не выдумывает.
CREATE TABLE IF NOT EXISTS gap (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    unit_id    TEXT REFERENCES unit(id) ON DELETE CASCADE,
    category   TEXT,
    missing    TEXT NOT NULL,
    questions  TEXT,                           -- JSON list[str] для доинтервью
    status     TEXT NOT NULL DEFAULT 'open',   -- open | closed
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS style_guide (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    expert_id  INTEGER NOT NULL REFERENCES expert(id) ON DELETE CASCADE,
    guide      TEXT NOT NULL,                  -- речевой портрет
    blacklist  TEXT NOT NULL,                  -- JSON list[str] ИИ-клише
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Лог решений Маркетолог↔Продюсер: агенты ниже получают один бриф.
CREATE TABLE IF NOT EXISTS decision_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    who        TEXT NOT NULL,                  -- marketer | producer | human
    unit_id    TEXT,
    decision   TEXT NOT NULL,
    context    TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS metric (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    unit_id   TEXT NOT NULL REFERENCES unit(id) ON DELETE CASCADE,
    channel   TEXT,
    reach     INTEGER,
    growth    INTEGER,
    leads     INTEGER,
    er        REAL,
    retention REAL,
    noted_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_fact_category ON fact_card(category);
CREATE INDEX IF NOT EXISTS idx_unit_segment  ON unit(segment_id, step);
CREATE INDEX IF NOT EXISTS idx_artifact_unit ON artifact(unit_id);
CREATE INDEX IF NOT EXISTS idx_qa_artifact   ON qa_log(artifact_id);
"""


# --------------------------------------------------------------------------- #
#  Подключение                                                                 #
# --------------------------------------------------------------------------- #
def _db_path() -> Path:
    url = getattr(settings, "factory_database_url",
                  "sqlite:///D:/reels-constructor/data/factory.db")
    if url.startswith("sqlite:///"):
        return Path(url[len("sqlite:///"):])
    raise ValueError(f"factory/db.py поддерживает только sqlite:///, получено: {url}")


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


# --------------------------------------------------------------------------- #
#  Эксперт / интервью / стайл-гайд                                             #
# --------------------------------------------------------------------------- #
def add_expert(name: str, brief: str = "") -> int:
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO expert (name, brief) VALUES (?, ?) RETURNING id",
            (name, brief),
        )
        return _one(cur)["id"]


def get_expert(expert_id: int | None = None) -> dict[str, Any] | None:
    with connect() as conn:
        if expert_id is None:
            return _one(conn.execute("SELECT * FROM expert ORDER BY id DESC LIMIT 1"))
        return _one(conn.execute("SELECT * FROM expert WHERE id = ?", (expert_id,)))


def add_interview(expert_id: int, transcript: str, title: str = "") -> int:
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO interview (expert_id, title, transcript) "
            "VALUES (?, ?, ?) RETURNING id",
            (expert_id, title, transcript),
        )
        return _one(cur)["id"]


def get_interview(interview_id: int | None = None) -> dict[str, Any] | None:
    with connect() as conn:
        if interview_id is None:
            return _one(conn.execute("SELECT * FROM interview ORDER BY id DESC LIMIT 1"))
        return _one(conn.execute("SELECT * FROM interview WHERE id = ?", (interview_id,)))


def save_style_guide(expert_id: int, guide: str, blacklist: list[str]) -> int:
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO style_guide (expert_id, guide, blacklist) "
            "VALUES (?, ?, ?) RETURNING id",
            (expert_id, guide, json.dumps(blacklist, ensure_ascii=False)),
        )
        return _one(cur)["id"]


def get_style_guide(expert_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        row = _one(conn.execute(
            "SELECT * FROM style_guide WHERE expert_id = ? ORDER BY id DESC LIMIT 1",
            (expert_id,),
        ))
    if row:
        row["blacklist"] = json.loads(row["blacklist"])
    return row


# --------------------------------------------------------------------------- #
#  Карточки фактов                                                             #
# --------------------------------------------------------------------------- #
def next_fact_id() -> str:
    with connect() as conn:
        row = _one(conn.execute(
            "SELECT id FROM fact_card ORDER BY CAST(substr(id, 3) AS INTEGER) DESC LIMIT 1"
        ))
    n = int(row["id"][2:]) + 1 if row else 1
    return f"F-{n:03d}"


def add_fact(
    category: str, claim: str, verbatim_quote: str,
    timecode: str = "", interview_id: int | None = None,
    embedding: list[float] | None = None,
) -> str:
    # id считается ВНУТРИ INSERT — одна атомарная запись под write-lock,
    # никакой TOCTOU-гонки между чтением максимума и вставкой.
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO fact_card "
            "(id, interview_id, category, claim, verbatim_quote, timecode, embedding) "
            "VALUES ("
            "  'F-' || printf('%03d', "
            "     COALESCE((SELECT MAX(CAST(substr(id, 3) AS INTEGER)) FROM fact_card), 0) + 1), "
            "  ?, ?, ?, ?, ?, ?) "
            "RETURNING id",
            (interview_id, category, claim, verbatim_quote, timecode,
             json.dumps(embedding) if embedding else None),
        )
        return _one(cur)["id"]


def get_fact(fact_id: str) -> dict[str, Any] | None:
    with connect() as conn:
        return _one(conn.execute("SELECT * FROM fact_card WHERE id = ?", (fact_id,)))


def list_facts(category: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
    q, args = "SELECT * FROM fact_card", []
    conds = []
    if category:
        conds.append("category = ?"); args.append(category)
    if status:
        conds.append("status = ?"); args.append(status)
    if conds:
        q += " WHERE " + " AND ".join(conds)
    q += " ORDER BY CAST(substr(id, 3) AS INTEGER)"
    with connect() as conn:
        return _all(conn.execute(q, args))


def set_fact_status(fact_id: str, status: str) -> None:
    with connect() as conn:
        conn.execute("UPDATE fact_card SET status = ? WHERE id = ?", (status, fact_id))


def set_fact_embedding(fact_id: str, embedding: list[float]) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE fact_card SET embedding = ? WHERE id = ?",
            (json.dumps(embedding), fact_id),
        )


def fact_usage(fact_id: str) -> dict[str, list[str]]:
    """Провенанс: где карточка использована. Правка факта -> видно, что протухло."""
    like = f'%"{fact_id}"%'
    with connect() as conn:
        units = _all(conn.execute("SELECT id FROM unit WHERE fact_ids LIKE ?", (like,)))
        arts = _all(conn.execute(
            "SELECT id, unit_id FROM artifact WHERE cited_fact_ids LIKE ?", (like,)
        ))
    return {
        "units": [u["id"] for u in units],
        "artifacts": [f'{a["unit_id"]}#{a["id"]}' for a in arts],
    }


# --------------------------------------------------------------------------- #
#  Сегменты                                                                    #
# --------------------------------------------------------------------------- #
def upsert_segment(
    seg_id: str, name: str, description: str = "",
    ltv_rank: int | None = None, priority: int | None = None,
) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO segment (id, name, description, ltv_rank, priority) "
            "VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT (id) DO UPDATE SET name = excluded.name, "
            "description = excluded.description, "
            "ltv_rank = COALESCE(excluded.ltv_rank, segment.ltv_rank), "
            "priority = COALESCE(excluded.priority, segment.priority)",
            (seg_id, name, description, ltv_rank, priority),
        )


def set_segment_profile(seg_id: str, profile: dict[str, Any]) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE segment SET profile_json = ? WHERE id = ?",
            (json.dumps(profile, ensure_ascii=False), seg_id),
        )


def get_segment(seg_id: str) -> dict[str, Any] | None:
    with connect() as conn:
        row = _one(conn.execute("SELECT * FROM segment WHERE id = ?", (seg_id,)))
    if row and row.get("profile_json"):
        row["profile"] = json.loads(row["profile_json"])
    return row


def list_segments() -> list[dict[str, Any]]:
    with connect() as conn:
        return _all(conn.execute("SELECT * FROM segment ORDER BY priority, id"))


# --------------------------------------------------------------------------- #
#  Единицы редматрицы                                                          #
# --------------------------------------------------------------------------- #
def create_unit(
    uid: str, segment_id: str, step: int, *,
    goal: str = "", key_meaning: str = "", barrier: str = "",
    fact_ids: list[str] | None = None, facts_status: str = "ok",
) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO unit (id, segment_id, step, goal, key_meaning, barrier, "
            "fact_ids, facts_status) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (id) DO NOTHING",
            (uid, segment_id, step, goal, key_meaning, barrier,
             json.dumps(fact_ids or [], ensure_ascii=False), facts_status),
        )


def get_unit(uid: str) -> dict[str, Any] | None:
    with connect() as conn:
        row = _one(conn.execute("SELECT * FROM unit WHERE id = ?", (uid,)))
    if row:
        row["fact_ids"] = json.loads(row["fact_ids"])
        if row.get("brief_json"):
            row["brief"] = json.loads(row["brief_json"])
    return row


def list_units(segment_id: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
    q, args, conds = "SELECT * FROM unit", [], []
    if segment_id:
        conds.append("segment_id = ?"); args.append(segment_id)
    if status:
        conds.append("status = ?"); args.append(status)
    if conds:
        q += " WHERE " + " AND ".join(conds)
    q += " ORDER BY segment_id, step, id"
    with connect() as conn:
        rows = _all(conn.execute(q, args))
    for r in rows:
        r["fact_ids"] = json.loads(r["fact_ids"])
    return rows


# Белые списки колонок: имена колонок интерполируются в SQL (значения — нет),
# поэтому ключи **kwargs обязаны быть известными колонками. Без этого проброс
# распарсенного из LLM/пользователя словаря как **fields = произвольный SQL.
_UNIT_COLS = frozenset({
    "segment_id", "step", "goal", "key_meaning", "barrier", "angle", "hook",
    "format", "rubric", "fact_ids", "facts_status", "status", "brief_json",
    "fix_cycles",
})
_ARTIFACT_COLS = frozenset({
    "branch", "kind", "channel", "body", "cited_fact_ids", "version", "qa_status",
})
_METRIC_COLS = frozenset({"reach", "growth", "leads", "er", "retention"})


def _check_cols(fields: Any, allowed: frozenset[str], table: str) -> None:
    bad = set(fields) - allowed
    if bad:
        raise ValueError(f"{table}: недопустимые колонки {sorted(bad)}")


def update_unit(uid: str, **fields: Any) -> None:
    if not fields:
        return
    if "fact_ids" in fields and not isinstance(fields["fact_ids"], str):
        fields["fact_ids"] = json.dumps(fields["fact_ids"], ensure_ascii=False)
    if "brief_json" in fields and not isinstance(fields["brief_json"], str):
        fields["brief_json"] = json.dumps(fields["brief_json"], ensure_ascii=False)
    _check_cols(fields, _UNIT_COLS, "unit")
    cols = ", ".join(f"{k} = ?" for k in fields)
    with connect() as conn:
        conn.execute(f"UPDATE unit SET {cols} WHERE id = ?", (*fields.values(), uid))


# --------------------------------------------------------------------------- #
#  Артефакты и QA                                                              #
# --------------------------------------------------------------------------- #
def save_artifact(
    unit_id: str, branch: str, kind: str, body: str,
    cited_fact_ids: list[str], channel: str = "",
) -> int:
    with connect() as conn:
        # версия считается подзапросом в том же INSERT — атомарно, без гонки
        cur = conn.execute(
            "INSERT INTO artifact (unit_id, branch, kind, channel, body, "
            "cited_fact_ids, version) VALUES (?, ?, ?, ?, ?, ?, "
            "  COALESCE((SELECT MAX(version) FROM artifact "
            "            WHERE unit_id = ? AND kind = ?), 0) + 1) RETURNING id",
            (unit_id, branch, kind, channel, body,
             json.dumps(cited_fact_ids, ensure_ascii=False), unit_id, kind),
        )
        return _one(cur)["id"]


def get_artifact(artifact_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        row = _one(conn.execute("SELECT * FROM artifact WHERE id = ?", (artifact_id,)))
    if row:
        row["cited_fact_ids"] = json.loads(row["cited_fact_ids"])
    return row


def latest_artifact(unit_id: str, kind: str | None = None) -> dict[str, Any] | None:
    q = "SELECT * FROM artifact WHERE unit_id = ?"
    args: list[Any] = [unit_id]
    if kind:
        q += " AND kind = ?"; args.append(kind)
    q += " ORDER BY id DESC LIMIT 1"
    with connect() as conn:
        row = _one(conn.execute(q, args))
    if row:
        row["cited_fact_ids"] = json.loads(row["cited_fact_ids"])
    return row


def update_artifact(artifact_id: int, **fields: Any) -> None:
    if not fields:
        return
    if "cited_fact_ids" in fields and not isinstance(fields["cited_fact_ids"], str):
        fields["cited_fact_ids"] = json.dumps(fields["cited_fact_ids"], ensure_ascii=False)
    _check_cols(fields, _ARTIFACT_COLS, "artifact")
    cols = ", ".join(f"{k} = ?" for k in fields)
    with connect() as conn:
        conn.execute(f"UPDATE artifact SET {cols} WHERE id = ?",
                     (*fields.values(), artifact_id))


def log_qa(artifact_id: int, checker: str, verdict: str,
           score: float | None = None, details: Any = None) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO qa_log (artifact_id, checker, verdict, score, details) "
            "VALUES (?, ?, ?, ?, ?)",
            (artifact_id, checker, verdict, score,
             json.dumps(details, ensure_ascii=False) if details is not None else None),
        )


def qa_history(artifact_id: int) -> list[dict[str, Any]]:
    with connect() as conn:
        return _all(conn.execute(
            "SELECT * FROM qa_log WHERE artifact_id = ? ORDER BY id", (artifact_id,)
        ))


# --------------------------------------------------------------------------- #
#  Пробелы, решения, метрики                                                   #
# --------------------------------------------------------------------------- #
def add_gap(missing: str, questions: list[str],
            unit_id: str | None = None, category: str | None = None) -> int:
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO gap (unit_id, category, missing, questions) "
            "VALUES (?, ?, ?, ?) RETURNING id",
            (unit_id, category, missing, json.dumps(questions, ensure_ascii=False)),
        )
        return _one(cur)["id"]


def list_gaps(status: str = "open") -> list[dict[str, Any]]:
    with connect() as conn:
        rows = _all(conn.execute(
            "SELECT * FROM gap WHERE status = ? ORDER BY id", (status,)
        ))
    for r in rows:
        r["questions"] = json.loads(r["questions"]) if r["questions"] else []
    return rows


def log_decision(who: str, decision: str, unit_id: str | None = None,
                 context: str = "") -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO decision_log (who, unit_id, decision, context) "
            "VALUES (?, ?, ?, ?)",
            (who, unit_id, decision, context),
        )


def add_metric(unit_id: str, channel: str = "", **vals: Any) -> None:
    _check_cols(vals, _METRIC_COLS, "metric")
    cols = ["unit_id", "channel"] + list(vals.keys())
    with connect() as conn:
        conn.execute(
            f"INSERT INTO metric ({', '.join(cols)}) "
            f"VALUES ({', '.join('?' * len(cols))})",
            (unit_id, channel, *vals.values()),
        )


def list_metrics() -> list[dict[str, Any]]:
    with connect() as conn:
        return _all(conn.execute("SELECT * FROM metric ORDER BY unit_id, id"))
