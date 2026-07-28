"""Telegram-бот — фронтенд к контент-фабрике.

Один бот (один бесплатный токен из @BotFather). Гоняет этапы фабрики прямо
из чата, с inline-гейтами ✅/✏️/🔁. Тяжёлые LLM-вызовы уводятся в поток
(asyncio.to_thread), чтобы не блокировать event loop.

Запуск:   factory bot     (нужен FACTORY_BOT_TOKEN в .env)
Доступ:   FACTORY_BOT_ALLOWLIST=<id,id> — только эти user id (пусто = открыт,
          с предупреждением в логе).
"""

from __future__ import annotations

import asyncio
import functools
import logging

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Update,
)
from telegram.constants import ChatAction
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from reels.config import settings

from . import db, orchestrator
from .export_xlsx import export as export_xlsx

log = logging.getLogger("factory.bot")

TG_LIMIT = 4000  # запас под лимит Telegram 4096


# --------------------------------------------------------------------------- #
#  Доступ                                                                      #
# --------------------------------------------------------------------------- #
def _allowlist() -> set[int]:
    raw = getattr(settings, "factory_bot_allowlist", "") or ""
    return {int(x) for x in raw.replace(" ", "").split(",") if x}


def guard(fn):
    """Пропустить только whitelisted user id (или всех, если список пуст)."""
    @functools.wraps(fn)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        allow = _allowlist()
        uid = update.effective_user.id if update.effective_user else None
        if allow and uid not in allow:
            if update.effective_message:
                await update.effective_message.reply_text(
                    f"Нет доступа. Твой id: {uid}. Добавь его в FACTORY_BOT_ALLOWLIST."
                )
            return
        return await fn(update, context)
    return wrapper


async def _send_long(msg, text: str) -> None:
    """Разбить длинный текст на куски под лимит Telegram."""
    for i in range(0, len(text), TG_LIMIT):
        await msg.reply_text(text[i:i + TG_LIMIT])


def _gate_kb(uid: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Утвердить", callback_data=f"gate:ok:{uid}"),
        InlineKeyboardButton("✏️ Править", callback_data=f"gate:edit:{uid}"),
        InlineKeyboardButton("🔁 Переделать", callback_data=f"gate:redo:{uid}"),
    ]])


# --------------------------------------------------------------------------- #
#  Команды                                                                     #
# --------------------------------------------------------------------------- #
HELP = (
    "🏭 *Контент-фабрика*\n\n"
    "1. Пришли *транскрипт интервью* эксперта (текстом или .txt-файлом).\n"
    "2. /stem — разобрать на банк фактуры + снять голос.\n"
    "3. /audience — сегменты ЦА и их профили.\n"
    "4. /map C1 — построить единицы редматрицы по сегменту.\n"
    "5. /produce C1-01-01 — собрать контент до гейта (кнопки под ним).\n\n"
    "Ещё: /status /facts /segments /show <id> /export /whoami"
)


@guard
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(HELP, parse_mode="Markdown")


@guard
async def cmd_whoami(update: Update, context: ContextTypes.DEFAULT_TYPE):
    u = update.effective_user
    await update.message.reply_text(f"user id: {u.id}\nchat id: {update.effective_chat.id}")


