"""Вызов агентов фабрики: роутер моделей + ретраи под free tier.

Каждый агент = task-ключ (роутинг в .env: TASK_ARCHIVIST=anthropic и т.п.,
пусто -> дефолтный провайдер) + системный промпт + Pydantic-схема ответа.
"""

from __future__ import annotations

import time
from typing import TypeVar

from pydantic import BaseModel

from reels import llm

T = TypeVar("T", bound=BaseModel)

# Маркеры перегрузки/лимитов, на которых имеет смысл подождать и повторить
_RETRYABLE = ("429", "RESOURCE_EXHAUSTED", "rate limit", "overloaded", "503", "502")
_MAX_TRIES = 5
_BASE_SLEEP = 15  # секунд; free tier Gemini ~10 RPM


def _with_retry(fn, *args, **kwargs):
    last: Exception | None = None
    for attempt in range(_MAX_TRIES):
        try:
            return fn(*args, **kwargs)
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            if any(t in msg for t in _RETRYABLE) and attempt < _MAX_TRIES - 1:
                time.sleep(_BASE_SLEEP * (attempt + 1))
                last = e
                continue
            raise
    raise last  # pragma: no cover


def run_json(task: str, system: str, user: str, schema: type[T]) -> T:
    """Вызвать агента, получить провалидированный объект схемы."""
    provider = llm.for_task(task)
    return _with_retry(provider.complete_json, system, user, schema)


def run_text(task: str, system: str, user: str) -> str:
    provider = llm.for_task(task)
    return _with_retry(provider.complete_text, system, user)
