"""CLI: factory <команда>. Полный цикл фабрики из терминала."""

from __future__ import annotations

import json

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from . import db, orchestrator
from .taxonomy import LADDER_STEPS

app = typer.Typer(add_completion=False,
                  help="Контент-фабрика: банк фактуры → редматрица → контент с QA.")
console = Console()


# --------------------------------------------------------------------------- #
#  Инициализация и данные                                                      #
# --------------------------------------------------------------------------- #
@app.command()
def init() -> None:
    """Применить схему БД фабрики."""
    db.init_schema()
    console.print("[green]OK[/green] схема фабрики применена.")


@app.command()
def demo() -> None:
    """Засеять демо: эксперт по поступлению + интервью + 5 сегментов."""
    from .demo_data import seed

    db.init_schema()
    info = seed()
    console.print(f"[green]OK[/green] демо засеяно: эксперт #{info['expert_id']}, "
                  f"интервью #{info['interview_id']}, сегменты {info['segments']}")


@app.command("add-expert")
def add_expert(name: str, brief: str = typer.Option("", "--brief", "-b")) -> None:
    """Добавить эксперта."""
    eid = db.add_expert(name, brief)
    console.print(f"[green]OK[/green] эксперт #{eid}: {name}")


@app.command("add-transcript")
def add_transcript(
    path: str,
    expert_id: int = typer.Option(None, "--expert", "-e"),
    title: str = typer.Option("", "--title", "-t"),
) -> None:
    """Загрузить транскрипт интервью из файла (txt, UTF-8)."""
    from pathlib import Path

    expert = db.get_expert(expert_id)
    if not expert:
        console.print("[red]FAIL[/red] нет эксперта — сначала factory add-expert.")
        raise typer.Exit(1)
    text = Path(path).read_text(encoding="utf-8")
    iid = db.add_interview(expert["id"], text, title=title or Path(path).stem)
    console.print(f"[green]OK[/green] интервью #{iid} ({len(text)} символов) "
                  f"у эксперта {expert['name']}")


# --------------------------------------------------------------------------- #
#  Этап 1 — ствол                                                              #
# --------------------------------------------------------------------------- #
@app.command()
def guide() -> None:
    """1.1 Интервьюер: собрать гайд интервью под 37 категорий."""
    from .pipeline.stem import make_interview_guide

    expert = db.get_expert()
    if not expert:
        console.print("[red]FAIL[/red] нет эксперта.")
        raise typer.Exit(1)
    with console.status("[cyan]Интервьюер-методист собирает гайд…"):
        g = make_interview_guide(expert["brief"] or expert["name"])
    console.print(Panel(g.intro, title="Открытие интервью"))
    for block in g.blocks:
        console.print(f"[bold gold3]{block.category}[/bold gold3]")
        for q in block.questions:
            console.print(f"  • {q}")
    console.print(Panel("\n".join(g.closing), title="Финальные вопросы"))


@app.command()
def stem() -> None:
    """Этап 1 целиком: 1.2 архивариус → 1.3 голос → 1.4 аудит пробелов."""
    from .pipeline.stem import audit_gaps, extract_facts, profile_voice

    expert = db.get_expert()
    with console.status("[cyan]1.2 Архивариус атомизирует транскрипт…") as st:
        new_ids = extract_facts(progress=lambda m: st.update(f"[cyan]1.2 Архивариус: {m}"))
    ids_range = f"{new_ids[0]}…{new_ids[-1]}" if new_ids else "—"
    console.print(f"[green]OK[/green] 1.2: {len(new_ids)} карточек в банке ({ids_range})")

    with console.status("[cyan]1.3 Стайл-профайлер снимает голос…"):
        profile = profile_voice(expert["id"])
    console.print(f"[green]OK[/green] 1.3: стайл-гайд снят, "
                  f"чёрный список: {len(profile.blacklist)} клише")

    with console.status("[cyan]1.4 Аудитор ищет пробелы…"):
        report = audit_gaps()
    console.print(f"[green]OK[/green] 1.4: {len(report.gaps)} пробелов -> gap-лист. "
                  f"{report.coverage_comment}")


