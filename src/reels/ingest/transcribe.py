"""Скачивание референса (yt-dlp) и транскрибация (faster-whisper)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..config import settings

DATA_AUDIO = Path("data/audio")

_model = None  # ленивый кэш WhisperModel


@dataclass
class Transcript:
    text: str
    duration_sec: float
    title: str | None
    source_url: str | None
    platform: str | None


def _resolve_device() -> tuple[str, str]:
    """(device, compute_type) с учётом auto."""
    device = settings.whisper_device
    compute = settings.whisper_compute_type
    if device == "auto":
        try:
            import torch  # type: ignore

            device = "cuda" if torch.cuda.is_available() else "cpu"
        except Exception:
            device = "cpu"
    if compute == "auto":
        compute = "float16" if device == "cuda" else "int8"
    return device, compute


def _get_model():
    global _model
    if _model is None:
        from faster_whisper import WhisperModel

        device, compute = _resolve_device()
        _model = WhisperModel(
            settings.whisper_model,
            device=device,
            compute_type=compute,
            download_root=settings.whisper_download_root,
        )
    return _model


def download_audio(url: str) -> tuple[Path, dict]:
    """Скачать аудио-дорожку через yt-dlp как есть (без конвертации).

    Конвертацию в mp3 НЕ делаем намеренно: она требует системного ffmpeg.
    faster-whisper декодирует контейнер (m4a/webm/opus) сам через PyAV.
    """
    import yt_dlp

    DATA_AUDIO.mkdir(parents=True, exist_ok=True)
    out_tmpl = str(DATA_AUDIO / "%(id)s.%(ext)s")
    opts = {
        "format": "bestaudio/best",
        "outtmpl": out_tmpl,
        "quiet": True,
        "no_warnings": True,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        rd = info.get("requested_downloads")
        if rd:
            audio_path = Path(rd[0]["filepath"])
        else:
            audio_path = Path(ydl.prepare_filename(info))
    return audio_path, info


def transcribe_file(audio_path: Path) -> str:
    """Транскрибировать локальный аудио-файл (язык определяется автоматически)."""
    model = _get_model()
    segments, _info = model.transcribe(str(audio_path), vad_filter=True)
    return " ".join(seg.text.strip() for seg in segments).strip()


def transcribe_url(url: str) -> Transcript:
    """Скачать референс по ссылке и транскрибировать."""
    audio_path, info = download_audio(url)
    text = transcribe_file(audio_path)
    return Transcript(
        text=text,
        duration_sec=float(info.get("duration") or 0.0),
        title=info.get("title"),
        source_url=url,
        platform=info.get("extractor_key") or info.get("extractor"),
    )
