"""Этап 5 — QA-контур: Q1 факт-чек → Q2 голос → Q3 критик → вердикт.

Q1 — не «проверь себя» промптом, а механизм:
  предложение с тегом → достаём карточку + топ-3 похожих (ретрив) →
  строгая сверка «подтверждает ли verbatim цитата это предложение».
Ложные теги ([F-999] которого нет) режутся кодом до LLM.
Q2 защищён кодом: если после правки голоса сместились цифры или теги
(в т.ч. перенос тега на другое предложение, обмен чисел местами) —
правка отбрасывается целиком.
"""

from __future__ import annotations

import json
import re

from .. import db
from ..agents import run_json
from ..embeddings import embed_texts, rank_similar
from ..models import CritiqueReport, FactcheckReport, VoiceEditResult
from ..prompts import FACTCHECKER, SEGMENT_CRITIC, VOICE_EDITOR
from ..taxonomy import LADDER_STEPS, Q3_PASS_SCORE
from .stem import style_context

_FACT_TAG = re.compile(r"\[(F-\d{3,})\]")
_SENT_SPLIT = re.compile(r"(?<=[.!?…])\s+")
# Число: группы по 3 цифры с пробелом/nbsp как тыс. разделителем, десятичная
# часть только если за разделителем идут цифры. НЕ захватывает конечную
# пунктуацию предложения и НЕ склеивает числа через перенос строки.
_NUMBERS = re.compile(r"\d+(?:[\x20\xa0]\d{3})*(?:[.,]\d+)?")
# Таймкоды сцен ([0:00-0:03]) — их переформат не считается изменением факта.
_TIMECODE = re.compile(r"\b\d{1,2}:\d{2}(?:\s*[-–—]\s*\d{1,2}:\d{2})?\b")

# Разметка сценария Shorts, НЕ несущая озвученных фактических утверждений:
# кадр (визуал), плашка (дублирует озвучку на экране), реквизит, CTA-метка,
# титры/графика/звук. В факт-чек как «проза без тегов» такие строки не идут.
_SCAFFOLD_LINE = re.compile(
    r"^\s*(?:КАДР|ПЛАШКА|ТИТР|ГРАФИКА|ТЕКСТ\s+НА\s+ЭКРАНЕ|SFX|ЗВУК|МУЗЫКА"
    r"|РЕКВИЗИТ|ЛОКАЦИЯ|CTA)\b\s*[:\-—]",
    re.IGNORECASE,
)
# Метка озвучки — снимаем перед сверкой, само утверждение остаётся прозой.
_VO_LABEL = re.compile(
    r"^\s*(?:ЗАКАДР|ГОЛОС(?:\s+ЗА\s+КАДРОМ)?|ДИКТОР|VO)\s*[:\-—]\s*",
    re.IGNORECASE,
)


def _sentences(body: str) -> list[str]:
    out = []
    for line in body.splitlines():
        line = line.strip()
        if not line:
            continue
        out.extend(s.strip() for s in _SENT_SPLIT.split(line) if s.strip())
    return out


def _is_scaffold(line: str) -> bool:
    """Строка — визуальная/служебная разметка сценария, а не озвученная проза."""
    s = line.strip().strip("[]()").strip()
    if not s:
        return True
    if _TIMECODE.fullmatch(s):
        return True
    return bool(_SCAFFOLD_LINE.match(line))


def _voiceover(body: str) -> str:
    """Только озвученная проза (несёт фактические утверждения): визуальный слой,
    плашки, таймкоды и реквизит отбрасываем, метку «ЗАКАДР:» снимаем."""
    out = [
        _VO_LABEL.sub("", raw.strip())
        for raw in body.splitlines()
        if not _is_scaffold(raw)
    ]
    return "\n".join(line for line in out if line.strip())


