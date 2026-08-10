"""
Transcription: Groq (fast, recommended) with local faster-whisper + Sarvam
as a free/offline fallback.

WHY GROQ: local CPU Whisper (even faster-whisper) is fundamentally too slow
for a live product — testing showed real transcription runs taking minutes
per video. Groq runs Whisper Large-v3 on dedicated LPU hardware at roughly
220x real-time (a full hour of audio transcribes in ~15 seconds), at $0.04/hr
with a free tier. Its /translations endpoint also translates any language
directly to English in one call, which replaces the separate Sarvam
Hinglish path entirely when Groq is selected — one provider, one API key,
for both languages.

Set TRANSCRIPTION_PROVIDER=local in .env to fall back to the free local
path (faster-whisper for English, Sarvam for Hinglish) if you don't want
to use Groq.
"""

import os
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from pydub import AudioSegment
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from core.config import settings

GROQ_TRANSCRIPTIONS_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
GROQ_TRANSLATIONS_URL = "https://api.groq.com/openai/v1/audio/translations"
SARVAM_PIECE_SECONDS = 25
SARVAM_STT_TRANSLATE_URL = "https://api.sarvam.ai/speech-to-text-translate"
SARVAM_MAX_CONCURRENT_REQUESTS = int(os.getenv("SARVAM_MAX_CONCURRENT_REQUESTS", "5"))


# ---------------------------------------------------------------------------
# Groq (primary path)
# ---------------------------------------------------------------------------

@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=6),
    retry=retry_if_exception_type((requests.exceptions.RequestException,)),
    reraise=True,
)
def _call_groq_audio_api(chunk_path: str, url: str, model: str) -> str:
    if not settings.groq_api_key:
        raise RuntimeError("GROQ_API_KEY is not set in environment / .env")

    headers = {"Authorization": f"Bearer {settings.groq_api_key}"}

    with open(chunk_path, "rb") as f:
        files = {"file": (os.path.basename(chunk_path), f, "audio/wav")}
        data = {"model": model, "response_format": "json"}
        # (connect_timeout, read_timeout) as a tuple, NOT a single int. A single
        # int applies to both — if a connection hangs mid-handshake (rather than
        # failing outright, which is what was happening here) each retry burns
        # the FULL timeout before giving up. 4 retries x 60s = up to 4 minutes,
        # which matches what was observed. A short connect timeout surfaces a
        # hanging connection almost immediately instead.
        response = requests.post(url, headers=headers, files=files, data=data, timeout=(5, 30))

    if not response.ok:
        print(f"\n[Groq error] status={response.status_code} body={response.text}\n")
        response.raise_for_status()

    return response.json().get("text", "")


def transcribe_chunk_groq(chunk_path: str, language: str) -> str:
    """
    english  -> /audio/transcriptions (Whisper Large-v3 Turbo — fastest, transcribes as-is)
    hinglish -> /audio/translations (Whisper Large-v3 — translates any language to English)
    Turbo does not support the translation endpoint, hence the model split.

    If Groq fails entirely after retries (e.g. a flaky network blocking/
    resetting connections to this specific host), falls back to local
    faster-whisper for English rather than failing the whole meeting.
    There's no local fallback for Hinglish translation without Sarvam
    configured — that still raises if Groq is unreachable.
    """
    try:
        if language.lower() == "hinglish":
            return _call_groq_audio_api(chunk_path, GROQ_TRANSLATIONS_URL, settings.groq_translate_model)
        return _call_groq_audio_api(chunk_path, GROQ_TRANSCRIPTIONS_URL, settings.groq_transcribe_model)
    except requests.exceptions.RequestException as e:
        if language.lower() == "hinglish":
            raise  # no safe local fallback for translation without Sarvam
        print(f"  ⚠️ Groq failed for this chunk after retries ({e}). Falling back to local faster-whisper.")
        return transcribe_chunk_whisper(chunk_path)


# ---------------------------------------------------------------------------
# Local fallback — faster-whisper (English)
# ---------------------------------------------------------------------------

_model = None
_model_lock = threading.Lock()


def load_model():
    from faster_whisper import WhisperModel  # imported lazily — only needed on the local path

    global _model
    if _model is None:
        with _model_lock:
            if _model is None:
                print(
                    f"Loading faster-whisper model: {settings.whisper_model_size} "
                    f"(device={settings.whisper_device}, compute_type={settings.whisper_compute_type}) ..."
                )
                _model = WhisperModel(
                    settings.whisper_model_size,
                    device=settings.whisper_device,
                    compute_type=settings.whisper_compute_type,
                )
                print("faster-whisper model loaded.")
    return _model


