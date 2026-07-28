"""CLI: reels <команда>."""

from __future__ import annotations

import typer
from rich.console import Console
from rich.table import Table

from . import db, llm
from .config import settings
from .formats import SEED_FORMATS

app = typer.Typer(add_completion=False, help="Конструктор рилс — управляющий слой.")
console = Console()


@app.command()
def initdb() -> None:
    """Применить схему БД и засеять базовые форматы."""
    db.init_schema()
    for f in SEED_FORMATS:
        db.upsert_format(f["slug"], f["title"], f["description"])
    console.print("[green]OK[/green] схема применена, форматы засеяны.")
    formats()


@app.command()
def formats() -> None:
    """Список форматов."""
    table = Table("id", "slug", "title", "description")
    for f in db.list_formats():
        table.add_row(str(f["id"]), f["slug"], f["title"], f.get("description") or "")
    console.print(table)


@app.command("add-format")
def add_format(slug: str, title: str, description: str = "") -> None:
    """Добавить/обновить формат."""
    fid = db.upsert_format(slug, title, description or None)
    console.print(f"[green]OK[/green] формат '{slug}' -> id={fid}")


@app.command()
def ingest(url: str, format: str = typer.Option(..., "--format", "-f", help="slug формата")) -> None:
    """Разобрать референс по ссылке в базу знаний формата."""
    from .ingest.pipeline import ingest_reference

    with console.status(f"[cyan]Обработка[/cyan] {url} …"):
        res = ingest_reference(url, format)
    console.print(
        f"[green]OK[/green] видео id={res.video_id}: "
        f"{res.n_shots} кадров, {res.n_segments} сегментов сценария "
        f"(breakdown={res.breakdown_id}, script={res.script_id})"
    )


@app.command()
def doctor() -> None:
    """Проверить связность: БД и дефолтный LLM-провайдер."""
    # БД
    try:
        with db.connect() as conn:
            conn.execute("SELECT 1")
        console.print(f"[green]OK[/green] БД: {settings.database_url}")
    except Exception as e:  # noqa: BLE001
        console.print(f"[red]FAIL[/red] БД: {e}")

    # LLM
    try:
        p = llm.get_provider(settings.llm_provider)
        out = p.complete_text("Ты — эхо.", "Скажи слово: пинг")
        console.print(f"[green]OK[/green] LLM [{p.name}/{p.model}]: {out.strip()[:60]}")
    except Exception as e:  # noqa: BLE001
        console.print(f"[red]FAIL[/red] LLM [{settings.llm_provider}]: {e}")


if __name__ == "__main__":
    app()
