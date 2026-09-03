"""
FastAPI backend for Video Assistant.

Start with:
    uvicorn backend.app:app --reload --port 8000

From the project root (Video-assistant/).
"""

import os
import sys
import threading
import uuid
import time
from collections import defaultdict, deque
from typing import Optional, List

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

# Ensure project root is importable
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.config import settings, validate_for_pipeline, ConfigError, SUPPORTED_LANGUAGES
from core.meetings import (
    create_meeting,
    get_meeting,
    list_meetings,
    delete_meeting as _delete_meeting,
)
from core import features
from main import process_meeting

app = FastAPI(title="Video Assistant API", version="1.0.0")
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FRONTEND_DIR = os.path.join(BASE_DIR, "frontend")


class UsageLimiter:
    def __init__(self):
        self._lock = threading.Lock()
        self._requests = defaultdict(deque)
        self._daily = defaultdict(int)
        self._day = time.strftime("%Y-%m-%d")

    def check(self, client_id: str) -> tuple[bool, int]:
        now = time.time()
        with self._lock:
            current_day = time.strftime("%Y-%m-%d")
            if current_day != self._day:
                self._daily.clear()
                self._day = current_day
            bucket = self._requests[client_id]
            while bucket and bucket[0] <= now - 60:
                bucket.popleft()
            if len(bucket) >= settings.api_requests_per_minute:
                return False, 60
            if self._daily[client_id] >= settings.api_requests_per_day:
                return False, 86400
            bucket.append(now)
            self._daily[client_id] += 1
            return True, 0


usage_limiter = UsageLimiter()


@app.middleware("http")
async def enforce_usage_limits(request, call_next):
    limited_method = request.method in {"POST", "PATCH", "DELETE"}
    if limited_method and request.url.path.startswith("/api/") and request.url.path != "/api/health":
        client_id = request.client.host if request.client else "unknown"
        allowed, retry_after = usage_limiter.check(client_id)
        if not allowed:
            return JSONResponse(
                status_code=429,
                content={"detail": "Usage limit reached. Try again later."},
                headers={"Retry-After": str(retry_after)},
            )
    return await call_next(request)

# CORS — allow file:// (origin="null") and any localhost origin
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Startup ──────────────────────────────────────────────────────────────────

@app.on_event("startup")
async def startup():
    os.makedirs(settings.downloads_dir, exist_ok=True)
    os.makedirs(settings.vector_db_dir, exist_ok=True)


# ── Static page routes ───────────────────────────────────────────────────────

@app.get("/")
def root():
    return FileResponse(os.path.join(FRONTEND_DIR, "index.html"))

@app.get("/app")
def app_page():
    return FileResponse(os.path.join(FRONTEND_DIR, "app.html"))

@app.get("/styles.css")
def styles_css():
    return FileResponse(os.path.join(FRONTEND_DIR, "styles.css"))

@app.get("/app.css")
def app_css():
    return FileResponse(os.path.join(FRONTEND_DIR, "app.css"))

@app.get("/main.js")
def main_js():
    return FileResponse(os.path.join(FRONTEND_DIR, "main.js"))

@app.get("/app.js")
def app_js():
    return FileResponse(os.path.join(FRONTEND_DIR, "app.js"))

@app.get("/assets/{filename:path}")
def assets(filename: str):
    path = os.path.join(FRONTEND_DIR, "assets", filename)
    if os.path.exists(path):
        return FileResponse(path)
    raise HTTPException(404, "Asset not found")

@app.get("/fonts/{filename:path}")
def fonts(filename: str):
    path = os.path.join(FRONTEND_DIR, "fonts", filename)
    if os.path.exists(path):
        return FileResponse(path)
    raise HTTPException(404, "Font not found")


# ── Models ───────────────────────────────────────────────────────────────────

class FeatureRequest(BaseModel):
    types: List[str]

class AskRequest(BaseModel):
    question: str

class RenameRequest(BaseModel):
    title: str


# ── Helpers ──────────────────────────────────────────────────────────────────

def _meeting_dict(m) -> dict:
    return {
        "id": m.id,
        "source": m.source,
        "status": m.status,
        "language": m.language,
        "title": m.title,
        "transcript": m.transcript,
        "source_transcript": m.source_transcript,
        "english_transcript": m.english_transcript,
        "summary": m.summary,
        "action_items": m.action_items,
        "key_decisions": m.key_decisions,
        "open_questions": m.open_questions,
        "error": m.error,
        "created_at": m.created_at,
        "updated_at": m.updated_at,
    }


# ── API routes ───────────────────────────────────────────────────────────────

