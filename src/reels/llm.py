"""Универсальный LLM-роутер.

Все агенты ходят сюда. Под капотом — провайдеры, говорящие на
OpenAI-совместимом протоколе (Gemini, OpenRouter, DeepInfra, Together,
локальный Ollama/vLLM), плюс нативный Anthropic.

Маршрутизация по задачам (research/factcheck/script/cleanup/breakdown)
настраивается в .env — можно для каждого шага выбрать свой провайдер.
Сейчас по умолчанию всё едет на Gemini free tier.
"""

from __future__ import annotations

import json
import re
from typing import TypeVar

from pydantic import BaseModel

from .config import settings

T = TypeVar("T", bound=BaseModel)

# Шаги пайплайна, у каждого может быть свой провайдер
TASKS = ("research", "factcheck", "script", "cleanup", "breakdown")


# --------------------------------------------------------------------------- #
#  Провайдеры                                                                  #
# --------------------------------------------------------------------------- #
class Provider:
    """Базовый интерфейс провайдера."""

    name: str
    model: str

    def complete_text(self, system: str, user: str) -> str:  # pragma: no cover
        raise NotImplementedError

    def complete_json(self, system: str, user: str, schema: type[T]) -> T:
        """Вернуть распарсенный и провалидированный объект schema."""
        raise NotImplementedError


def _strip_code_fences(s: str) -> str:
    s = s.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", s, re.DOTALL)
    return (m.group(1) if m else s).strip()


class OpenAICompatProvider(Provider):
    """Любой OpenAI-совместимый эндпоинт: Gemini, OpenRouter, DeepInfra, Ollama…"""

    def __init__(self, name: str, base_url: str, api_key: str, model: str):
        from openai import OpenAI

        self.name = name
        self.model = model
        self._client = OpenAI(base_url=base_url, api_key=api_key or "not-needed")

    def complete_text(self, system: str, user: str) -> str:
        resp = self._client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        )
        return resp.choices[0].message.content or ""

    def complete_json(self, system: str, user: str, schema: type[T]) -> T:
        schema_json = json.dumps(schema.model_json_schema(), ensure_ascii=False)
        sys = (
            f"{system}\n\nОтветь СТРОГО валидным JSON по схеме (без markdown, "
            f"без пояснений):\n{schema_json}"
        )
        last_err: Exception | None = None
        for _ in range(2):  # один ретрай на кривой JSON
            resp = self._client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": sys},
                    {"role": "user", "content": user},
                ],
                response_format={"type": "json_object"},
            )
            raw = _strip_code_fences(resp.choices[0].message.content or "")
            try:
                return schema.model_validate_json(raw)
            except Exception as e:  # noqa: BLE001
                last_err = e
                sys = f"{sys}\n\nПрошлый ответ не прошёл валидацию: {e}. Исправь."
        raise ValueError(f"{self.name}: не смог получить валидный JSON: {last_err}")


class AnthropicProvider(Provider):
    """Нативный Claude (structured output через messages.parse)."""

    def __init__(self, name: str, api_key: str, model: str):
        import anthropic

        self.name = name
        self.model = model
        self._client = anthropic.Anthropic(api_key=api_key or None)

    def complete_text(self, system: str, user: str) -> str:
        msg = self._client.messages.create(
            model=self.model,
            max_tokens=8000,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        return "".join(b.text for b in msg.content if b.type == "text")

    def complete_json(self, system: str, user: str, schema: type[T]) -> T:
        resp = self._client.messages.parse(
            model=self.model,
            max_tokens=8000,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_format=schema,
        )
        return resp.parsed_output


# --------------------------------------------------------------------------- #
#  Фабрика и роутер                                                            #
# --------------------------------------------------------------------------- #
_cache: dict[str, Provider] = {}


def _build(name: str) -> Provider:
    name = name.lower()
    if name == "gemini":
        return OpenAICompatProvider(
            "gemini", settings.gemini_base_url, settings.gemini_api_key,
            settings.gemini_model,
        )
    if name == "anthropic":
        return AnthropicProvider(
            "anthropic", settings.anthropic_api_key, settings.anthropic_model
        )
    if name == "openrouter":
        return OpenAICompatProvider(
            "openrouter", settings.openrouter_base_url, settings.openrouter_api_key,
            settings.openrouter_model,
        )
    if name == "ollama":
        return OpenAICompatProvider(
            "ollama", settings.ollama_base_url, "ollama", settings.ollama_model
        )
    raise ValueError(f"Неизвестный провайдер: {name}")


def get_provider(name: str) -> Provider:
    if name not in _cache:
        _cache[name] = _build(name)
    return _cache[name]


def for_task(task: str) -> Provider:
    """Провайдер для конкретного шага пайплайна (или дефолтный)."""
    name = settings.task_routing().get(task) or settings.llm_provider
    return get_provider(name)