@app.command()
def facts(category: str = typer.Option(None, "--category", "-c")) -> None:
    """Показать банк фактуры."""
    table = Table("ID", "Категория", "Тезис", "Статус", "Где использован")
    for f in db.list_facts(category=category):
        usage = db.fact_usage(f["id"])["units"]
        table.add_row(f["id"], f["category"], f["claim"][:70],
                      f["status"], ", ".join(usage))
    console.print(table)


@app.command()
def gaps() -> None:
    """Открытые пробелы фактуры (вопросы на доинтервью)."""
    for g in db.list_gaps():
        console.print(f"[yellow]#{g['id']}[/yellow] {g['missing']}")
        for q in g["questions"]:
            console.print(f"    ? {q}")


# --------------------------------------------------------------------------- #
#  Этап 2 — ЦА                                                                 #
# --------------------------------------------------------------------------- #
@app.command()
def audience(
    segments: str = typer.Option("", "--segments", "-s",
                                 help="Какие сегменты анализировать: C1,C2 (пусто = по приоритету первый)"),
) -> None:
    """Этап 2: 2.1 сегментатор → 2.2 аналитики → профили в базе."""
    from .pipeline.audience import analyze_segment, run_segmentator

    with console.status("[cyan]2.1 Сегментатор приоритизирует…"):
        registry = run_segmentator()
    table = Table("ID", "Сегмент", "LTV-ранг", "Приоритет")
    for s in registry.segments:
        table.add_row(s.segment_id, s.name, str(s.ltv_rank), str(s.priority))
    console.print(table)

    targets = [s.strip() for s in segments.split(",") if s.strip()]
    if not targets:
        first = sorted(registry.segments, key=lambda s: s.priority)[0]
        targets = [first.segment_id]
    for seg_id in targets:
        with console.status(f"[cyan]2.2 Аналитик сегмента {seg_id} копает…"):
            profile = analyze_segment(seg_id)
        console.print(f"[green]OK[/green] {seg_id}: JTBD={len(profile.jtbd)}, "
                      f"болей={len(profile.pains)}, ситуативок={len(profile.situations)}")


@app.command("map")
def map_cmd(
    segment: str = typer.Argument(help="Сегмент, например C1"),
    steps: str = typer.Option("", "--steps", help="Ступени: 1,2,3 (пусто = все 10)"),
) -> None:
    """2.3 Маппер: смыслы-мосты + каркас единиц редматрицы."""
    from .pipeline.audience import map_ladder

    step_list = [int(s) for s in steps.split(",") if s.strip()] or None
    with console.status(f"[cyan]2.3 Маппер строит мосты {segment}…"):
        created = map_ladder(segment, steps=step_list)
    console.print(f"[green]OK[/green] создано единиц: {len(created)}: "
                  f"{', '.join(created)}")


# --------------------------------------------------------------------------- #
#  Этапы 3-5: бриф → генерация → QA (через оркестратор)                        #
# --------------------------------------------------------------------------- #
@app.command()
def brief(unit_id: str) -> None:
    """Этап 3: Маркетолог+Продюсер выдают бриф на единицу."""
    from .pipeline.strategy import make_brief

    with console.status("[cyan]Маркетолог и Продюсер согласуют бриф…"):
        b = make_brief(unit_id)
    console.print(Panel(
        f"Цель: {b.goal}\nФормат: {b.format} | Рубрика: {b.rubric}\n"
        f"Хук-политика: {b.hook_policy}\nCTA: {b.cta}\n"
        f"Обязательная фактура: {', '.join(b.must_use_fact_ids)}\n\n"
        f"[dim]Маркетолог: {b.marketer_note}\nПродюсер: {b.producer_note}[/dim]",
        title=f"Бриф {unit_id}",
    ))


