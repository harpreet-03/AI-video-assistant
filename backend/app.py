"""
FastAPI backend for the Debrief frontend.

Wraps the existing core/features.py logic — no business logic lives here,
this is a thin HTTP layer. Processing (ingestion + transcription) runs on
a background thread per meeting so the client can poll status instead of
holding a request open for several minutes.

Run from the project root (so `core` and `utils` resolve as packages):
    uvicorn backend.app:app --reload --port 8000
"""

import os
import shutil
import threading
import uuid

from fastapi import FastAPI, HTTPException, UploadFile, File, Form
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from core.config import settings, validate_for_pipeline, ConfigError
from core.meetings import create_meeting, get_meeting
from core import features
from main import process_meeting

app = FastAPI(title="Debrief API")

# Vite's default dev server ports — add your deployed frontend origin here
# once this moves off localhost.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class CreateMeetingRequest(BaseModel):
    source: str
    language: str = "english"


class AskRequest(BaseModel):
    question: str


def _meeting_response(meeting) -> dict:
    return {
        "id": meeting.id,
        "status": meeting.status,
        "title": meeting.title,
        "source": meeting.source,
        "language": meeting.language,
        "error": meeting.error,
        "transcript_preview": (meeting.transcript or "")[:500],
    }


def _require_ready_meeting(meeting_id: str):
    meeting = get_meeting(meeting_id)
    if not meeting:
        raise HTTPException(status_code=404, detail="Meeting not found.")
    if meeting.status == "failed":
        raise HTTPException(status_code=422, detail=meeting.error or "Processing failed.")
    if meeting.status != "ready":
        raise HTTPException(status_code=409, detail=f"Meeting is not ready yet (status: {meeting.status}).")
    return meeting


@app.post("/api/meetings")
def create_meeting_endpoint(req: CreateMeetingRequest):
    try:
        validate_for_pipeline(req.language)
    except ConfigError as e:
        raise HTTPException(status_code=400, detail=str(e))

    if not req.source.strip():
        raise HTTPException(status_code=400, detail="Source (URL or file path) is required.")

    meeting = create_meeting(source=req.source.strip(), language=req.language)

    # Fire-and-forget background thread. Good enough for single-server,
    # moderate-traffic use — swap for Celery/RQ if this needs to survive
    # server restarts or scale across multiple workers later.
    thread = threading.Thread(
        target=process_meeting,
        args=(meeting.id, req.source.strip(), req.language),
        daemon=True,
    )
    thread.start()

    return {"meeting_id": meeting.id, "status": meeting.status}


ALLOWED_UPLOAD_EXTENSIONS = {".mp4", ".mp3", ".wav", ".m4a", ".mov", ".webm", ".ogg"}
MAX_UPLOAD_BYTES = 500 * 1024 * 1024  # 500MB — generous for a meeting recording


@app.post("/api/meetings/upload")
async def upload_meeting_endpoint(file: UploadFile = File(...), language: str = Form("english")):
    """
    Real browser file upload for meeting recordings — the text-field
    "local file path" input only ever worked when the browser and backend
    shared a filesystem. This accepts an actual uploaded file, saves it
    server-side, and runs the same pipeline as the URL path.
    """
    try:
        validate_for_pipeline(language)
    except ConfigError as e:
        raise HTTPException(status_code=400, detail=str(e))

    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in ALLOWED_UPLOAD_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(ALLOWED_UPLOAD_EXTENSIONS))}",
        )

    meeting = create_meeting(source=file.filename or "uploaded recording", language=language)
    upload_dir = os.path.join(settings.downloads_dir, meeting.id, "upload")
    os.makedirs(upload_dir, exist_ok=True)
    saved_path = os.path.join(upload_dir, f"original{ext}")

    size = 0
    with open(saved_path, "wb") as out:
        while chunk := await file.read(1024 * 1024):
            size += len(chunk)
            if size > MAX_UPLOAD_BYTES:
                out.close()
                os.remove(saved_path)
                raise HTTPException(status_code=413, detail="File too large (max 500MB).")
            out.write(chunk)

    thread = threading.Thread(
        target=process_meeting,
        args=(meeting.id, saved_path, language),
        daemon=True,
    )
    thread.start()

    return {"meeting_id": meeting.id, "status": meeting.status}


@app.get("/api/meetings/{meeting_id}")
def get_meeting_endpoint(meeting_id: str):
    meeting = get_meeting(meeting_id)
    if not meeting:
        raise HTTPException(status_code=404, detail="Meeting not found.")
    return _meeting_response(meeting)


@app.get("/api/meetings/{meeting_id}/summary")
def summary_endpoint(meeting_id: str):
    _require_ready_meeting(meeting_id)
    return {"summary": features.get_summary(meeting_id)}


@app.get("/api/meetings/{meeting_id}/action-items")
def action_items_endpoint(meeting_id: str):
    _require_ready_meeting(meeting_id)
    return {"action_items": features.get_action_items(meeting_id)}


@app.get("/api/meetings/{meeting_id}/decisions")
def decisions_endpoint(meeting_id: str):
    _require_ready_meeting(meeting_id)
    return {"key_decisions": features.get_key_decisions(meeting_id)}


@app.get("/api/meetings/{meeting_id}/questions")
def questions_endpoint(meeting_id: str):
    _require_ready_meeting(meeting_id)
    return {"open_questions": features.get_open_questions(meeting_id)}


@app.post("/api/meetings/{meeting_id}/ask")
def ask_endpoint(meeting_id: str, req: AskRequest):
    _require_ready_meeting(meeting_id)
    if not req.question.strip():
        raise HTTPException(status_code=400, detail="Question cannot be empty.")
    answer = features.ask(meeting_id, req.question.strip())
    return {"answer": answer}


@app.get("/api/health")
def health():
    return {"status": "ok"}