def transcribe_chunk_whisper(chunk_path: str) -> str:
    model = load_model()
    segments, _info = model.transcribe(chunk_path, task="transcribe", beam_size=5)
    return " ".join(segment.text.strip() for segment in segments)


# ---------------------------------------------------------------------------
# Local fallback — Sarvam (Hinglish)
# ---------------------------------------------------------------------------

@retry(
    stop=stop_after_attempt(settings.http_max_retries),
    wait=wait_exponential(multiplier=1, min=2, max=15),
    retry=retry_if_exception_type((requests.exceptions.RequestException,)),
    reraise=True,
)
def _send_to_sarvam(piece_path: str) -> str:
    if not settings.sarvam_api_key:
        raise RuntimeError("SARVAM_API_KEY is not set in environment / .env")

    headers = {"api-subscription-key": settings.sarvam_api_key}

    with open(piece_path, "rb") as f:
        files = {"file": (os.path.basename(piece_path), f, "audio/wav")}
        data = {"model": settings.sarvam_model, "with_diarization": "false"}
        response = requests.post(
            SARVAM_STT_TRANSLATE_URL, headers=headers, files=files, data=data, timeout=120
        )

    if not response.ok:
        print(f"\n[Sarvam error] status={response.status_code} body={response.text}\n")
        response.raise_for_status()

    return response.json().get("transcript", "")


def transcribe_chunk_sarvam(chunk_path: str) -> str:
    audio = AudioSegment.from_wav(chunk_path)
    piece_ms = SARVAM_PIECE_SECONDS * 1000

    piece_paths = []
    for i, start in enumerate(range(0, len(audio), piece_ms)):
        piece = audio[start: start + piece_ms]
        piece_path = f"{chunk_path}_sv_{i}.wav"
        piece.export(piece_path, format="wav")
        piece_paths.append(piece_path)

    total_pieces = len(piece_paths)
    results = [None] * total_pieces

    def _process(index_and_path):
        index, path = index_and_path
        try:
            print(f"  -> Sarvam piece {index + 1}/{total_pieces} ...")
            return index, _send_to_sarvam(path)
        except Exception as e:
            print(f"  ⚠️ Sarvam piece {index + 1}/{total_pieces} failed after retries: {e}")
            return index, "[transcription gap — audio piece failed]"
        finally:
            if os.path.exists(path):
                os.remove(path)

    with ThreadPoolExecutor(max_workers=SARVAM_MAX_CONCURRENT_REQUESTS) as executor:
        futures = [executor.submit(_process, (i, p)) for i, p in enumerate(piece_paths)]
        for future in as_completed(futures):
            index, text = future.result()
            results[index] = text

    return " ".join(results).strip()


# ---------------------------------------------------------------------------
# Routing
# ---------------------------------------------------------------------------

def transcribe_chunk(chunk_path: str, language: str = "english") -> str:
    if settings.transcription_provider == "groq":
        return transcribe_chunk_groq(chunk_path, language)
    if language.lower() == "hinglish":
        return transcribe_chunk_sarvam(chunk_path)
    return transcribe_chunk_whisper(chunk_path)


def transcribe_all(chunks: list, language: str = "english") -> str:
    """
    Chunks are transcribed concurrently when using Groq (its API is fast
    enough that network round-trips, not compute, become the bottleneck if
    done serially). The local path stays sequential since faster-whisper is
    CPU-bound and concurrent calls would just compete for the same cores.
    """
    if settings.transcription_provider == "groq":
        engine = "Groq (Whisper Large-v3)"
        print(f"Using {engine} for transcription — {len(chunks)} chunk(s), running concurrently.")

        results = [None] * len(chunks)

        def _process(index_and_chunk):
            index, chunk = index_and_chunk
            print(f"  -> chunk {index + 1}/{len(chunks)} ...")
            return index, transcribe_chunk_groq(chunk, language)

        with ThreadPoolExecutor(max_workers=settings.groq_max_concurrent_requests) as executor:
            futures = [executor.submit(_process, (i, c)) for i, c in enumerate(chunks)]
            for future in as_completed(futures):
                index, text = future.result()
                results[index] = text

        print("Transcription complete.")
        return " ".join(results).strip()

    engine = "Sarvam AI" if language.lower() == "hinglish" else "faster-whisper"
    print(f"Using {engine} for transcription.")

    full_transcript_parts = []
    for i, chunk in enumerate(chunks):
        print(f"Transcribing chunk {i + 1}/{len(chunks)}...")
        text = transcribe_chunk(chunk, language=language)
        full_transcript_parts.append(text)

    print("Transcription complete.")
    return " ".join(full_transcript_parts).strip()