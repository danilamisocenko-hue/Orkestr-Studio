"""Оркестратор: машина состояний над unit.status с человеческими гейтами.

Не линейный скрипт — в системе петли (QA ↔ доработка, аудитор ↔ доинтервью).
draft → brief_ready → generated → (qa) → qa_passed → [ГЕЙТ] → approved
                         ↑            ↓
                         └── needs_fix (≤ MAX_FIX_CYCLES, дальше эскалация)
"""

from __future__ import annotations

from . import db
from .pipeline import branch_a, branch_b, qa, strategy
from .taxonomy import MAX_FIX_CYCLES


def advance(uid: str, branch: str = "A", channel: str = "tg") -> str:
    """Сделать один шаг по машине состояний. Вернуть событие."""
    unit = db.get_unit(uid)
    if not unit:
        raise RuntimeError(f"Единица {uid} не найдена.")
    status = unit["status"]

    if status == "draft":
        strategy.make_brief(uid)
        return "brief_ready: Маркетолог+Продюсер выдали бриф"

    if status == "brief_ready":
        if branch.upper() == "A":
            art_id = branch_a.generate(uid)
        else:
            art_id = branch_b.write_post(uid, channel=channel)
        return f"generated: артефакт #{art_id} (ветка {branch.upper()})"

    if status == "needs_fix":
        if unit["fix_cycles"] >= MAX_FIX_CYCLES:
            return (
                f"escalate: {unit['fix_cycles']} цикла доработки исчерпаны — "
                "нужно решение человека (approve с правкой или reject)"
            )
        # ветку/канал берём из того, чем единица генерировалась, а не из
        # дефолтов текущего вызова — иначе перегенерация молча меняет формат
        prev = db.latest_artifact(uid)
        if prev:
            branch = prev["branch"]
            channel = prev.get("channel") or channel
        diagnosis = qa.last_diagnosis(uid)
        if branch.upper() == "A":
            art_id = branch_a.generate(uid, diagnosis=diagnosis)
        else:
            art_id = branch_b.write_post(uid, channel=channel, diagnosis=diagnosis)
        return f"regenerated: артефакт #{art_id} по диагнозу (ветка {branch.upper()})"

    if status == "generated":
        summary = qa.run_qa(uid)
        if summary.get("result") == "qa_passed":
            return f"qa_passed: Q1={summary['Q1']}, Q3={summary.get('Q3')} — ждёт гейт"
        return f"needs_fix: {summary.get('diagnosis', '')[:200]}"

    if status == "qa_passed":
        return "gate: ждёт человеческого решения (factory approve / reject)"

    return f"idle: статус {status}, шагов нет"


def auto(uid: str, branch: str = "A", channel: str = "tg",
         max_steps: int = 12) -> list[str]:
    """Гнать единицу до гейта/эскалации. Возвращает список событий."""
    events = []
    for _ in range(max_steps):
        ev = advance(uid, branch=branch, channel=channel)
        events.append(ev)
        if ev.split(":")[0] in ("gate", "escalate", "idle"):
            break
    return events


# --------------------------------------------------------------------------- #
#  Человеческие гейты                                                          #
# --------------------------------------------------------------------------- #
def _require_unit(uid: str) -> dict:
    unit = db.get_unit(uid)
    if not unit:
        raise RuntimeError(f"Единица {uid} не найдена — проверь id (factory status).")
    return unit


def approve(uid: str, note: str = "") -> None:
    unit = _require_unit(uid)
    if unit["status"] not in ("qa_passed", "needs_fix", "generated"):
        raise RuntimeError(f"{uid} в статусе {unit['status']} — утверждать нечего.")
    db.update_unit(uid, status="approved")
    art = db.latest_artifact(uid)
    if art:
        db.update_artifact(art["id"], qa_status="approved")
        db.log_qa(art["id"], "gate", "approved", details={"note": note})
    db.log_decision("human", f"Гейт: утверждено. {note}", unit_id=uid)


def reject(uid: str, reason: str) -> None:
    unit = _require_unit(uid)
    # draft/brief_ready возвращать нельзя (уйдёт в генерацию без брифа),
    # published — тоже (регресс опубликованного вне машины состояний)
    if unit["status"] not in ("qa_passed", "generated", "needs_fix", "approved"):
        raise RuntimeError(f"{uid} в статусе {unit['status']} — возвращать нечего.")
    db.update_unit(uid, status="needs_fix", fix_cycles=0)  # человеческий диагноз обнуляет счётчик
    art = db.latest_artifact(uid)
    if art:
        db.log_qa(art["id"], "gate", "rejected", details={"reason": reason})
    db.log_decision("human", f"Гейт: возврат. Причина: {reason}", unit_id=uid)


def mark_published(uid: str, channel: str = "") -> None:
    unit = _require_unit(uid)
    if unit["status"] != "approved":
        raise RuntimeError(f"{uid} не утверждён ({unit['status']}).")
    db.update_unit(uid, status="published")
    db.log_decision("human", f"Опубликовано{f' в {channel}' if channel else ''}",
                    unit_id=uid)