@guard
async def on_transcript(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Текст или .txt документ = транскрипт интервью."""
    msg = update.message
    if msg.document:
        f = await msg.document.get_file()
        raw = await f.download_as_bytearray()
        text = raw.decode("utf-8", errors="replace")
        title = msg.document.file_name
    else:
        text = msg.text
        title = "интервью из чата"
    if len(text) < 200:
        await msg.reply_text("Похоже на команду, а не транскрипт. /start — что делать.")
        return

    def _save():
        expert = db.get_expert()
        if not expert:
            eid = db.add_expert("Эксперт", "загружен через Telegram")
        else:
            eid = expert["id"]
        return db.add_interview(eid, text, title=title)

    iid = await asyncio.to_thread(_save)
    await msg.reply_text(
        f"✅ Транскрипт #{iid} загружен ({len(text)} символов).\n"
        "Теперь /stem — разберу на банк фактуры."
    )


@guard
async def cmd_stem(update: Update, context: ContextTypes.DEFAULT_TYPE):
    from .pipeline.stem import audit_gaps, extract_facts, profile_voice

    msg = update.message
    if not db.get_interview():
        await msg.reply_text("Нет транскрипта. Пришли интервью текстом или .txt.")
        return
    await msg.chat.send_action(ChatAction.TYPING)
    note = await msg.reply_text("1.2 Архивариус атомизирует транскрипт…")

    def _run():
        expert = db.get_expert()
        ids = extract_facts()
        profile = profile_voice(expert["id"])
        gaps = audit_gaps()
        return len(ids), len(profile.blacklist), len(gaps.gaps)

    try:
        n_facts, n_black, n_gaps = await asyncio.to_thread(_run)
    except Exception as e:  # noqa: BLE001
        await note.edit_text(f"❌ Ошибка на ствол-этапе: {e}")
        return
    await note.edit_text(
        f"✅ Ствол готов:\n• банк фактуры: {n_facts} карточек\n"
        f"• голос эксперта снят ({n_black} клише в чёрном списке)\n"
        f"• пробелов на доинтервью: {n_gaps}\n\nДальше: /audience"
    )


@guard
async def cmd_audience(update: Update, context: ContextTypes.DEFAULT_TYPE):
    from .pipeline.audience import analyze_segment, run_segmentator

    msg = update.message
    targets = [a.strip().upper() for a in context.args] if context.args else []
    await msg.chat.send_action(ChatAction.TYPING)
    note = await msg.reply_text("2.1 Сегментатор приоритизирует…")

    def _run():
        reg = run_segmentator()
        chosen = targets or [sorted(reg.segments, key=lambda s: s.priority)[0].segment_id]
        for sid in chosen:
            analyze_segment(sid)
        return reg.segments, chosen

    try:
        segs, chosen = await asyncio.to_thread(_run)
    except Exception as e:  # noqa: BLE001
        await note.edit_text(f"❌ Ошибка на этапе ЦА: {e}")
        return
    lines = [f"{s.segment_id} · {s.name} (LTV#{s.ltv_rank}, приоритет {s.priority})"
             for s in sorted(segs, key=lambda s: s.priority)]
    await note.edit_text(
        "✅ Сегменты:\n" + "\n".join(lines)
        + f"\n\nПрофиль построен для: {', '.join(chosen)}\nДальше: /map {chosen[0]}"
    )


@guard
async def cmd_map(update: Update, context: ContextTypes.DEFAULT_TYPE):
    from .pipeline.audience import map_ladder

    msg = update.message
    if not context.args:
        await msg.reply_text("Укажи сегмент: /map C1 [ступени: 1,2,3]")
        return
    seg = context.args[0].upper()
    steps = [int(x) for x in context.args[1].split(",")] if len(context.args) > 1 else None
    await msg.chat.send_action(ChatAction.TYPING)
    note = await msg.reply_text(f"2.3 Маппер строит мосты {seg}…")

    try:
        created = await asyncio.to_thread(map_ladder, seg, steps)
    except Exception as e:  # noqa: BLE001
        await note.edit_text(f"❌ {e}")
        return
    await note.edit_text(
        f"✅ Создано единиц: {len(created)}\n" + "\n".join(created)
        + (f"\n\nДальше: /produce {created[0]}" if created else "")
    )


@guard
async def cmd_produce(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    if not context.args:
        await msg.reply_text("Укажи единицу: /produce C1-01-01 [A|B] [канал]")
        return
    uid = context.args[0]
    branch = (context.args[1].upper() if len(context.args) > 1 else "A")
    channel = context.args[2] if len(context.args) > 2 else "tg"
    await _run_to_gate(msg, uid, branch, channel)


async def _run_to_gate(msg, uid: str, branch: str, channel: str):
    await msg.chat.send_action(ChatAction.TYPING)
    note = await msg.reply_text(f"Конвейер гонит {uid} (ветка {branch})…")

    def _run():
        return orchestrator.auto(uid, branch=branch, channel=channel)

    try:
        events = await asyncio.to_thread(_run)
    except Exception as e:  # noqa: BLE001
        await note.edit_text(f"❌ {uid}: {e}")
        return
    await note.edit_text("Этапы:\n" + "\n".join(f"• {e}" for e in events))

    art = db.latest_artifact(uid)
    unit = db.get_unit(uid)
    if art:
        header = f"📄 {uid} · {art['kind']} v{art['version']} · QA: {art['qa_status']}\n\n"
        await _send_long(msg, header + art["body"])
    if unit and unit["status"] == "qa_passed":
        await msg.reply_text("Прошло QA. Твоё решение:", reply_markup=_gate_kb(uid))
    elif unit and unit["status"] == "needs_fix":
        await msg.reply_text(
            f"⚠️ Ушло в доработку (циклов: {unit['fix_cycles']}). "
            f"/produce {uid} — прогнать ещё, или реши вручную кнопками:",
            reply_markup=_gate_kb(uid),
        )


@guard
async def on_gate(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    _, action, uid = q.data.split(":", 2)

    if action == "ok":
        await asyncio.to_thread(orchestrator.approve, uid, "утверждено в Telegram")
        await q.edit_message_text(f"✅ {uid} утверждён — в очередь на постинг.")
    elif action == "redo":
        await asyncio.to_thread(orchestrator.reject, uid, "переделать (кнопка)")
        await q.edit_message_text(f"🔁 {uid} — перезапускаю конвейер…")
        await _run_to_gate(q.message, uid, "A", "tg")
    elif action == "edit":
        context.user_data["awaiting_edit"] = uid
        await q.edit_message_text(
            f"✏️ Пришли правку одним сообщением — переделаю {uid} с учётом."
        )


@guard
async def on_edit_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Ответ на «✏️ Править» — текст-правка становится диагнозом для перегенерации."""
    uid = context.user_data.pop("awaiting_edit", None)
    if not uid:
        # не режим правки — трактуем как транскрипт
        return await on_transcript(update, context)
    reason = update.message.text
    await asyncio.to_thread(orchestrator.reject, uid, reason)
    await _run_to_gate(update.message, uid, "A", "tg")


@guard
async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    units = await asyncio.to_thread(db.list_units)
    if not units:
        await update.message.reply_text("Единиц нет. Пройди /stem → /audience → /map.")
        return
    lines = [f"{u['id']} · ст.{u['step']} · {u['goal']} · {u['status']}" for u in units]
    await _send_long(update.message, "Редматрица:\n" + "\n".join(lines))


@guard
async def cmd_facts(update: Update, context: ContextTypes.DEFAULT_TYPE):
    facts = await asyncio.to_thread(db.list_facts)
    lines = [f"{f['id']} ({f['category']}) {f['claim'][:80]}" for f in facts[:40]]
    await _send_long(update.message, f"Банк фактуры ({len(facts)}):\n" + "\n".join(lines))


@guard
async def cmd_segments(update: Update, context: ContextTypes.DEFAULT_TYPE):
    segs = await asyncio.to_thread(db.list_segments)
    lines = [f"{s['id']} · {s['name']} (LTV#{s.get('ltv_rank')})" for s in segs]
    await update.message.reply_text("Сегменты:\n" + "\n".join(lines) if lines
                                    else "Сегментов нет — /audience.")


@guard
async def cmd_show(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Укажи единицу: /show C1-01-01")
        return
    uid = context.args[0]
    art = await asyncio.to_thread(db.latest_artifact, uid)
    if not art:
        await update.message.reply_text(f"У {uid} нет артефактов.")
        return
    await _send_long(update.message,
                     f"{uid} · {art['kind']} v{art['version']}\n\n{art['body']}")


@guard
async def cmd_export(update: Update, context: ContextTypes.DEFAULT_TYPE):
    path = await asyncio.to_thread(export_xlsx, "data/factory_export.xlsx")
    with open(path, "rb") as fh:
        await update.message.reply_document(fh, filename="factory.xlsx")


# --------------------------------------------------------------------------- #
#  Запуск                                                                      #
# --------------------------------------------------------------------------- #
def build_app() -> Application:
    token = getattr(settings, "factory_bot_token", "") or ""
    if not token:
        raise RuntimeError(
            "Нет FACTORY_BOT_TOKEN в .env. Получи бесплатный токен в @BotFather "
            "(/newbot, 2 минуты) и впиши FACTORY_BOT_TOKEN=... в .env."
        )
    if not _allowlist():
        log.warning("FACTORY_BOT_ALLOWLIST пуст — бот открыт всем. "
                    "Узнай свой id через /whoami и впиши его.")

    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_start))
    app.add_handler(CommandHandler("whoami", cmd_whoami))
    app.add_handler(CommandHandler("stem", cmd_stem))
    app.add_handler(CommandHandler("audience", cmd_audience))
    app.add_handler(CommandHandler("map", cmd_map))
    app.add_handler(CommandHandler("produce", cmd_produce))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("facts", cmd_facts))
    app.add_handler(CommandHandler("segments", cmd_segments))
    app.add_handler(CommandHandler("show", cmd_show))
    app.add_handler(CommandHandler("export", cmd_export))
    app.add_handler(CallbackQueryHandler(on_gate, pattern=r"^gate:"))
    app.add_handler(MessageHandler(filters.Document.TEXT, on_transcript))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_edit_text))
    return app


def run() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )
    app = build_app()
    log.info("Бот запущен. Ctrl+C для остановки.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)
