"""Этап 3 — стратегия: Маркетолог + Продюсер выдают единый бриф на единицу.

Бриф — единственный вход генераторов. Дискуссия М↔П решается правилом
«цель ступени первична, форма её обслуживает» и логируется в decision_log.
"""

from __future__ import annotations

from .. import db
from ..agents import run_json
from ..models import UnitBrief
from ..prompts import STRATEGY_DUO
from ..taxonomy import LADDER_STEPS
from .stem import style_context


def make_brief(uid: str) -> UnitBrief:
    unit = db.get_unit(uid)
    if not unit:
        raise RuntimeError(f"Единица {uid} не найдена.")
    seg = db.get_segment(unit["segment_id"])
    facts = [db.get_fact(fid) for fid in unit["fact_ids"]]
    facts_block = "\n".join(
        f'[{f["id"]}] ({f["category"]}) {f["claim"]} | «{f["verbatim_quote"]}»'
        for f in facts if f
    ) or "(фактура под единицу не привязана — used needs_dobor)"

    expert = db.get_expert()
    brief = run_json(
        "strategy", STRATEGY_DUO,
        f"ЕДИНИЦА: {uid} | сегмент {seg['name']} | "
        f"ступень {unit['step']} ({LADDER_STEPS[unit['step']]})\n"
        f"СМЫСЛ-МОСТ: {unit['key_meaning']}\nБАРЬЕР: {unit['barrier']}\n"
        f"ЦЕЛЬ (дефолт): {unit['goal']}\n\n"
        f"ПРОФИЛЬ СЕГМЕНТА: {seg.get('profile') or '(нет)'}\n\n"
        f"ПРИВЯЗАННАЯ ФАКТУРА:\n{facts_block}\n\n"
        f"{style_context(expert['id']) if expert else ''}\n\n"
        "Выдай единый согласованный бриф Маркетолога и Продюсера.",
        UnitBrief,
    )

    known = {f["id"] for f in db.list_facts()}
    must_use = [f for f in brief.must_use_fact_ids if f in known] or unit["fact_ids"]

    db.update_unit(
        uid,
        goal=brief.goal, key_meaning=brief.key_meaning, barrier=brief.barrier,
        format=brief.format, rubric=brief.rubric,
        fact_ids=sorted(set(unit["fact_ids"]) | set(must_use)),
        brief_json=brief.model_dump(),
        status="brief_ready",
    )
    db.log_decision("marketer", brief.marketer_note, unit_id=uid)
    db.log_decision("producer", brief.producer_note, unit_id=uid)
    return brief