# --------------------------------------------------------------------------- #
#  Q1 Факт-чекер                                                               #
# --------------------------------------------------------------------------- #
def q1_factcheck(artifact_id: int) -> tuple[str, FactcheckReport | None]:
    """Вернуть (вердикт green|yellow|red, отчёт)."""
    art = db.get_artifact(artifact_id)
    body = art["body"]
    all_facts = db.list_facts()
    known_ids = {f["id"] for f in all_facts}

    tagged, untagged = [], []
    for s in _sentences(_voiceover(body)):
        tags = _FACT_TAG.findall(s)
        if tags:
            tagged.append((s, tags))
        else:
            untagged.append(s)

    # --- механический слой: ссылки на несуществующие карточки = red сразу ---
    phantom = [
        (s, t) for s, tags in tagged for t in tags if t not in known_ids
    ]
    if phantom:
        details = {"phantom_tags": [{"sentence": s, "tag": t} for s, t in phantom]}
        db.log_qa(artifact_id, "Q1", "red", details=details)
        db.update_artifact(artifact_id, qa_status="red")
        return "red", None

    # --- ретрив: для каждого утверждения тегированная карточка + топ-3 похожих
    queries = [s for s, _ in tagged]
    q_vecs = embed_texts(queries) if queries else None
    payload = []
    for i, (s, tags) in enumerate(tagged):
        primary = [db.get_fact(t) for t in tags]
        qv = q_vecs[i] if q_vecs else None
        similar = rank_similar(s, all_facts, top_k=3, query_vec=qv)
        cards = {f["id"]: f for f in primary + similar if f}
        payload.append({
            "sentence": s,
            "tagged": tags,
            "cards": [
                {"id": c["id"], "claim": c["claim"], "quote": c["verbatim_quote"]}
                for c in cards.values()
            ],
        })

    report = run_json(
        "qa", FACTCHECKER,
        "УТВЕРЖДЕНИЯ С ТЕГАМИ (сверь каждое с карточками-кандидатами):\n"
        + json.dumps(payload, ensure_ascii=False, indent=1)
        + "\n\nПРЕДЛОЖЕНИЯ БЕЗ ТЕГОВ (найди фактические утверждения):\n"
        + json.dumps(untagged, ensure_ascii=False, indent=1),
        FactcheckReport,
    )

    # --- вердикт + авто-починка yellow (подмена тега только в ЭТОМ предложении) ---
    verdict = "green"
    new_body = body
    for v in report.verdicts:
        if v.verdict == "red":
            verdict = "red"
        elif v.verdict == "yellow" and verdict != "red":
            verdict = "yellow"
            # правим тег ТОЛЬКО в проблемном предложении, не глобально по телу
            if (v.correct_fact_id in known_ids and v.tagged_fact_id
                    and v.sentence and v.sentence in new_body):
                fixed = v.sentence.replace(
                    f"[{v.tagged_fact_id}]", f"[{v.correct_fact_id}]"
                )
                new_body = new_body.replace(v.sentence, fixed, 1)
    if report.untagged_factual:
        verdict = "red"

    if new_body != body:
        cited = sorted(set(_FACT_TAG.findall(new_body)))
        db.update_artifact(artifact_id, body=new_body, cited_fact_ids=cited)

    db.log_qa(artifact_id, "Q1", verdict, details=report.model_dump())
    db.update_artifact(artifact_id, qa_status=verdict)
    return verdict, report


# --------------------------------------------------------------------------- #
#  Q2 Редактор голоса (с механической защитой фактов)                          #
# --------------------------------------------------------------------------- #
def _fact_fingerprint(text: str) -> list[tuple]:
    """Позиционный отпечаток: (теги, числа) по каждому предложению с фактами.

    Позиционность (по предложениям, без сортировки) ловит обмен чисел местами
    и перенос тега на другое утверждение. Таймкоды сцен вырезаем — их переформат
    не считается правкой факта.
    """
    clean = _TIMECODE.sub(" ", text)
    out: list[tuple] = []
    for s in _sentences(clean):
        tags = tuple(_FACT_TAG.findall(s))
        nums = tuple(n.replace("\x20", "").replace("\xa0", "")
                     for n in _NUMBERS.findall(s))
        if tags or nums:
            out.append((tags, nums))
    return out


def q2_voice(artifact_id: int) -> VoiceEditResult | None:
    art = db.get_artifact(artifact_id)
    expert = db.get_expert()
    result = run_json(
        "cleanup", VOICE_EDITOR,
        (style_context(expert["id"]) if expert else "")
        + f"\n\nЧЕРНОВИК:\n---\n{art['body']}\n---\n\nПравь голос, не трогая факты.",
        VoiceEditResult,
    )
    before = _fact_fingerprint(art["body"])
    after = _fact_fingerprint(result.edited_text)
    if before != after:
        # правка сместила цифры/теги — отбрасываем целиком, факты дороже стиля
        db.log_qa(artifact_id, "Q2", "rejected_edit",
                  details={"reason": "правка сместила цифры/теги", "changes": result.changes})
        return None
    db.update_artifact(artifact_id, body=result.edited_text)
    db.log_qa(artifact_id, "Q2", "ok",
              details={"changes": result.changes, "slop_removed": result.slop_removed})
    return result


