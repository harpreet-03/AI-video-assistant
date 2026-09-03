"""
Cloud transcription through Groq for local recordings.

WHY GROQ: local CPU Whisper (even faster-whisper) is fundamentally too slow
for a live product — testing showed real transcription runs taking minutes
per video. Groq runs Whisper Large-v3 on dedicated LPU hardware at roughly
220x real-time (a full hour of audio transcribes in ~15 seconds), at $0.04/hr
with a free tier. Its /translations endpoint also translates any language
directly to English in one call, which replaces the separate Sarvam
Hinglish path entirely when Groq is selected — one provider, one API key,
for both languages.

Every recording uses Groq cloud transcription; no local model is loaded.
"""

import os
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from core.config import settings

GROQ_TRANSCRIPTIONS_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
GROQ_TRANSLATIONS_URL = "https://api.groq.com/openai/v1/audio/translations"
# ---------------------------------------------------------------------------
# Groq (primary path)
# ---------------------------------------------------------------------------

@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=6),
    retry=retry_if_exception_type((requests.exceptions.RequestException,)),
    reraise=True,
)
def _call_groq_audio_api(chunk_path: str, url: str, model: str, language_code: str | None = None, prompt: str | None = None) -> str:
    if not settings.groq_api_key:
        raise RuntimeError("GROQ_API_KEY is not set in environment / .env")

    headers = {"Authorization": f"Bearer {settings.groq_api_key}"}

    with open(chunk_path, "rb") as f:
        files = {"file": (os.path.basename(chunk_path), f, "audio/wav")}
        data = {"model": model, "response_format": "json"}
        if language_code:
            data["language"] = language_code
        if prompt:
            data["prompt"] = prompt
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
    English uses transcription. Hinglish uses translation for the English
    working transcript; transcribe_all() also captures a source-language pass.

    Groq errors are surfaced to the meeting so the UI can report a real
    provider failure instead of silently switching to a slow local model.
    """
    try:
        if language.lower() == "hinglish":
            return _call_groq_audio_api(chunk_path, GROQ_TRANSLATIONS_URL, settings.groq_translate_model)
        return _call_groq_audio_api(chunk_path, GROQ_TRANSCRIPTIONS_URL, settings.groq_transcribe_model)
    except requests.exceptions.RequestException as e:
        raise RuntimeError(f"Groq transcription failed after retries: {e}") from e


# ---------------------------------------------------------------------------
# Routing
# ---------------------------------------------------------------------------

def transcribe_chunk(chunk_path: str, language: str = "english") -> str:
    return transcribe_chunk_groq(chunk_path, language)


def transcribe_all(chunks: list, language: str = "english") -> tuple[str, str]:
    """
    Chunks are transcribed concurrently when using Groq (its API is fast
    enough that network round-trips, not compute, become the bottleneck if
    done serially). The local path stays sequential since faster-whisper is
    CPU-bound and concurrent calls would just compete for the same cores.
    """
    print(f"Using Groq cloud transcription for {len(chunks)} chunk(s), running concurrently.")

    source_results = [None] * len(chunks)
    english_results = [None] * len(chunks)

    def _process(index_and_chunk):
        index, chunk = index_and_chunk
        print(f"  -> chunk {index + 1}/{len(chunks)} ...")
        if language.lower() != "hinglish":
            text = transcribe_chunk_groq(chunk, language)
            return index, text, text

        source = _call_groq_audio_api(
            chunk,
            GROQ_TRANSCRIPTIONS_URL,
            settings.groq_transcribe_model,
            language_code="hi",
            prompt=(
                "Transcribe faithfully in Hindi. Preserve proper names exactly when spoken, "
                "especially Jethalal, Iyer or Aiyar, Babita, Bhide, Popatlal, and Taarak Mehta."
            ),
        )
        english = transcribe_chunk_groq(chunk, language)
        return index, source, english

    with ThreadPoolExecutor(max_workers=settings.groq_max_concurrent_requests) as executor:
        futures = [executor.submit(_process, (i, c)) for i, c in enumerate(chunks)]
        for future in as_completed(futures):
            index, source, english = future.result()
            source_results[index] = source
            english_results[index] = english

    print("Transcription complete.")
    return " ".join(source_results).strip(), " ".join(english_results).strip()