@app.command()
def produce(
    unit_id: str,
    branch: str = typer.Option("A", "--branch", "-b", help="A = Shorts, B = пост"),
    channel: str = typer.Option("tg", "--channel", "-c"),
    auto: bool = typer.Option(False, "--auto", help="Гнать до гейта (бриф→генерация→QA)"),
) -> None:
    """Прогнать единицу по конвейеру (один шаг или до гейта)."""
    if auto:
        with console.status(f"[cyan]Конвейер гонит {unit_id} до гейта…") as st:
            events = []
            for _ in range(12):
                ev = orchestrator.advance(unit_id, branch=branch, channel=channel)
                events.append(ev)
                console.print(f"  → {ev}")
                st.update(f"[cyan]{ev[:70]}")
                if ev.split(":")[0] in ("gate", "escalate", "idle"):
                    break
    else:
        ev = orchestrator.advance(unit_id, branch=branch, channel=channel)
        console.print(f"  → {ev}")
    _show_latest(unit_id)


@app.command()
def qa(unit_id: str) -> None:
    """Этап 5: QA-контур по последнему артефакту единицы."""
    from .pipeline.qa import run_qa

    with console.status("[cyan]Q1 факт-чек → Q2 голос → Q3 критик…"):
        summary = run_qa(unit_id)
    console.print(summary)


@app.command()
def approve(unit_id: str, note: str = typer.Option("", "--note", "-n")) -> None:
    """ГЕЙТ: утвердить (Продюсер — форма, Маркетолог — цель, эксперт — факты)."""
    orchestrator.approve(unit_id, note=note)
    console.print(f"[green]OK[/green] {unit_id} утверждён.")


@app.command()
def reject(unit_id: str, reason: str = typer.Option(..., "--reason", "-r")) -> None:
    """ГЕЙТ: вернуть на доработку с человеческим диагнозом."""
    orchestrator.reject(unit_id, reason)
    console.print(f"[yellow]OK[/yellow] {unit_id} возвращён: {reason}")


@app.command()
def adapt(unit_id: str) -> None:
    """B3: кросс-адаптации из прошедшего QA материала (пост+карусель+анонс)."""
    from .pipeline.branch_b import adapt as _adapt

    with console.status("[cyan]B3 пересобирает форматы…"):
        ids = _adapt(unit_id)
    console.print(f"[green]OK[/green] адаптаций: {len(ids)}")


@app.command()
def chain(segment: str) -> None:
    """B1: собрать цепочку прогрева по сегменту."""
    from .pipeline.branch_b import build_chain

    with console.status(f"[cyan]B1 собирает цепочку {segment}…"):
        c = build_chain(segment)
    console.print(Panel(c.logic, title=f"Цепочка «{c.chain_name}»"))
    table = Table("Единица", "Канал", "Роль", "День")
    for p in c.posts:
        table.add_row(p.unit_id, p.channel, p.role, str(p.day_offset))
    console.print(table)


# --------------------------------------------------------------------------- #
#  Обзор, метрики, экспорт                                                     #
# --------------------------------------------------------------------------- #
def _show_latest(unit_id: str) -> None:
    art = db.latest_artifact(unit_id)
    if art:
        console.print(Panel(
            art["body"][:1500] + ("\n…" if len(art["body"]) > 1500 else ""),
            title=f"{unit_id} · {art['kind']} v{art['version']} · QA: {art['qa_status']}",
        ))


@app.command()
def show(unit_id: str) -> None:
    """Показать последний артефакт единицы."""
    _show_latest(unit_id)


@app.command()
def status() -> None:
    """Редматрица: все единицы и их статусы."""
    table = Table("ID", "Сегмент", "Ступень", "Цель", "Смысл", "Статус", "Fix")
    for u in db.list_units():
        table.add_row(
            u["id"], u["segment_id"], str(u["step"]), u.get("goal") or "",
            (u.get("key_meaning") or "")[:50], u["status"], str(u["fix_cycles"]),
        )
    console.print(table)


