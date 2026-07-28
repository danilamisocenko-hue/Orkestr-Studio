"""Оркестрация наполнения базы знаний по одному референсу.

URL → транскрибация → разбор (раскадровка + сценарий) → запись в БД.
"""

from __future__ import annotations

from dataclasses import dataclass

from .. import db
from . import breakdown, transcribe


@dataclass
class IngestResult:
    video_id: int
    breakdown_id: int
    script_id: int
    n_shots: int
    n_segments: int


def ingest_reference(url: str, format_slug: str) -> IngestResult:
    fmt = db.get_format_by_slug(format_slug)
    if fmt is None:
        raise ValueError(f"Формат '{format_slug}' не найден. Сначала reels add-format.")

    video_id = db.create_reference_video(fmt["id"], source_url=url)
    try:
        # 1. Транскрибация
        tr = transcribe.transcribe_url(url)
        db.update_reference_video(
            video_id,
            transcript=tr.text,
            title=tr.title,
            platform=tr.platform,
            duration_sec=tr.duration_sec,
            status="transcribed",
        )

        # 2. Разбор
        analysis = breakdown.analyze(tr.text, fmt["title"], fmt.get("description") or "")

        # 3. Запись раскадровки и сценария
        bd_id = db.save_breakdown(
            video_id, fmt["id"], [s.model_dump() for s in analysis.shots]
        )
        sc_id = db.save_script(
            video_id,
            fmt["id"],
            breakdown.to_script_structure(analysis),
            breakdown.to_full_text(analysis),
        )
        db.update_reference_video(video_id, status="done")

        return IngestResult(
            video_id=video_id,
            breakdown_id=bd_id,
            script_id=sc_id,
            n_shots=len(analysis.shots),
            n_segments=len(analysis.segments),
        )
    except Exception as e:  # noqa: BLE001
        db.update_reference_video(video_id, status="error", error=str(e)[:500])
        raise
