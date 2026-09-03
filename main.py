"""
CLI entry point. Now a thin orchestrator over:
  1. Ingestion (creates a Meeting record, isolated work_dir)
  2. Transcription (persisted once)
  3. Independently-callable, cached features (core/features.py)

This is the same shape the web UI calls into — the UI
just wires buttons/toggles to the functions in core/features.py instead of
calling one giant run_pipeline().
"""

import os
import sys

from core.config import settings, validate_for_pipeline, ConfigError
from core.meetings import create_meeting, update_meeting, get_meeting
from core.transcriber import transcribe_all
from core import features
from utils.audio_processor import process_input, cleanup_meeting_files


def process_meeting(meeting_id: str, source: str, language: str, keep_audio: bool = False) -> None:
    """
    Runs ingestion + transcription for an ALREADY-CREATED meeting record.
    Split out from ingest_and_transcribe() so both the CLI and the API
    server (backend/app.py, via a background thread) can reuse it without
    duplicating pipeline logic.
    """
    work_dir = os.path.join(settings.downloads_dir, meeting_id)
    try:
        update_meeting(meeting_id, status="transcribing")
        chunks = process_input(source, work_dir=work_dir)
        source_transcript, english_transcript = transcribe_all(chunks, language=language)
        update_meeting(
            meeting_id,
            transcript=english_transcript,
            source_transcript=source_transcript,
            english_transcript=english_transcript,
            status="ready",
        )
    except Exception as e:
        update_meeting(meeting_id, status="failed", error=str(e))
        raise
    finally:
        if not keep_audio:
            cleanup_meeting_files(work_dir)


def ingest_and_transcribe(source: str, language: str = "english", keep_audio: bool = False) -> str:
    """CLI entry point: validates config, creates the meeting record, then
    runs process_meeting() synchronously. Returns meeting_id."""
    validate_for_pipeline(language)
    meeting = create_meeting(source=source, language=language)
    process_meeting(meeting.id, source, language, keep_audio=keep_audio)
    return meeting.id


if __name__ == "__main__":
    source = input("Enter local video or audio file path: ").strip()
    language = input("Language (english/hinglish): ").strip() or "english"

    try:
        meeting_id = ingest_and_transcribe(source, language)
    except ConfigError as e:
        print(f"\n❌ Configuration error:\n{e}")
        sys.exit(1)
    except Exception as e:
        print(f"\n❌ Processing failed: {e}")
        sys.exit(1)

    meeting = get_meeting(meeting_id)
    print(f"\nTranscript (first 300 chars): {meeting.transcript[:300]}...")

    print("\n" + "=" * 60)
    print(f"📌 Title: {features.get_title(meeting_id)}")
    print(f"\n📋 Summary:\n{features.get_summary(meeting_id)}")
    print(f"\n✅ Action Items:\n{features.get_action_items(meeting_id)}")
    print(f"\n🔑 Key Decisions:\n{features.get_key_decisions(meeting_id)}")
    print(f"\n❓ Open Questions:\n{features.get_open_questions(meeting_id)}")
    print("=" * 60)
    print(f"\n(Meeting ID for later reference: {meeting_id})")

    print("\n💬 Chat with your meeting (type 'exit' to quit)\n")
    while True:
        question = input("You: ").strip()
        if question.lower() in ["exit", "quit", "q"]:
            print("👋 Goodbye!")
            break
        if not question:
            continue
        answer = features.ask(meeting_id, question)
        print(f"\n🤖 Assistant: {answer}\n")