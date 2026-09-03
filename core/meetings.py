"""
Meeting persistence + per-feature caching.

WHY THIS EXISTS:
The original main.py treats this as one monolithic pipeline — transcribe,
then unconditionally generate summary + action items + decisions + questions
+ RAG chain, every single time, in one function call. That's the wrong shape
for a multipurpose tool where a user uploads once and independently toggles
which outputs they want.

This module gives every processed meeting a persistent record (SQLite —
enough to start; swap for Postgres later if needed) and lets each feature
function check "has this already been generated for this meeting?" before
calling the LLM again. This is also what makes multi-user deployment safe:
every meeting has a UUID that scopes its files (audio_processor.py) and its
vector collection (vector_store.py).
"""

import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from core.config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS meetings (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    language TEXT NOT NULL DEFAULT 'english',
    status TEXT NOT NULL DEFAULT 'pending',   -- pending | transcribing | ready | failed
    title TEXT,
    transcript TEXT,
    source_transcript TEXT,
    english_transcript TEXT,
    summary TEXT,
    action_items TEXT,
    key_decisions TEXT,
    open_questions TEXT,
    error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


@contextmanager
def _conn():
    conn = sqlite3.connect(settings.data_db_path)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute(SCHEMA)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(meetings)")}
        for column, definition in {
            "source_transcript": "TEXT",
            "english_transcript": "TEXT",
        }.items():
            if column not in columns:
                conn.execute(f"ALTER TABLE meetings ADD COLUMN {column} {definition}")
        conn.execute(
            "UPDATE meetings SET source_transcript = transcript, english_transcript = transcript "
            "WHERE source_transcript IS NULL AND transcript IS NOT NULL"
        )
        yield conn
        conn.commit()
    finally:
        conn.close()


@dataclass
class Meeting:
    id: str
    source: str
    language: str = "english"
    status: str = "pending"
    title: Optional[str] = None
    transcript: Optional[str] = None
    source_transcript: Optional[str] = None
    english_transcript: Optional[str] = None
    summary: Optional[str] = None
    action_items: Optional[str] = None
    key_decisions: Optional[str] = None
    open_questions: Optional[str] = None
    error: Optional[str] = None
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "Meeting":
        return cls(**{k: row[k] for k in row.keys()})


def create_meeting(source: str, language: str = "english") -> Meeting:
    meeting = Meeting(id=str(uuid.uuid4()), source=source, language=language)
    with _conn() as conn:
        conn.execute(
            """INSERT INTO meetings (id, source, language, status, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (meeting.id, meeting.source, meeting.language, meeting.status, meeting.created_at, meeting.updated_at),
        )
    return meeting


def get_meeting(meeting_id: str) -> Optional[Meeting]:
    with _conn() as conn:
        row = conn.execute("SELECT * FROM meetings WHERE id = ?", (meeting_id,)).fetchone()
        return Meeting.from_row(row) if row else None


def list_meetings(limit: int = 50) -> list[Meeting]:
    with _conn() as conn:
        rows = conn.execute(
            "SELECT * FROM meetings ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [Meeting.from_row(r) for r in rows]


def update_meeting(meeting_id: str, **fields) -> None:
    if not fields:
        return
    fields["updated_at"] = datetime.now(timezone.utc).isoformat()
    set_clause = ", ".join(f"{k} = ?" for k in fields)
    with _conn() as conn:
        conn.execute(
            f"UPDATE meetings SET {set_clause} WHERE id = ?",
            (*fields.values(), meeting_id),
        )


def delete_meeting(meeting_id: str) -> None:
    with _conn() as conn:
        conn.execute("DELETE FROM meetings WHERE id = ?", (meeting_id,))