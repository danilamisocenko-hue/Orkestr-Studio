"""Оркестр Studio — нативное десктоп-приложение (pywebview / WebView2).

Окно с вводом ниши и интервью → реально гоняет контент-фабрику (пакет factory)
и показывает готовый сценарий. Конфиг и БД — в %LOCALAPPDATA%\\Orkestr.
Движок импортируется ЛЕНИВО (после того как выставлен ключ и путь к БД).
"""
from __future__ import annotations

import json
import os
import sys
import threading
import traceback
from pathlib import Path

import webview

# --------------------------------------------------------------------------- #
#  Пути приложения                                                             #
# --------------------------------------------------------------------------- #
APP_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Orkestr"
DATA_DIR = APP_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
CONFIG_PATH = APP_DIR / "config.json"

# HTML рядом со скриптом (или во _internal при сборке PyInstaller)
BASE = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
HTML = str(BASE / "studio.html")

_window = None
_factory = {}  # ленивый кэш модулей движка


def load_config() -> dict:
    if CONFIG_PATH.exists():
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def save_config(cfg: dict) -> None:
    CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def _apply_env(cfg: dict) -> None:
    """Выставить окружение движка ДО импорта factory."""
    os.environ["FACTORY_DATABASE_URL"] = "sqlite:///" + (DATA_DIR / "factory.db").as_posix()
    key = (cfg.get("gemini_api_key") or "").strip()
    if key:
        os.environ["GEMINI_API_KEY"] = key


def _load_engine():
    """Лениво импортировать движок (после того как выставлен ключ)."""
    if _factory:
        return _factory
    from factory import db, orchestrator
    from factory.export_xlsx import export as export_xlsx
    from factory.pipeline import audience, stem
    _factory.update(db=db, orchestrator=orchestrator, audience=audience,
                     stem=stem, export_xlsx=export_xlsx)
    return _factory


def emit(event: str, payload=None) -> None:
    """Толкнуть событие в UI."""
    if _window is None:
        return
    data = json.dumps({"event": event, "payload": payload}, ensure_ascii=False)
    try:
        _window.evaluate_js(f"window.__onEvent && window.__onEvent({data})")
    except Exception:
        pass


