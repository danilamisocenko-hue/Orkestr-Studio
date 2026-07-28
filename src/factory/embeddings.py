"""Эмбеддинги для ретрива карточек в факт-чеке (Q1).

Порядок: Gemini embeddings через OpenAI-совместимый эндпоинт (бесплатно) →
лексический фолбэк (Жаккар по словам + триграммам), если ключа нет или
эндпоинт лёг. Фолбэк хуже семантически, но система остаётся рабочей офлайн.
"""

from __future__ import annotations

import math
import re

from reels.config import settings

_client = None
_embed_broken = False  # после первого фейла не долбим эндпоинт на каждый вызов


def _get_client():
    global _client
    if _client is None:
        from openai import OpenAI

        _client = OpenAI(
            base_url=settings.gemini_base_url,
            api_key=settings.gemini_api_key or "not-needed",
        )
    return _client


def embed_texts(texts: list[str]) -> list[list[float]] | None:
    """Вернуть векторы или None (нет ключа / эндпоинт недоступен)."""
    global _embed_broken
    if _embed_broken or not settings.gemini_api_key or not texts:
        return None
    try:
        model = getattr(settings, "gemini_embed_model", "text-embedding-004")
        resp = _get_client().embeddings.create(model=model, input=texts)
        return [d.embedding for d in resp.data]
    except Exception:  # noqa: BLE001 — фолбэк на лексику, факт-чек не падает
        _embed_broken = True
        return None


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


# --------------------------------------------------------------------------- #
#  Лексический фолбэк                                                          #
# --------------------------------------------------------------------------- #
_WORD_RE = re.compile(r"[а-яёa-z0-9]+", re.IGNORECASE)


def _tokens(s: str) -> set[str]:
    words = _WORD_RE.findall(s.lower())
    grams = {w[i:i + 3] for w in words for i in range(max(1, len(w) - 2))}
    return set(words) | grams


def lexical_sim(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def rank_similar(
    query: str,
    candidates: list[dict],
    text_key: str = "claim",
    top_k: int = 3,
    query_vec: list[float] | None = None,
) -> list[dict]:
    """Топ-K кандидатов по близости к запросу — ОДНОЙ метрикой на весь вызов.

    Смешивать косинус (0.5-0.9) и лексику (0.05-0.35) в одной сортировке нельзя:
    карточки без вектора систематически вылетают из top-k. Поэтому если есть
    вектор запроса — досчитываем эмбеддинги кандидатам без них (и кэшируем в БД);
    если эндпоинт недоступен — переходим на лексику для ВСЕХ кандидатов.
    """
    import json as _json

    if query_vec is not None:
        missing = [c for c in candidates if not c.get("embedding")]
        if missing:
            texts = [f'{c.get(text_key, "")} {c.get("verbatim_quote", "")}' for c in missing]
            vecs = embed_texts(texts)
            if vecs:
                from . import db as _db
                for c, v in zip(missing, vecs):
                    c["embedding"] = _json.dumps(v)
                    if c.get("id"):
                        try:
                            _db.set_fact_embedding(c["id"], v)
                        except Exception:  # noqa: BLE001 — кэш не критичен
                            pass
            else:
                query_vec = None  # эндпоинт лёг — лексика для всех, метрика едина

    scored = []
    for c in candidates:
        emb = c.get("embedding")
        if query_vec is not None and emb:
            vec = _json.loads(emb) if isinstance(emb, str) else emb
            sim = cosine(query_vec, vec)
        else:
            sim = lexical_sim(query, f'{c.get(text_key, "")} {c.get("verbatim_quote", "")}')
        scored.append({**c, "_sim": sim})
    scored.sort(key=lambda x: x["_sim"], reverse=True)
    return scored[:top_k]