@app.command("metrics-add")
def metrics_add(
    unit_id: str,
    channel: str = typer.Option("", "--channel", "-c"),
    reach: int = typer.Option(None, "--reach"),
    growth: int = typer.Option(None, "--growth"),
    leads: int = typer.Option(None, "--leads"),
    er: float = typer.Option(None, "--er"),
    retention: float = typer.Option(None, "--retention"),
) -> None:
    """Занести метрики опубликованной единицы."""
    vals = {k: v for k, v in dict(reach=reach, growth=growth, leads=leads,
                                  er=er, retention=retention).items() if v is not None}
    db.add_metric(unit_id, channel=channel, **vals)
    console.print(f"[green]OK[/green] метрики {unit_id}: {vals}")


@app.command("metrics-report")
def metrics_report() -> None:
    """6.1 Аналитик метрик: что работает, что править."""
    from .pipeline.metrics import report

    with console.status("[cyan]6.1 Аналитик метрик считает…"):
        insight = report()
    console.print(Panel("\n".join(insight.what_works), title="Работает"))
    console.print(Panel("\n".join(insight.what_fails), title="Не работает"))
    console.print(Panel("\n".join(insight.marketer_actions), title="Маркетологу"))
    console.print(Panel("\n".join(insight.producer_actions), title="Продюсеру"))


@app.command()
def export(out: str = typer.Option("data/factory_export.xlsx", "--out", "-o")) -> None:
    """Экспорт БД в xlsx (4 листа: Фактура, Сегменты, Редматрица, Контент-план)."""
    from .export_xlsx import export as _export

    path = _export(out)
    console.print(f"[green]OK[/green] экспорт: {path}")


@app.command()
def usage(fact_id: str) -> None:
    """Провенанс факта: где использован (что протухнет при правке)."""
    u = db.fact_usage(fact_id)
    f = db.get_fact(fact_id)
    if not f:
        console.print(f"[red]FAIL[/red] {fact_id} не найден.")
        raise typer.Exit(1)
    console.print(Panel(
        f"{f['claim']}\n[dim]«{f['verbatim_quote']}»[/dim]\n\n"
        f"Единицы: {', '.join(u['units']) or '—'}\n"
        f"Артефакты: {', '.join(u['artifacts']) or '—'}",
        title=f"{fact_id} ({f['status']})",
    ))


@app.command()
def bot() -> None:
    """Запустить Telegram-бота фабрики (нужен FACTORY_BOT_TOKEN в .env)."""
    from .telegram_bot import run

    console.print("[cyan]Запускаю Telegram-бота фабрики…[/cyan]")
    run()


@app.command()
def doctor() -> None:
    """Связность: БД фабрики, LLM, эмбеддинги."""
    from reels import llm
    from reels.config import settings

    try:
        with db.connect() as conn:
            conn.execute("SELECT 1")
        console.print(f"[green]OK[/green] БД фабрики: "
                      f"{getattr(settings, 'factory_database_url', '?')}")
    except Exception as e:  # noqa: BLE001
        console.print(f"[red]FAIL[/red] БД: {e}")

    try:
        p = llm.get_provider(settings.llm_provider)
        out = p.complete_text("Ты — эхо.", "Скажи слово: пинг")
        console.print(f"[green]OK[/green] LLM [{p.name}/{p.model}]: {out.strip()[:40]}")
    except Exception as e:  # noqa: BLE001
        console.print(f"[red]FAIL[/red] LLM: {e}")

    from .embeddings import embed_texts
    vecs = embed_texts(["проверка"])
    if vecs:
        console.print(f"[green]OK[/green] эмбеддинги: dim={len(vecs[0])}")
    else:
        console.print("[yellow]WARN[/yellow] эмбеддинги недоступны — "
                      "факт-чек работает на лексическом фолбэке")


if __name__ == "__main__":
    app()