# --------------------------------------------------------------------------- #
#  API, доступный из JS: window.pywebview.api.*                                #
# --------------------------------------------------------------------------- #
class Api:
    def get_config(self) -> dict:
        cfg = load_config()
        return {"has_key": bool((cfg.get("gemini_api_key") or "").strip()),
                "key_tail": (cfg.get("gemini_api_key") or "")[-4:]}

    def save_key(self, api_key: str) -> dict:
        cfg = load_config()
        cfg["gemini_api_key"] = (api_key or "").strip()
        save_config(cfg)
        _apply_env(cfg)
        # если движок уже загружен — обновить живой конфиг
        try:
            from reels.config import settings
            settings.gemini_api_key = cfg["gemini_api_key"]
        except Exception:
            pass
        return {"ok": True, "has_key": bool(cfg["gemini_api_key"])}

    def pick_transcript(self):
        res = _window.create_file_dialog(
            webview.OPEN_DIALOG, allow_multiple=False,
            file_types=("Текст (*.txt)", "Все файлы (*.*)"))
        if not res:
            return None
        try:
            return Path(res[0]).read_text(encoding="utf-8", errors="ignore")
        except Exception as e:
            return {"error": str(e)}

    def gen_interview(self, name: str, brief: str) -> dict:
        """Синтетическое тест-интервью из брифа (1 вызов LLM)."""
        cfg = load_config()
        if not (cfg.get("gemini_api_key") or "").strip():
            return {"error": "no_key"}
        _apply_env(cfg)
        try:
            from factory.agents import run_text
            sys_p = ("Ты — интервьюер. Сгенерируй РЕАЛИСТИЧНЫЙ транскрипт "
                     "глубинного интервью с экспертом этого бизнеса: живая речь, "
                     "конкретные цифры, боли клиентов, дословные фразы, антикейсы, "
                     "методы. 12-16 реплик, формат «[mm:ss] Роль: текст».")
            usr = f"ЭКСПЕРТ/НИША: {name}. {brief}"
            text = run_text("research", sys_p, usr)
            return {"ok": True, "transcript": text}
        except Exception as e:
            return {"error": str(e)}

    def run(self, name: str, brief: str, transcript: str) -> dict:
        cfg = load_config()
        if not (cfg.get("gemini_api_key") or "").strip():
            return {"error": "no_key"}
        if not (transcript or "").strip():
            return {"error": "no_transcript"}
        _apply_env(cfg)
        threading.Thread(target=self._pipeline, args=(name, brief, transcript),
                         daemon=True).start()
        return {"ok": True, "started": True}

    # ------------------------------------------------------------------ #
    def _pipeline(self, name, brief, transcript):
        try:
            eng = _load_engine()
            db, orch = eng["db"], eng["orchestrator"]
            stem, audience = eng["stem"], eng["audience"]

            emit("progress", {"stage": "старт", "msg": f"Новый бизнес: {name or 'без имени'}"})
            db.init_schema()
            eid = db.add_expert(name or "Эксперт", brief or "")
            db.add_interview(eid, transcript, title="Интервью (Studio)")

            emit("progress", {"stage": "ствол", "msg": "Архивариус атомизирует интервью в факт-карточки…"})
            new_ids = stem.extract_facts()
            emit("progress", {"stage": "ствол", "msg": f"Банк фактуры: {len(new_ids)} карточек", "ok": True})

            emit("progress", {"stage": "голос", "msg": "Снимаю стайл-гайд эксперта…"})
            stem.profile_voice(eid)

            emit("progress", {"stage": "ЦА", "msg": "Сегментатор приоритизирует аудиторию…"})
            reg = audience.run_segmentator()
            seg = sorted(reg.segments, key=lambda s: s.priority)[0]
            emit("progress", {"stage": "ЦА", "msg": f"Приоритет: {seg.segment_id} «{seg.name}»", "ok": True})

            emit("progress", {"stage": "ЦА", "msg": "Аналитик строит профиль сегмента…"})
            audience.analyze_segment(seg.segment_id)

            emit("progress", {"stage": "матрица", "msg": "Маппер строит смысл-мост…"})
            units = audience.map_ladder(seg.segment_id, steps=[3])
            if not units:
                emit("error", {"msg": "Не удалось построить единицу под этот сегмент."})
                return
            uid = units[0]

            emit("progress", {"stage": "сценарий", "msg": f"Генерирую сценарий {uid} (углы → хук → сценарий → QA)…"})
            events = orch.auto(uid, branch="A")
            for ev in events:
                emit("progress", {"stage": "движок", "msg": ev})

            unit = db.get_unit(uid)
            art = db.latest_artifact(uid)
            seg_row = db.get_segment(seg.segment_id)
            facts_n = len(db.list_facts())
            result = {
                "unit_id": uid,
                "status": unit["status"] if unit else "?",
                "segment": {"id": seg.segment_id, "name": seg.name,
                            "description": seg_row.get("description") if seg_row else ""},
                "facts": facts_n,
                "qa": art["qa_status"] if art else "?",
                "script": art["body"] if art else "(сценарий не сгенерирован)",
                "hook": unit.get("hook") if unit else "",
            }
            emit("done", result)
        except Exception as e:
            emit("error", {"msg": str(e), "trace": traceback.format_exc()[-1200:]})

    def export_xlsx(self) -> dict:
        try:
            eng = _load_engine()
            out = str(DATA_DIR / "Оркестр_выгрузка.xlsx")
            path = eng["export_xlsx"](out)
            return {"ok": True, "path": str(path)}
        except Exception as e:
            return {"error": str(e)}


def main():
    global _window
    _apply_env(load_config())
    api = Api()
    _window = webview.create_window(
        "Оркестр Studio — ИИ-студия контента",
        url=HTML, js_api=api,
        width=1180, height=820, min_size=(940, 680),
        background_color="#101116",
    )
    webview.start(debug=False)


if __name__ == "__main__":
    main()
