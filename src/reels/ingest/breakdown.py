"""Агент разбора референса: транскрипт → раскадровка + структура сценария.

Это шаг наполнения базы знаний (Блок 3): берём референс по формату,
вытаскиваем (а) последовательность кадров с таймингами и (б) скелет
сценария (хук → сегменты → CTA). Потом это «кормит» матрицу идей.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from .. import llm


# --- Схемы структурированного вывода ------------------------------------- #
class Shot(BaseModel):
    idx: int = Field(description="Порядковый номер кадра, с 1")
    start: float = Field(description="Старт кадра в секундах")
    end: float = Field(description="Конец кадра в секундах")
    visual: str = Field(description="Что в кадре: план, локация, действие в кадре")
    on_screen_text: str = Field(default="", description="Текст-плашка на экране, если есть")
    action: str = Field(default="", description="Монтажная склейка/приём/динамика")


class ScriptSegment(BaseModel):
    role: str = Field(description="Роль сегмента: hook | context | body | proof | cta")
    text: str = Field(description="Реплика/закадровый текст этого сегмента")


class VideoAnalysis(BaseModel):
    shots: list[Shot] = Field(description="Раскадровка по таймингам")
    hook: str = Field(description="Первые 1-2 секунды: чем цепляет")
    segments: list[ScriptSegment] = Field(description="Сценарий по сегментам")
    cta: str = Field(description="Призыв к действию в конце")


_SYSTEM = (
    "Ты — продюсер коротких видео (Reels/Shorts). Тебе дают транскрипт "
    "референсного ролика формата «{format_title}» ({format_desc}). "
    "Разбери его как структуру, по которой можно собрать похожий ролик: "
    "раскадровку с таймингами и скелет сценария. Тайминги оцени по темпу речи, "
    "если их нет явно. Пиши на русском, кратко и по делу."
)


def analyze(transcript: str, format_title: str, format_desc: str) -> VideoAnalysis:
    provider = llm.for_task("breakdown")
    system = _SYSTEM.format(format_title=format_title, format_desc=format_desc or "")
    return provider.complete_json(system, transcript, VideoAnalysis)


def to_script_structure(a: VideoAnalysis) -> dict:
    return {
        "hook": a.hook,
        "segments": [s.model_dump() for s in a.segments],
        "cta": a.cta,
    }


def to_full_text(a: VideoAnalysis) -> str:
    parts = [a.hook, *[s.text for s in a.segments], a.cta]
    return "\n".join(p for p in parts if p)
