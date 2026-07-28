"""Этап 1 — ствол: интервью-гайд, банк фактуры, голос эксперта, аудит пробелов."""

from __future__ import annotations

import json
import re

from .. import db
from ..agents import run_json
from ..embeddings import embed_texts, lexical_sim
from ..models import FactCardBatch, GapReport, InterviewGuide, StyleProfile
from ..prompts import ARCHIVIST, GAP_AUDITOR, INTERVIEWER, VOICE_PROFILER
from ..taxonomy import LADDER_STEPS

CHUNK_CHARS = 2800
CHUNK_OVERLAP = 300
DEDUPE_SIM = 0.72  # выше — считаем дублем существующей карточки

_NUM_RE = re.compile(r"\d+(?:[.,]\d+)?")


def _nums(s: str) -> set[str]:
    return set(_NUM_RE.findall(s))


# --------------------------------------------------------------------------- #
#  1.1 Интервьюер-методист                                                     #
# --------------------------------------------------------------------------- #
def make_interview_guide(expert_brief: str) -> InterviewGuide:
    return run_json(
        "research", INTERVIEWER,
        f"Бриф эксперта:\n{expert_brief}\n\n"
        "Составь гайд интервью: блоки вопросов по категориям фактуры. "
        "Не обязательно все 37 в лоб — сгруппируй смежные, но покрытие держи полным.",
        InterviewGuide,
    )


# --------------------------------------------------------------------------- #
#  1.2 Архивариус фактуры                                                      #
# --------------------------------------------------------------------------- #
def _split_long(p: str) -> list[str]:
    """Жёстко режем абзац длиннее лимита на окна с перехлёстом.

    Whisper часто отдаёт транскрипт одной строкой без \\n — без этого весь
    текст ушёл бы в LLM одним куском (переполнение/потеря хвоста фактов).
    """
    if len(p) <= CHUNK_CHARS:
        return [p]
    # окно = лимит минус перехлёст: буферный цикл ниже сам добавит перехлёст
    # с прошлого чанка, и итоговый чанк не вылезет за CHUNK_CHARS
    win = CHUNK_CHARS - CHUNK_OVERLAP
    return [p[i:i + win] for i in range(0, len(p), win)]


def _chunks(text: str) -> list[str]:
    """Резка транскрипта по границам абзацев с перехлёстом."""
    paras = [
        piece
        for p in text.split("\n") if p.strip()
        for piece in _split_long(p.strip())
    ]
    out, buf = [], ""
    for p in paras:
        if len(buf) + len(p) > CHUNK_CHARS and buf:
            out.append(buf)
            buf = buf[-CHUNK_OVERLAP:] + "\n" + p
        else:
            buf = f"{buf}\n{p}" if buf else p
    if buf:
        out.append(buf)
    return out


def extract_facts(interview_id: int | None = None, progress=None) -> list[str]:
    """Транскрипт → атомарные карточки [F-###] в банк. Возвращает новые ID."""
    interview = db.get_interview(interview_id)
    if not interview:
        raise RuntimeError("Нет интервью в базе — сначала загрузи транскрипт.")

    existing = db.list_facts()
    known_claims = [f["claim"] for f in existing]
    new_ids: list[str] = []

    chunks = _chunks(interview["transcript"])
    for i, chunk in enumerate(chunks, 1):
        if progress:
            progress(f"чанк {i}/{len(chunks)}")
        seen_block = ""
        if known_claims:
            tail = known_claims[-40:]  # напоминание, что уже извлечено
            seen_block = "\nУЖЕ ИЗВЛЕЧЕНО (не дублируй):\n" + "\n".join(
                f"- {c}" for c in tail
            )
        batch = run_json(
            "archivist", ARCHIVIST,
            f"Кусок транскрипта интервью:\n---\n{chunk}\n---{seen_block}\n\n"
            "Извлеки атомарные карточки фактов.",
            FactCardBatch,
        )
        for card in batch.cards:
            # дубль только если И лексика близка, И набор чисел совпадает:
            # факт, отличающийся лишь цифрой (чек 50к vs 90к), — не дубль
            cnums = _nums(card.claim)
            if any(lexical_sim(card.claim, kc) > DEDUPE_SIM and _nums(kc) == cnums
                   for kc in known_claims):
                continue
            fid = db.add_fact(
                card.category, card.claim, card.verbatim_quote,
                timecode=card.timecode, interview_id=interview["id"],
            )
            known_claims.append(card.claim)
            new_ids.append(fid)

    # эмбеддинги пачкой (если доступны) — для ретрива в Q1
    if new_ids:
        facts = [db.get_fact(fid) for fid in new_ids]
        vecs = embed_texts([f'{f["claim"]} {f["verbatim_quote"]}' for f in facts])
        if vecs:
            for f, v in zip(facts, vecs):
                db.set_fact_embedding(f["id"], v)
    return new_ids


