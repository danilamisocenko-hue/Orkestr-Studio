"""Ветка B — тексты: B1 цепочки → B2 посты → B3 кросс-адаптация."""

from __future__ import annotations

import re

from .. import db
from ..agents import run_json
from ..models import AdaptationSet, ChainMap, PostDraft
from ..prompts import CHAIN_ARCHITECT, CROSS_ADAPTER, POST_WRITER
from ..taxonomy import LADDER_STEPS
from .branch_a import _unit_context
from .stem import style_context

_FACT_TAG = re.compile(r"\[F-\d{3,}\]")


# --------------------------------------------------------------------------- #
#  B1 Архитектор цепочек                                                       #
# --------------------------------------------------------------------------- #
def build_chain(segment_id: str) -> ChainMap:
    seg = db.get_segment(segment_id)
    units = db.list_units(segment_id=segment_id)
    if not units:
        raise RuntimeError(f"У {segment_id} нет единиц — сначала factory map.")
    units_block = "\n".join(
        f'{u["id"]} | ступень {u["step"]} ({LADDER_STEPS[u["step"]]}) | '
        f'цель {u["goal"]} | смысл: {u["key_meaning"]}'
        for u in units
    )
    chain = run_json(
        "strategy", CHAIN_ARCHITECT,
        f"СЕГМЕНТ: {seg['id']} {seg['name']}\n"
        f"ПРОФИЛЬ (каналы!): {seg.get('profile') or '(нет)'}\n\n"
        f"ДОСТУПНЫЕ ЕДИНИЦЫ РЕДМАТРИЦЫ:\n{units_block}\n\n"
        "Собери серию прогрева: порядок, каналы, роли, дни.",
        ChainMap,
    )
    db.log_decision(
        "producer", f"Цепочка «{chain.chain_name}»: {chain.logic}",
        context=chain.model_dump_json(),
    )
    return chain


# --------------------------------------------------------------------------- #
#  B2 Копирайтер постов                                                        #
# --------------------------------------------------------------------------- #
def write_post(uid: str, channel: str = "tg", role: str = "",
               diagnosis: str = "") -> int:
    unit = db.get_unit(uid)
    if unit is None:
        raise RuntimeError(f"Единица {uid} не найдена — проверь id (factory status).")
    expert = db.get_expert()
    diag_block = (
        f"\n\nДИАГНОЗ ПРОШЛОЙ ВЕРСИИ (исправь именно это):\n{diagnosis}"
        if diagnosis else ""
    )
    post = run_json(
        "copy", POST_WRITER,
        _unit_context(unit)
        + f"\n\nПЛОЩАДКА: {channel}"
        + (f"\nРОЛЬ В ЦЕПОЧКЕ: {role}" if role else "")
        + "\n" + (style_context(expert["id"]) if expert else "")
        + diag_block
        + "\n\nНапиши пост.",
        PostDraft,
    )
    body = f"{post.hook_line}\n\n{post.body}\n\n{post.cta}"
    cited = [c.strip("[]") for c in sorted(set(_FACT_TAG.findall(body)))]
    art_id = db.save_artifact(uid, "B", "post", body, cited, channel=channel)

    for need in post.dobor_needed:
        db.add_gap(need, [f"Добор для {uid}: {need}"], unit_id=uid)
    db.update_unit(uid, status="generated")
    return art_id


# --------------------------------------------------------------------------- #
#  B3 Адаптер кросс-форматов (только по прошедшему QA материалу)               #
# --------------------------------------------------------------------------- #
def adapt(uid: str) -> list[int]:
    unit = db.get_unit(uid)
    if unit is None:
        raise RuntimeError(f"Единица {uid} не найдена — проверь id (factory status).")
    if unit["status"] not in ("qa_passed", "approved", "published"):
        raise RuntimeError(
            f"B3 работает только по прошедшему QA материалу; {uid} в статусе "
            f"{unit['status']}."
        )
    src = db.latest_artifact(uid)
    if not src:
        raise RuntimeError(f"У {uid} нет артефактов.")

    seg = db.get_segment(unit["segment_id"])
    adaptations = run_json(
        "copy", CROSS_ADAPTER,
        f"ИСХОДНИК ({src['kind']}, канал {src['channel']}), ПРОШЁЛ QA:\n---\n"
        f"{src['body']}\n---\n\n"
        f"КАНАЛЫ СЕГМЕНТА: {seg.get('profile', {}).get('channels', ['tg', 'vk'])}\n\n"
        "Собери пакет адаптаций «1 ID = видео + пост + карусель» (без нового).",
        AdaptationSet,
    )

    src_tags = set(_FACT_TAG.findall(src["body"]))
    ids = []
    for item in adaptations.items:
        # механическая гарантия: адаптация не может содержать НОВЫХ тегов
        new_tags = set(_FACT_TAG.findall(item.body)) - src_tags
        if new_tags:
            continue  # нарушение закона B3 — адаптация отбрасывается
        cited = [c.strip("[]") for c in sorted(set(_FACT_TAG.findall(item.body)))]
        ids.append(db.save_artifact(uid, "B", item.kind, item.body, cited,
                                    channel=item.channel))
    return ids
