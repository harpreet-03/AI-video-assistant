"""
Centralized configuration + startup validation.

Why this exists: previously, missing API keys (MISTRAL_API_KEY, SARVAM_API_KEY)
were only discovered mid-pipeline — a user could wait minutes for transcription
to finish, only to crash on the summarization step because a key was never set.
This module validates everything up front, before any processing starts.
"""

import os
import sys
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _runtime_path(variable: str, default: str) -> str:
    value = os.getenv(variable, default)
    return value if os.path.isabs(value) else os.path.join(PROJECT_ROOT, value)


@dataclass(frozen=True)
class Settings:
    # LLM
    mistral_api_key: str = os.getenv("MISTRAL_API_KEY", "")
    mistral_model: str = os.getenv("MISTRAL_MODEL", "mistral-small-latest")

    # Cloud-only transcription. Local CPU transcription is intentionally unsupported.
    transcription_provider: str = "groq"

    # Groq — Whisper Large-v3 Turbo runs ~220x real-time (~15s per hour of audio)
    # at $0.04/hr, with a free tier (2,000 req/day). Handles BOTH English
    # transcription and Hinglish->English translation via one API, replacing
    # the local Whisper + Sarvam split entirely when selected.
    groq_api_key: str = os.getenv("GROQ_API_KEY", "")
    groq_transcribe_model: str = os.getenv("GROQ_TRANSCRIBE_MODEL", "whisper-large-v3-turbo")
    groq_translate_model: str = os.getenv("GROQ_TRANSLATE_MODEL", "whisper-large-v3")  # only large-v3 supports /translations
    groq_max_concurrent_requests: int = int(os.getenv("GROQ_MAX_CONCURRENT_REQUESTS", "5"))

    # Storage
    downloads_dir: str = _runtime_path("DOWNLOADS_DIR", "downloads")
    vector_db_dir: str = _runtime_path("VECTOR_DB_DIR", "vector_db")
    data_db_path: str = _runtime_path("DATA_DB_PATH", "meetings.db")

    # Chunking — Groq caps uploads at 25MB per request, so audio is chunked
    # smaller than the old 10-minute default to stay safely under that limit
    # regardless of which provider is active.
    audio_chunk_minutes: int = int(os.getenv("AUDIO_CHUNK_MINUTES", "8"))

    # Retry
    llm_max_retries: int = int(os.getenv("LLM_MAX_RETRIES", "3"))
    http_max_retries: int = int(os.getenv("HTTP_MAX_RETRIES", "4"))

    # RAG — transcripts under this character count use the full transcript.
    full_context_char_limit: int = int(os.getenv("FULL_CONTEXT_CHAR_LIMIT", "60000"))

    # Abuse and cost controls for the single-process deployment.
    api_requests_per_minute: int = int(os.getenv("API_REQUESTS_PER_MINUTE", "30"))
    api_requests_per_day: int = int(os.getenv("API_REQUESTS_PER_DAY", "300"))
    max_upload_mb: int = int(os.getenv("MAX_UPLOAD_MB", "500"))
    max_audio_minutes: int = int(os.getenv("MAX_AUDIO_MINUTES", "180"))


settings = Settings()

SUPPORTED_LANGUAGES = frozenset({"english", "hinglish"})


class ConfigError(Exception):
    """Raised when required configuration is missing at startup."""


def validate_for_pipeline(language: str = "english") -> None:
    """
    Call this BEFORE starting any processing (ingestion/transcription/etc).
    Fails fast with a clear message instead of failing 3 steps into a
    5-minute pipeline run.
    """
    normalized_language = language.strip().lower()
    if normalized_language not in SUPPORTED_LANGUAGES:
        raise ConfigError(
            f"Unsupported language '{language}'. Choose one of: {', '.join(sorted(SUPPORTED_LANGUAGES))}."
        )

    missing = []

    if not settings.mistral_api_key:
        missing.append("MISTRAL_API_KEY (needed for summarization/action items/RAG)")

    if not settings.groq_api_key:
        missing.append("GROQ_API_KEY (needed for cloud transcription)")

    if missing:
        raise ConfigError(
            "Missing required configuration before this can run:\n  - "
            + "\n  - ".join(missing)
            + "\nSet these in your .env file."
        )


def check_ffmpeg_installed() -> None:
    """ffmpeg is a system dependency, not a pip package — check it's actually on PATH."""
    import shutil

    if shutil.which("ffmpeg") is None:
        raise ConfigError(
            "ffmpeg is not installed or not on PATH. "
            "Install it (e.g. `brew install ffmpeg` on macOS, "
            "`apt install ffmpeg` on Linux) before running the pipeline."
        )


if __name__ == "__main__":
    # Quick manual check: `python -m core.config`
    try:
        validate_for_pipeline("english")
        check_ffmpeg_installed()
        print("✅ Config OK for English pipeline.")
    except ConfigError as e:
        print(f"❌ {e}")
        sys.exit(1)