"""Экспорт в xlsx — человеческий вид базы (4 листа, как в редматрице клиента).

Направление одно: БД → xlsx. Таблица — витрина, не хранилище.
"""

from __future__ import annotations

import json
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import db
from .taxonomy import LADDER_STEPS

_HEAD_FILL = PatternFill("solid", fgColor="1F2430")
_HEAD_FONT = Font(bold=True, color="F4A259")
_WRAP = Alignment(wrap_text=True, vertical="top")


def _sheet(wb: Workbook, title: str, headers: list[str],
           rows: list[list], widths: list[int]) -> None:
    ws = wb.create_sheet(title)
    ws.append(headers)
    for c in ws[1]:
        c.fill, c.font = _HEAD_FILL, _HEAD_FONT
    for row in rows:
        ws.append(row)
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment = _WRAP
    ws.freeze_panes = "A2"


def export(path: str | Path = "data/factory_export.xlsx") -> Path:
    wb = Workbook()
    wb.remove(wb.active)

    # --- Фактура ---
    facts = db.list_facts()
    _sheet(
        wb, "Фактура",
        ["ID", "Категория", "Тезис", "Дословная цитата", "Таймкод", "Статус", "Использовано в"],
        [
            [f["id"], f["category"], f["claim"], f["verbatim_quote"],
             f.get("timecode") or "", f["status"],
             ", ".join(db.fact_usage(f["id"])["units"])]
            for f in facts
        ],
        [8, 24, 46, 46, 10, 12, 22],
    )

    # --- Сегменты ЦА ---
    segs = db.list_segments()
    seg_rows = []
    for s in segs:
        profile = json.loads(s["profile_json"]) if s.get("profile_json") else {}
        seg_rows.append([
            s["id"], s["name"], s.get("description") or "",
            s.get("ltv_rank") or "", s.get("priority") or "",
            "; ".join(profile.get("jtbd", [])),
            "; ".join(profile.get("pains", [])[:5]),
            "; ".join(profile.get("channels", [])),
        ])
    _sheet(
        wb, "Сегменты ЦА",
        ["ID", "Сегмент", "Описание", "LTV-ранг", "Приоритет", "JTBD", "Боли", "Каналы"],
        seg_rows,
        [6, 22, 30, 9, 10, 40, 44, 26],
    )

    # --- Ред матрица ---
    units = db.list_units()
    _sheet(
        wb, "Ред матрица",
        ["ID единицы", "Сегмент", "Ступень", "Лестница", "Цель", "Ключевой смысл",
         "Барьер", "Угол", "Хук", "Формат", "Рубрика", "Фактура", "Фактура статус", "Статус"],
        [
            [u["id"], u["segment_id"], u["step"], LADDER_STEPS.get(u["step"], ""),
             u.get("goal") or "", u.get("key_meaning") or "", u.get("barrier") or "",
             u.get("angle") or "", u.get("hook") or "", u.get("format") or "",
             u.get("rubric") or "", ", ".join(u["fact_ids"]),
             u["facts_status"], u["status"]]
            for u in units
        ],
        [12, 8, 8, 28, 10, 36, 28, 28, 32, 14, 16, 18, 13, 12],
    )

    # --- Контент-план ---
    plan_rows = []
    for u in units:
        art = db.latest_artifact(u["id"])
        if not art:
            continue
        q3 = ""
        for entry in reversed(db.qa_history(art["id"])):
            if entry["checker"] == "Q3" and entry["score"] is not None:
                q3 = entry["score"]
                break
        plan_rows.append([
            u["id"], art["branch"], art["kind"], art.get("channel") or "",
            art["version"], art["qa_status"], q3, u["status"],
            art["body"][:300] + ("…" if len(art["body"]) > 300 else ""),
        ])
    _sheet(
        wb, "Контент-план",
        ["ID единицы", "Ветка", "Тип", "Канал", "Версия", "QA", "Q3 скор",
         "Статус", "Превью"],
        plan_rows,
        [12, 6, 10, 8, 8, 9, 9, 12, 70],
    )

    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    return out
