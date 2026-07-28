"""Конфигурация из .env / окружения."""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # --- Роутинг LLM ---
    # Дефолтный провайдер: gemini | anthropic | openrouter | ollama
    llm_provider: str = "gemini"
    # Пер-шаговые оверрайды (пусто -> llm_provider).
    task_research: str = ""
    task_factcheck: str = ""
    task_script: str = ""
    task_director: str = ""
    task_cleanup: str = ""
    task_breakdown: str = ""
    # Шаги контент-фабрики (пакет factory); пусто -> llm_provider
    task_archivist: str = ""
    task_voice: str = ""
    task_audience: str = ""
    task_strategy: str = ""
    task_angles: str = ""
    task_hooks: str = ""
    task_copy: str = ""
    task_qa: str = ""
    task_critic: str = ""

    # --- Провайдеры ---
    # Gemini (free tier из Google AI Studio, OpenAI-совместимый эндпоинт)
    gemini_api_key: str = ""
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    gemini_model: str = "gemini-flash-latest"

    # Anthropic (нативный, pay-as-you-go)
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-opus-4-8"

    # OpenRouter (агрегатор: DeepSeek, Qwen и пр.)
    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_model: str = "deepseek/deepseek-chat"

    # Локальный Ollama / vLLM
    ollama_base_url: str = "http://localhost:11434/v1"
    ollama_model: str = "qwen3:14b"

    # --- Хранилище ---
    # На старте SQLite (файл на D:). Postgres подключается сменой URL + extra [pg].
    database_url: str = "sqlite:///D:/reels-constructor/data/reels.db"
    # БД контент-фабрики (банк фактуры, редматрица, артефакты, QA)
    factory_database_url: str = "sqlite:///D:/reels-constructor/data/factory.db"
    # Telegram-бот фабрики (бесплатный токен из @BotFather)
    factory_bot_token: str = ""
    # Whitelist user id через запятую (пусто = открыт всем, с предупреждением)
    factory_bot_allowlist: str = ""
    # Эмбеддинги для факт-чека Q1 (Gemini, бесплатно; фолбэк — лексика)
    gemini_embed_model: str = "text-embedding-004"

    # --- Транскрибация (faster-whisper) ---
    whisper_model: str = "large-v3"
    whisper_device: str = "auto"
    whisper_compute_type: str = "auto"
    # Куда качать модель whisper (НЕ на C: — там нет места)
    whisper_download_root: str = "D:/reels-constructor/data/models"

    # --- Эмбеддинги ---
    embeddings: str = "none"  # none | local
    embeddings_model: str = "intfloat/multilingual-e5-large"

    def task_routing(self) -> dict[str, str]:
        return {
            "research": self.task_research,
            "factcheck": self.task_factcheck,
            "script": self.task_script,
            "director": self.task_director,
            "cleanup": self.task_cleanup,
            "breakdown": self.task_breakdown,
            "archivist": self.task_archivist,
            "voice": self.task_voice,
            "audience": self.task_audience,
            "strategy": self.task_strategy,
            "angles": self.task_angles,
            "hooks": self.task_hooks,
            "copy": self.task_copy,
            "qa": self.task_qa,
            "critic": self.task_critic,
        }


settings = Settings()
