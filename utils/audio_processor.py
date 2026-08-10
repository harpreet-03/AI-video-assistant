"""
Audio ingestion: YouTube download + local file conversion + chunking.

CHANGED FROM ORIGINAL:
- yt-dlp / ffmpeg calls wrapped in try/except with meaningful errors instead
  of raw tracebacks bubbling up to the user.
- YouTube titles are sanitized before being used in file paths — titles with
  "/", "?", ":", emoji, etc. previously could break path construction.
- Added cleanup_meeting_files() — nothing deleted files before; on a live
  server this fills disk within days. Call this after a meeting's outputs
  are safely generated.
- process_input() now takes an optional `work_dir` so each meeting/session
  can be isolated (needed for multi-user safety — see vector_store.py changes).
"""

import os
import re
import shutil

import yt_dlp
from pydub import AudioSegment
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

from core.config import settings, ConfigError, check_ffmpeg_installed

os.makedirs(settings.downloads_dir, exist_ok=True)


def _sanitize_filename(name: str, max_len: int = 80) -> str:
    """Strip characters that break file paths on common filesystems."""
    name = re.sub(r"[^\w\s\-.]", "", name).strip()
    name = re.sub(r"\s+", "_", name)
    return name[:max_len] or "untitled"


def _meeting_dir(work_dir: str | None) -> str:
    d = work_dir or settings.downloads_dir
    os.makedirs(d, exist_ok=True)
    return d


def download_youtube_audio(url: str, work_dir: str | None = None) -> str:
    check_ffmpeg_installed()

    out_dir = _meeting_dir(work_dir)
    ydl_opts = {
        "format": "bestaudio/best",
        "outtmpl": os.path.join(out_dir, "%(id)s.%(ext)s"),  # video ID, not title — avoids all sanitization edge cases
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "wav",
                "preferredquality": "192",
            }
        ],
        "quiet": True,
        "no_warnings": True,
    }

    # YouTube intermittently returns 403/429 on the first attempt for reasons
    # unrelated to the video itself (rate limiting, transient CDN issues) —
    # confirmed in testing where an identical URL failed then succeeded on
    # retry with zero code changes. Retry before concluding it's a real
    # access problem (private/blocked/removed).
    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=2, min=3, max=20),
        retry=retry_if_exception_type(yt_dlp.utils.DownloadError),
        reraise=True,
    )
    def _download():
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            filename = ydl.prepare_filename(info)
            base, _ext = os.path.splitext(filename)
            return base + ".wav"

    try:
        wav_path = _download()
    except yt_dlp.utils.DownloadError as e:
        raise RuntimeError(
            f"Could not download audio from '{url}' after retries. The video may be private, "
            f"age-restricted, region-blocked, or removed. If this keeps happening on videos "
            f"that definitely work in a browser, run `pip install -U yt-dlp` — YouTube changes "
            f"break older yt-dlp versions frequently. Details: {e}"
        ) from e
    except Exception as e:
        raise RuntimeError(f"Unexpected error downloading YouTube audio: {e}") from e

    if not os.path.exists(wav_path):
        raise RuntimeError(
            "yt-dlp reported success but the expected .wav file was not found. "
            "This usually means the ffmpeg postprocessing step failed silently — "
            "check that ffmpeg is installed and on PATH."
        )

    return wav_path


def convert_to_wav(input_path: str, work_dir: str | None = None) -> str:
    """Convert any audio/video file to WAV format using pydub/ffmpeg."""
    check_ffmpeg_installed()

    if not os.path.exists(input_path):
        raise FileNotFoundError(f"Input file not found: {input_path}")

    out_dir = _meeting_dir(work_dir)
    base_name = _sanitize_filename(os.path.splitext(os.path.basename(input_path))[0])
    output_path = os.path.join(out_dir, f"{base_name}_converted.wav")

    try:
        audio = AudioSegment.from_file(input_path)
        audio = audio.set_channels(1).set_frame_rate(16000)  # 16kHz — sweet spot for speech recognition
        audio.export(output_path, format="wav")
    except Exception as e:
        raise RuntimeError(
            f"Could not convert '{input_path}' to WAV. Is the file a valid "
            f"audio/video format, and is ffmpeg installed? Details: {e}"
        ) from e

    return output_path


def chunk_audio(wav_path: str, chunk_minutes: int | None = None) -> list:
    chunk_minutes = chunk_minutes or settings.audio_chunk_minutes

    try:
        audio = AudioSegment.from_wav(wav_path)
    except Exception as e:
        raise RuntimeError(f"Could not read WAV file '{wav_path}': {e}") from e

    chunk_ms = chunk_minutes * 60 * 1000
    chunks = []

    for i, start in enumerate(range(0, len(audio), chunk_ms)):
        chunk = audio[start: start + chunk_ms]
        chunk_path = f"{wav_path}_chunk_{i}.wav"
        chunk.export(chunk_path, format="wav")
        chunks.append(chunk_path)

    if not chunks:
        raise RuntimeError(f"No audio chunks were produced from '{wav_path}' — the file may be empty.")

    return chunks


def process_input(source: str, work_dir: str | None = None) -> list:
    """
    Main entry point. `work_dir`, if given, isolates this meeting's files
    from every other meeting/session — pass a per-meeting UUID directory
    in any multi-user deployment.
    """
    source = source.strip()
    if not source:
        raise ValueError("No source provided (empty URL or file path).")

    if source.startswith("http://") or source.startswith("https://"):
        print("Detected YouTube URL. Downloading audio...")
        wav_path = download_youtube_audio(source, work_dir=work_dir)
    else:
        print("Detected local file. Converting to WAV...")
        wav_path = convert_to_wav(source, work_dir=work_dir)

    print("Chunking audio...")
    chunks = chunk_audio(wav_path, chunk_minutes=settings.audio_chunk_minutes)
    print(f"Audio ready — {len(chunks)} chunk(s) created.")
    return chunks


def cleanup_meeting_files(work_dir: str) -> None:
    """
    Delete a meeting's downloaded/converted/chunked audio files after
    processing is complete. Nothing in the original code ever called
    this — on a live deployment, disk fills up within days without it.
    Only ever pass a meeting-specific work_dir here, never the shared
    downloads root.
    """
    if not work_dir or work_dir == settings.downloads_dir:
        raise ValueError("Refusing to delete the shared downloads root — pass a meeting-specific work_dir.")
    if os.path.isdir(work_dir):
        shutil.rmtree(work_dir, ignore_errors=True)
        print(f"Cleaned up {work_dir}")