# --------------------------------------------------------------------------- #
#  Q3 Критик-сегмент                                                           #
# --------------------------------------------------------------------------- #
def q3_critique(artifact_id: int) -> CritiqueReport:
    art = db.get_artifact(artifact_id)
    unit = db.get_unit(art["unit_id"])
    seg = db.get_segment(unit["segment_id"])
    report = run_json(
        "critic", SEGMENT_CRITIC,
        f"ТЫ — человек из сегмента: {seg['name']} ({seg.get('description') or ''}), "
        f"твой профиль: {seg.get('profile') or '(нет)'}\n"
        f"ТЫ НА СТУПЕНИ {unit['step']}: {LADDER_STEPS[unit['step']]}\n"
        f"ЦЕЛЬ ЕДИНИЦЫ: {unit['goal']} (CTA должен вести на ступень {unit['step'] + 1})\n\n"
        f"МАТЕРИАЛ ({art['kind']}):\n---\n{art['body']}\n---\n\n"
        "Оцени по чек-листу и поставь скор.",
        CritiqueReport,
    )
    verdict = "green" if report.score >= Q3_PASS_SCORE else "red"
    db.log_qa(artifact_id, "Q3", verdict, score=report.score,
              details=report.model_dump())
    return report


# --------------------------------------------------------------------------- #
#  Полный QA-проход единицы                                                    #
# --------------------------------------------------------------------------- #
def run_qa(uid: str) -> dict:
    """Q1 → Q2 → Q3. Обновляет статус единицы. Возвращает сводку."""
    unit = db.get_unit(uid)
    if unit is None:
        raise RuntimeError(f"Единица {uid} не найдена.")
    if unit["status"] in ("approved", "published"):
        raise RuntimeError(
            f"{uid} в статусе {unit['status']} — QA поверх утверждённого запрещён; "
            "сначала factory reject для возврата на доработку."
        )
    art = db.latest_artifact(uid)
    if not art:
        raise RuntimeError(f"У {uid} нет артефакта — сначала produce.")

    summary: dict = {"artifact_id": art["id"]}

    v1, r1 = q1_factcheck(art["id"])
    summary["Q1"] = v1
    if v1 == "red":
        diag = "Q1 (факт-чек) красный: "
        if r1:
            reds = [v.reason for v in r1.verdicts if v.verdict == "red"]
            diag += "; ".join(reds) or "см. протокол"
            if r1.untagged_factual:
                diag += f" | без тегов: {r1.untagged_factual[:3]}"
        else:
            diag += "ссылки на несуществующие карточки"
        db.update_unit(uid, status="needs_fix", fix_cycles=unit["fix_cycles"] + 1)
        summary["diagnosis"] = diag
        return summary

    r2 = q2_voice(art["id"])
    summary["Q2"] = "ok" if r2 else "rejected_edit"

    r3 = q3_critique(art["id"])
    summary["Q3"] = r3.score
    if r3.score < Q3_PASS_SCORE:
        db.update_unit(uid, status="needs_fix", fix_cycles=unit["fix_cycles"] + 1)
        summary["diagnosis"] = f"{r3.diagnosis} | правки: {'; '.join(r3.fix_hints)}"
        return summary

    db.update_unit(uid, status="qa_passed")
    db.update_artifact(art["id"], qa_status="green")
    summary["result"] = "qa_passed"
    return summary


def last_diagnosis(uid: str) -> str:
    """Достать последний диагноз QA для перегенерации."""
    art = db.latest_artifact(uid)
    if not art:
        return ""
    for entry in reversed(db.qa_history(art["id"])):
        if entry["checker"] in ("Q1", "Q3", "gate") and entry["verdict"] in ("red", "rejected"):
            det = json.loads(entry["details"]) if entry["details"] else {}
            if entry["checker"] == "Q3":
                return f'{det.get("diagnosis", "")} | {"; ".join(det.get("fix_hints", []))}'
            if entry["checker"] == "gate":
                return det.get("reason", "")
            return json.dumps(det, ensure_ascii=False)[:800]
    return ""


def escalated(uid: str) -> bool:
    from ..taxonomy import MAX_FIX_CYCLES

    unit = db.get_unit(uid)
    return bool(unit) and unit["fix_cycles"] >= MAX_FIX_CYCLES
