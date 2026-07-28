"""Ветка A — Shorts: A1 углы → A2 хуки → A3 сценарий (+A4 раскадровка внутри)."""

from __future__ import annotations

import re

from .. import db
from ..agents import run_json
from ..models import AngleSet, HookSet, ShortsScript
from ..prompts import ANGLE_GENERATOR, HOOK_GENERATOR, SHORTS_WRITER
from ..taxonomy import LADDER_STEPS
from .stem import style_context

_FACT_TAG = re.compile(r"\[F-\d{3,}\]")


def _unit_context(unit: dict) -> str:
    seg = db.get_segment(unit["segment_id"])
    facts = [db.get_fact(fid) for fid in unit["fact_ids"]]
    facts_block = "\n".join(
        f'[{f["id"]}] ({f["category"]}) {f["claim"]} | «{f["verbatim_quote"]}»'
        for f in facts if f
    ) or "(карточек нет)"
    brief = unit.get("brief") or {}
    return (
        f"ЕДИНИЦА {unit['id']} | сегмент {seg['name']} | "
        f"ступень {unit['step']} ({LADDER_STEPS[unit['step']]}) | цель {unit['goal']}\n"
        f"СМЫСЛ-МОСТ: {unit['key_meaning']}\nБАРЬЕР: {unit['barrier']}\n"
        f"БРИФ: формат={unit.get('format')}, рубрика={unit.get('rubric')}, "
        f"хук-политика={brief.get('hook_policy', '')}, CTA={brief.get('cta', '')}\n"
        f"ПРОФИЛЬ СЕГМЕНТА: {seg.get('profile') or '(нет)'}\n"
        f"ДОСТУПНАЯ ФАКТУРА (использовать ТОЛЬКО эти карточки):\n{facts_block}"
    )


def gen_angles(uid: str) -> AngleSet:
    unit = db.get_unit(uid)
    angles = run_json(
        "angles", ANGLE_GENERATOR,
        _unit_context(unit) + "\n\nДай 3-5 углов, укажи лучший.",
        AngleSet,
    )
    idx = min(max(angles.recommended, 0), len(angles.angles) - 1)
    db.update_unit(uid, angle=angles.angles[idx].title)
    return angles


def gen_hooks(uid: str) -> HookSet:
    unit = db.get_unit(uid)
    expert = db.get_expert()
    hooks = run_json(
        "hooks", HOOK_GENERATOR,
        _unit_context(unit)
        + f"\n\nУТВЕРЖДЁННЫЙ УГОЛ: {unit.get('angle')}\n"
        + (style_context(expert["id"]) if expert else "")
        + "\n\n10 вариантов хука, 3 финалиста.",
        HookSet,
    )
    finalists = [i for i in hooks.finalists if 0 <= i < len(hooks.all_variants)]
    best = hooks.all_variants[finalists[0]] if finalists else hooks.all_variants[0]
    db.update_unit(uid, hook=best.text)
    return hooks


def write_script(uid: str, diagnosis: str = "") -> int:
    """A3+A4: сценарий с раскадровкой. Возвращает artifact_id."""
    unit = db.get_unit(uid)
    expert = db.get_expert()
    diag_block = (
        f"\n\nДИАГНОЗ ПРОШЛОЙ ВЕРСИИ (исправь именно это):\n{diagnosis}"
        if diagnosis else ""
    )
    script = run_json(
        "script", SHORTS_WRITER,
        _unit_context(unit)
        + f"\n\nУГОЛ: {unit.get('angle')}\nХУК (первые 3 сек): {unit.get('hook')}\n"
        + (style_context(expert["id"]) if expert else "")
        + diag_block
        + "\n\nНапиши полный сценарий со сценами.",
        ShortsScript,
    )

    lines = []
    for sc in script.scenes:
        lines.append(f"[{sc.timecode}]")
        lines.append(f"ЗАКАДР: {sc.voice}")
        lines.append(f"КАДР: {sc.visual}")
        if sc.title_text:
            lines.append(f"ПЛАШКА: {sc.title_text}")
        lines.append("")
    lines.append(f"CTA: {script.cta}")
    if script.props:
        lines.append(f"РЕКВИЗИТ: {', '.join(script.props)}")
    body = "\n".join(lines)

    cited = sorted(set(_FACT_TAG.findall(body)))
    cited = [c.strip("[]") for c in cited]
    art_id = db.save_artifact(uid, "A", "script", body, cited, channel="shorts")

    for need in script.dobor_needed:
        db.add_gap(need, [f"Добор для {uid}: {need}"], unit_id=uid)
    db.update_unit(uid, status="generated")
    return art_id


def generate(uid: str, diagnosis: str = "") -> int:
    """Полный проход ветки A по единице. Возвращает artifact_id."""
    unit = db.get_unit(uid)
    # при доработке угол/хук не пересоздаём — правим сценарий по диагнозу
    if not unit.get("angle") or not diagnosis:
        gen_angles(uid)
    if not unit.get("hook") or not diagnosis:
        gen_hooks(uid)
    return write_script(uid, diagnosis=diagnosis)