# --------------------------------------------------------------------------- #
#  1.3 Голос эксперта                                                          #
# --------------------------------------------------------------------------- #
def profile_voice(expert_id: int, interview_id: int | None = None) -> StyleProfile:
    interview = db.get_interview(interview_id)
    if not interview:
        raise RuntimeError("Нет интервью в базе.")
    profile = run_json(
        "voice", VOICE_PROFILER,
        f"Транскрипт (речь эксперта):\n---\n{interview['transcript'][:12000]}\n---\n"
        "Извлеки речевой портрет.",
        StyleProfile,
    )
    guide_text = (
        f"ЛЕКСИКА: {', '.join(profile.lexicon)}\n"
        f"СИНТАКСИС: {profile.syntax}\n"
        f"ФИРМЕННЫЕ ХОДЫ: {'; '.join(profile.signature_moves)}\n"
        f"НИКОГДА НЕ СКАЖЕТ: {'; '.join(profile.never_says)}\n"
        f"ТОН: {profile.tone}"
    )
    db.save_style_guide(expert_id, guide_text, profile.blacklist)
    return profile


def style_context(expert_id: int) -> str:
    """Стайл-гайд + чёрный список в формате для промптов генераторов."""
    sg = db.get_style_guide(expert_id)
    if not sg:
        return "Стайл-гайд ещё не снят: пиши сдержанно и разговорно, без клише."
    return (
        f"СТАЙЛ-ГАЙД ЭКСПЕРТА:\n{sg['guide']}\n"
        f"ЧЁРНЫЙ СПИСОК (запрещено): {', '.join(sg['blacklist'])}"
    )


# --------------------------------------------------------------------------- #
#  1.4 Аудитор пробелов                                                        #
# --------------------------------------------------------------------------- #
def audit_gaps(segment_id: str | None = None) -> GapReport:
    facts = db.list_facts()
    facts_digest = "\n".join(
        f'[{f["id"]}] ({f["category"]}) {f["claim"]}' for f in facts
    ) or "Банк пуст."
    segs = [db.get_segment(segment_id)] if segment_id else db.list_segments()
    seg_block = "\n".join(
        f'{s["id"]} {s["name"]}: {s.get("description") or ""}' for s in segs if s
    )
    ladder = "\n".join(f"{k}. {v}" for k, v in LADDER_STEPS.items())

    report = run_json(
        "research", GAP_AUDITOR,
        f"СЕГМЕНТЫ:\n{seg_block}\n\nЛЕСТНИЦА:\n{ladder}\n\n"
        f"БАНК ФАКТУРЫ:\n{facts_digest}\n\n"
        "Найди пробелы: под какие «сегмент × ступень» фактов нет или мало. "
        "Дай вопросы для доинтервью.",
        GapReport,
    )
    for gap in report.gaps:
        db.add_gap(gap.missing, gap.questions, category=gap.category)
    return report
