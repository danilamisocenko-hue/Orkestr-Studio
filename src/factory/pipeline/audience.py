"""Этап 2 — ЦА: сегментатор, аналитик сегмента (×N), маппер лестницы."""

from __future__ import annotations

from .. import db
from ..agents import run_json
from ..models import LadderMap, SegmentProfile, SegmentRegistry
from ..prompts import LADDER_MAPPER, SEGMENTATOR, SEGMENT_ANALYST
from ..taxonomy import STEP_GOALS, unit_id

# Категории фактуры, на которых строится анализ ЦА
_AUDIENCE_CATEGORIES = (
    "сегменты_клиентов", "дословные_фразы_клиентов", "возражения", "страхи",
    "боли", "желания_мечты", "customer_journey", "триггеры_покупки",
    "каналы_и_площадки", "эмоции_и_реакции", "сезонность", "цены_и_бюджеты",
)


def _facts_digest(categories: tuple[str, ...] | None = None, limit: int = 200) -> str:
    facts = db.list_facts()
    if categories:
        facts = [f for f in facts if f["category"] in categories]
    facts = facts[:limit]
    return "\n".join(
        f'[{f["id"]}] ({f["category"]}) {f["claim"]} | цитата: «{f["verbatim_quote"]}»'
        for f in facts
    ) or "Банк фактуры пуст."


# --------------------------------------------------------------------------- #
#  2.1 Сегментатор                                                             #
# --------------------------------------------------------------------------- #
def run_segmentator() -> SegmentRegistry:
    seed = db.list_segments()
    seed_block = "\n".join(
        f'{s["id"]} {s["name"]}: {s.get("description") or "(без описания)"}'
        for s in seed
    ) or "Сегменты ещё не заведены — предложи состав сам."

    registry = run_json(
        "audience", SEGMENTATOR,
        f"ТЕКУЩИЙ СПИСОК СЕГМЕНТОВ:\n{seed_block}\n\n"
        f"ФАКТУРА ПРО КЛИЕНТОВ:\n{_facts_digest(_AUDIENCE_CATEGORIES)}\n\n"
        "Подтверди/уточни сегменты и приоритизируй по LTV и сезонности.",
        SegmentRegistry,
    )
    for s in registry.segments:
        db.upsert_segment(s.segment_id, s.name, s.description,
                          ltv_rank=s.ltv_rank, priority=s.priority)
        db.log_decision("marketer", f"Приоритет {s.segment_id}={s.priority}: {s.reasoning}")
    return registry


# --------------------------------------------------------------------------- #
#  2.2 Аналитик сегмента (отдельный экземпляр на сегмент)                      #
# --------------------------------------------------------------------------- #
def analyze_segment(seg_id: str) -> SegmentProfile:
    seg = db.get_segment(seg_id)
    if not seg:
        raise RuntimeError(f"Сегмент {seg_id} не найден.")
    profile = run_json(
        "audience", SEGMENT_ANALYST,
        f"ТВОЙ СЕГМЕНТ: {seg['id']} {seg['name']} — {seg.get('description') or ''}\n\n"
        f"ФАКТУРА:\n{_facts_digest(_AUDIENCE_CATEGORIES)}\n\n"
        "Построй глубокий профиль ИМЕННО этого сегмента.",
        SegmentProfile,
    )
    db.set_segment_profile(seg_id, profile.model_dump())
    return profile


# --------------------------------------------------------------------------- #
#  2.3 Маппер лестницы                                                         #
# --------------------------------------------------------------------------- #
def map_ladder(seg_id: str, steps: list[int] | None = None) -> list[str]:
    """Построить смыслы-мосты и создать каркас единиц редматрицы.

    Возвращает ID созданных единиц.
    """
    seg = db.get_segment(seg_id)
    if not seg:
        raise RuntimeError(f"Сегмент {seg_id} не найден.")
    profile = seg.get("profile")
    if not profile:
        raise RuntimeError(f"У {seg_id} нет профиля — сначала factory audience.")

    steps = steps or list(range(1, 11))
    ladder = run_json(
        "audience", LADDER_MAPPER,
        f"СЕГМЕНТ: {seg['id']} {seg['name']}\n"
        f"ПРОФИЛЬ: {profile}\n\n"
        f"ФАКТУРА (вся):\n{_facts_digest()}\n\n"
        f"Построй мосты для ступеней: {steps}.",
        LadderMap,
    )

    known_fact_ids = {f["id"] for f in db.list_facts()}
    created: list[str] = []
    for rung in ladder.rungs:
        if rung.step not in steps:
            continue
        # ссылки на несуществующие карточки не пропускаем в матрицу
        fact_ids = [f for f in rung.fact_ids if f in known_fact_ids]
        facts_status = "ok" if fact_ids else "needs_dobor"
        uid = unit_id(seg_id, rung.step)
        db.create_unit(
            uid, seg_id, rung.step,
            goal=rung.goal or STEP_GOALS.get(rung.step, ""),
            key_meaning=rung.key_meaning, barrier=rung.barrier,
            fact_ids=fact_ids, facts_status=facts_status,
        )
        if facts_status == "needs_dobor":
            db.add_gap(
                f"Ступень {rung.step} {seg_id}: смысл «{rung.key_meaning}» без фактуры",
                [f"Нужны факты под: {rung.key_meaning}"],
                unit_id=uid,
            )
        created.append(uid)
    return created