@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.post("/api/meetings")
async def create_meeting_endpoint(
    source: Optional[str] = Form(None),
    language: str = Form("english"),
    file: Optional[UploadFile] = File(None),
):
    """
    Create a new meeting from a YouTube URL or an uploaded file.
    Processing starts in a background thread.
    Poll GET /api/meetings/{id} to track status.
    """
    language = language.strip().lower()
    if language not in SUPPORTED_LANGUAGES:
        raise HTTPException(400, f"Unsupported language. Choose one of: {', '.join(sorted(SUPPORTED_LANGUAGES))}.")

    if file and file.filename:
        uploads_dir = os.path.join(BASE_DIR, settings.downloads_dir)
        os.makedirs(uploads_dir, exist_ok=True)
        safe_name = f"{uuid.uuid4().hex[:8]}_{os.path.basename(file.filename)}"
        file_path = os.path.join(uploads_dir, safe_name)
        max_bytes = settings.max_upload_mb * 1024 * 1024
        bytes_written = 0
        with open(file_path, "wb") as f_out:
            while chunk := file.file.read(1024 * 1024):
                bytes_written += len(chunk)
                if bytes_written > max_bytes:
                    os.remove(file_path)
                    raise HTTPException(413, f"File is larger than the {settings.max_upload_mb} MB limit.")
                f_out.write(chunk)
        source = file_path

    if not source or not source.strip():
        raise HTTPException(400, "Upload a local video or audio recording.")
    if source.strip().startswith(("http://", "https://")):
        raise HTTPException(400, "YouTube links are not supported. Upload a local recording instead.")

    try:
        validate_for_pipeline(language)
    except ConfigError as e:
        raise HTTPException(400, str(e))

    meeting = create_meeting(source=source.strip(), language=language)
    _source = source.strip()

    def _run():
        try:
            process_meeting(meeting.id, _source, language, keep_audio=False)
        except Exception:
            pass  # error already written to DB by process_meeting()

    threading.Thread(target=_run, daemon=True).start()
    return {"id": meeting.id, "status": "pending"}


@app.get("/api/meetings")
def list_meetings_endpoint():
    meetings = list_meetings(limit=50)
    return [
        {
            "id": m.id,
            "source": m.source,
            "status": m.status,
            "title": m.title,
            "language": m.language,
            "created_at": m.created_at,
        }
        for m in meetings
    ]


@app.get("/api/meetings/{meeting_id}")
def get_meeting_endpoint(meeting_id: str):
    m = get_meeting(meeting_id)
    if not m:
        raise HTTPException(404, "Meeting not found")
    return _meeting_dict(m)


@app.post("/api/meetings/{meeting_id}/features")
def generate_features(meeting_id: str, request: FeatureRequest):
    """
    Generate (or return cached) AI features for a ready meeting.
    Synchronous — LLM calls block until complete; subsequent calls
    are instant because results are cached in SQLite.
    """
    m = get_meeting(meeting_id)
    if not m:
        raise HTTPException(404, "Meeting not found")
    if m.status != "ready":
        raise HTTPException(400, f"Meeting is not ready yet (status: {m.status})")

    result = {}
    for t in request.types:
        try:
            if t == "title":
                result["title"] = features.get_title(meeting_id)
            elif t == "summary":
                result["summary"] = features.get_summary(meeting_id)
            elif t == "action_items":
                result["action_items"] = features.get_action_items(meeting_id)
            elif t == "key_decisions":
                result["key_decisions"] = features.get_key_decisions(meeting_id)
            elif t == "open_questions":
                result["open_questions"] = features.get_open_questions(meeting_id)
        except Exception as e:
            result[t] = f"[Error generating {t}: {e}]"

    return result


@app.post("/api/meetings/{meeting_id}/ask")
def ask_question(meeting_id: str, request: AskRequest):
    m = get_meeting(meeting_id)
    if not m:
        raise HTTPException(404, "Meeting not found")
    if m.status != "ready":
        raise HTTPException(400, "Meeting is not ready yet")
    if not request.question.strip():
        raise HTTPException(400, "Question cannot be empty")
    try:
        answer = features.ask(meeting_id, request.question.strip())
        return {"answer": answer}
    except Exception as e:
        raise HTTPException(500, f"Error: {e}")


@app.delete("/api/meetings/{meeting_id}")
def delete_meeting_endpoint(meeting_id: str):
    m = get_meeting(meeting_id)
    if not m:
        raise HTTPException(404, "Meeting not found")
    _delete_meeting(meeting_id)
    return {"status": "deleted"}


@app.patch("/api/meetings/{meeting_id}")
def rename_meeting_endpoint(meeting_id: str, request: RenameRequest):
    m = get_meeting(meeting_id)
    if not m:
        raise HTTPException(404, "Meeting not found")
    title = request.title.strip()
    if not title:
        raise HTTPException(400, "Name cannot be empty")
    if len(title) > 120:
        raise HTTPException(400, "Name must be 120 characters or fewer")
    from core.meetings import update_meeting
    update_meeting(meeting_id, title=title)
    return {"id": meeting_id, "title": title}
