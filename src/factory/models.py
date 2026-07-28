"""Контракты агентов: каждый агент обязан вернуть один из этих объектов.

Валидация — в reels.llm.complete_json (Pydantic, ретрай на кривом JSON).
Описания полей на русском не случайно: schema уходит модели в промпт
и описания работают как инструкции.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


# --------------------------------------------------------------------------- #
#  Этап 1 — ствол                                                              #
# --------------------------------------------------------------------------- #
class InterviewBlock(BaseModel):
    category: str = Field(description="Категория фактуры из списка 37")
    questions: list[str] = Field(description="3-6 вопросов живым языком, без канцелярита")


class InterviewGuide(BaseModel):
    intro: str = Field(description="Как открыть интервью, чтобы эксперт разговорился")
    blocks: list[InterviewBlock]
    closing: list[str] = Field(description="Финальные вопросы-сетки: что забыли спросить")


class FactCardDraft(BaseModel):
    category: str = Field(description="Ровно одна категория из списка 37")
    claim: str = Field(description="Атомарный тезис своими словами, 1 предложение, конкретика")
    verbatim_quote: str = Field(description="ДОСЛОВНАЯ цитата из транскрипта, без правок")
    timecode: str = Field(default="", description="Таймкод/маркер позиции, если есть")


class FactCardBatch(BaseModel):
    cards: list[FactCardDraft]


class StyleProfile(BaseModel):
    lexicon: list[str] = Field(description="Характерные слова и выражения эксперта")
    syntax: str = Field(description="Как эксперт строит фразы: длина, ритм, инверсии")
    signature_moves: list[str] = Field(description="Фирменные конструкции и приёмы речи")
    never_says: list[str] = Field(description="Чего эксперт никогда не скажет")
    tone: str = Field(description="Общий тон: 2-3 предложения")
    blacklist: list[str] = Field(description="ИИ-клише, запрещённые в текстах под этого эксперта")


class GapItem(BaseModel):
    category: str
    missing: str = Field(description="Какой фактуры не хватает и для чего")
    questions: list[str] = Field(description="Конкретные вопросы для доинтервью")


class GapReport(BaseModel):
    gaps: list[GapItem]
    coverage_comment: str = Field(description="Общая оценка покрытия фактурой")


# --------------------------------------------------------------------------- #
#  Этап 2 — ЦА                                                                 #
# --------------------------------------------------------------------------- #
class SegmentRegistryItem(BaseModel):
    segment_id: str = Field(description="C1..C5")
    name: str
    description: str
    ltv_rank: int = Field(description="1 = самый высокий LTV")
    priority: int = Field(description="1 = первым в работу")
    reasoning: str = Field(description="Почему такой приоритет — из фактуры, не из общих слов")


class SegmentRegistry(BaseModel):
    segments: list[SegmentRegistryItem]


class SegmentProfile(BaseModel):
    jtbd: list[str] = Field(description="Jobs-to-be-done, из фактуры")
    pains: list[str] = Field(description="Боли ДОСЛОВНЫМИ формулировками из карточек [F-###]")
    fears: list[str] = Field(description="Страхи, каждый с [F-###] или тегом [ГИПОТЕЗА]")
    objections: list[str] = Field(description="Возражения дословно, с [F-###] или [ГИПОТЕЗА]")
    channels: list[str] = Field(description="Где живёт сегмент")
    triggers: list[str] = Field(description="Что запускает решение")
    situations: list[str] = Field(description="Ситуативки — сырьё для углов и хуков")


class LadderRung(BaseModel):
    step: int = Field(description="Ступень 1..10")
    key_meaning: str = Field(description="Смысл-мост со ступени k на k+1, привязан к факту")
    barrier: str = Field(description="Что мешает человеку шагнуть выше")
    goal: str = Field(description="Цель единицы: охват|подписка|прогрев|лид|дожим_и_LTV")
    fact_ids: list[str] = Field(description="Карточки [F-###], на которых строится смысл")


class LadderMap(BaseModel):
    rungs: list[LadderRung]


# --------------------------------------------------------------------------- #
#  Этап 3 — стратегия                                                          #
# --------------------------------------------------------------------------- #
class UnitBrief(BaseModel):
    goal: str = Field(description="Цель единицы от Маркетолога")
    key_meaning: str
    barrier: str
    must_use_fact_ids: list[str] = Field(description="Обязательные карточки")
    format: str = Field(description="Формат от Продюсера: reels_45_70 | razbor_ekrana | long_post | carousel | post_offer")
    rubric: str = Field(description="Рубрика")
    hook_policy: str = Field(description="Требования Продюсера к хуку")
    cta: str = Field(description="Куда ведём по цели ступени")
    marketer_note: str = Field(description="Комментарий Маркетолога")
    producer_note: str = Field(description="Комментарий Продюсера")


# --------------------------------------------------------------------------- #
#  Ветка A — Shorts                                                            #
# --------------------------------------------------------------------------- #
class Angle(BaseModel):
    title: str = Field(description="Формула 'не X, а Y' или парадокс")
    fact_id: str = Field(description="Карточка, на которой построен угол")
    why_works: str = Field(description="Почему остановит именно этот сегмент на этой ступени")


class AngleSet(BaseModel):
    angles: list[Angle] = Field(min_length=1, description="3-5 углов")
    recommended: int = Field(description="Индекс лучшего угла (0-based)")


class Hook(BaseModel):
    text: str = Field(description="Первые 3 секунды, дословно как произнести")
    pattern: str = Field(description="Паттерн: провокационная_цифра | инсайдер | документ_на_экране | обратный_отсчёт | персональный_фильтр | парадокс")
    fact_id: str = Field(description="Конкретика хука взята из этой карточки")


class HookSet(BaseModel):
    all_variants: list[Hook] = Field(min_length=1, description="10 вариантов")
    finalists: list[int] = Field(description="Индексы 3 финалистов (0-based)")


class Scene(BaseModel):
    timecode: str = Field(description="Например '0:00-0:03'")
    voice: str = Field(description="Реплика/закадр. Фактические утверждения помечены [F-###]")
    visual: str = Field(description="Что в кадре: b-roll, действие, реквизит")
    title_text: str = Field(default="", description="Плашка на экране, если есть")


class ShortsScript(BaseModel):
    scenes: list[Scene]
    props: list[str] = Field(description="Список реквизита")
    cta: str = Field(description="CTA по цели ступени, помечен фактами если есть")
    dobor_needed: list[str] = Field(
        default_factory=list,
        description="Теги [ДОБОР]: чего не хватило — вместо примерной цифры",
    )


# --------------------------------------------------------------------------- #
#  Ветка B — тексты                                                            #
# --------------------------------------------------------------------------- #
class ChainPost(BaseModel):
    unit_id: str
    channel: str = Field(description="tg | vk | max")
    role: str = Field(description="Роль поста в серии: открытие | развитие | пруф | оффер | дожим")
    day_offset: int = Field(description="День от старта серии")


class ChainMap(BaseModel):
    chain_name: str
    posts: list[ChainPost]
    logic: str = Field(description="Как серия двигает по ступеням")


class PostDraft(BaseModel):
    hook_line: str = Field(description="Первая строка = аналог видео-хука")
    body: str = Field(description="Текст поста. Фактические утверждения помечены [F-###]")
    cta: str
    dobor_needed: list[str] = Field(default_factory=list)


class Adaptation(BaseModel):
    kind: str = Field(description="post | carousel | announce")
    channel: str
    body: str = Field(description="Перекомпоновка БЕЗ новых фактов, теги [F-###] сохранены")


class AdaptationSet(BaseModel):
    items: list[Adaptation]


# --------------------------------------------------------------------------- #
#  QA-контур                                                                   #
# --------------------------------------------------------------------------- #
class ClaimVerdict(BaseModel):
    sentence: str = Field(description="Проверяемое предложение из черновика")
    tagged_fact_id: str = Field(default="", description="Какой [F-###] был проставлен")
    verdict: str = Field(description="green | yellow | red")
    correct_fact_id: str = Field(default="", description="Если yellow — правильная карточка")
    reason: str = Field(description="Почему такой вердикт, коротко")


class FactcheckReport(BaseModel):
    verdicts: list[ClaimVerdict]
    untagged_factual: list[str] = Field(
        description="Предложения с фактическими утверждениями БЕЗ тега — автоматом red"
    )


class VoiceEditResult(BaseModel):
    edited_text: str = Field(description="Текст после правки голоса. Теги [F-###], цифры и факты НЕ тронуты")
    changes: list[str] = Field(description="Что именно поправлено")
    slop_removed: list[str] = Field(description="Какие ИИ-клише убраны")


class CritiqueReport(BaseModel):
    score: float = Field(description="1-10: остановит ли скролл, понятно ли, есть ли причина досмотреть, ведёт ли CTA дальше")
    stops_scroll: bool
    clear_without_context: bool
    reason_to_finish: bool
    cta_moves_up: bool
    diagnosis: str = Field(description="НЕ 'переделай', а точный диагноз: какой элемент в какую боль не попадает")
    fix_hints: list[str] = Field(description="Конкретные направления правки")


# --------------------------------------------------------------------------- #
#  Метрики                                                                     #
# --------------------------------------------------------------------------- #
class MetricsInsight(BaseModel):
    what_works: list[str] = Field(description="Какие ступени/рубрики/паттерны работают, с числами")
    what_fails: list[str]
    marketer_actions: list[str] = Field(description="Правки пропорций для Маркетолога")
    producer_actions: list[str] = Field(description="Правки банка паттернов для Продюсера")
