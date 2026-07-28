"""6.1 Аналитик метрик — обратная связь Маркетологу и Продюсеру."""

from __future__ import annotations

import json

from .. import db
from ..agents import run_json
from ..models import MetricsInsight
from ..prompts import METRICS_ANALYST


def report() -> MetricsInsight:
    metrics = db.list_metrics()
    if not metrics:
        raise RuntimeError("Метрик нет — сначала factory metrics-add.")

    enriched = []
    for m in metrics:
        unit = db.get_unit(m["unit_id"]) or {}
        enriched.append({
            **{k: v for k, v in m.items() if k != "id"},
            "segment": unit.get("segment_id"),
            "step": unit.get("step"),
            "rubric": unit.get("rubric"),
            "hook": unit.get("hook"),
            "format": unit.get("format"),
        })

    insight = run_json(
        "research", METRICS_ANALYST,
        "МЕТРИКИ ПО ЕДИНИЦАМ:\n" + json.dumps(enriched, ensure_ascii=False, indent=1)
        + "\n\nЧто работает, что нет, что править.",
        MetricsInsight,
    )
    db.log_decision("marketer", "Метрики: " + "; ".join(insight.marketer_actions))
    db.log_decision("producer", "Метрики: " + "; ".join(insight.producer_actions))
    return insight
