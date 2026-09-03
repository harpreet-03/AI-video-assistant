"""
Independent, cached feature functions — this is what makes the tool
multipurpose. Each function: check if this meeting already has this
output cached in the DB -> if yes, return it -> if no, generate, persist,
return. A UI can call any of these independently, in any order, as many
times as the user toggles a switch, without re-paying for LLM calls or
re-processing audio.
"""

from core.meetings import Meeting, get_meeting, update_meeting
from core.summarize import summarize as _summarize, generate_title as _generate_title
from core.extractor import extract_action_items as _extract_action_items
from core.extractor import extract_key_decisions as _extract_key_decisions
from core.extractor import extract_questions as _extract_questions
from core.rag_engine import build_rag_chain, load_rag_chain, ask_question, build_full_context_chain
from core.config import settings


def _require_transcript(meeting: Meeting) -> str:
    if not meeting.transcript:
        raise ValueError(f"Meeting {meeting.id} has no transcript yet — run transcription first.")
    return meeting.transcript


def get_title(meeting_id: str, force: bool = False) -> str:
    meeting = get_meeting(meeting_id)
    if meeting.title and not force:
        return meeting.title
    title = _generate_title(_require_transcript(meeting))
    update_meeting(meeting_id, title=title)
    return title


def get_summary(meeting_id: str, force: bool = False) -> str:
    meeting = get_meeting(meeting_id)
    if meeting.summary and not force:
        return meeting.summary
    summary = _summarize(_require_transcript(meeting))
    update_meeting(meeting_id, summary=summary)
    return summary


def get_action_items(meeting_id: str, force: bool = False) -> str:
    meeting = get_meeting(meeting_id)
    if meeting.action_items and not force:
        return meeting.action_items
    result = _extract_action_items(_require_transcript(meeting))
    update_meeting(meeting_id, action_items=result)
    return result


def get_key_decisions(meeting_id: str, force: bool = False) -> str:
    meeting = get_meeting(meeting_id)
    if meeting.key_decisions and not force:
        return meeting.key_decisions
    result = _extract_key_decisions(_require_transcript(meeting))
    update_meeting(meeting_id, key_decisions=result)
    return result


def get_open_questions(meeting_id: str, force: bool = False) -> str:
    meeting = get_meeting(meeting_id)
    if meeting.open_questions and not force:
        return meeting.open_questions
    result = _extract_questions(_require_transcript(meeting))
    update_meeting(meeting_id, open_questions=result)
    return result


_rag_chain_cache: dict[str, object] = {}  # in-process cache: meeting_id -> chain


def get_rag_chain(meeting_id: str):
    """
    Returns a hybrid RAG chain for this meeting (used only on the long-
    transcript fallback path — see ask()). Builds the vector store on first
    call (or reloads it if this process was restarted), then reuses the
    in-memory chain for subsequent questions in the same process.
    """
    if meeting_id in _rag_chain_cache:
        return _rag_chain_cache[meeting_id]

    meeting = get_meeting(meeting_id)
    transcript = _require_transcript(meeting)

    try:
        chain = load_rag_chain(meeting_id, transcript, meeting.source_transcript)
    except Exception:
        chain = build_rag_chain(transcript, meeting_id, meeting.source_transcript)

    _rag_chain_cache[meeting_id] = chain
    return chain


def ask(meeting_id: str, question: str) -> str:
    """
    Defaults to FULL-TRANSCRIPT context rather than vector chunk retrieval.
    Most single meetings/videos fit comfortably under
    settings.full_context_char_limit — for those, skipping retrieval
    entirely and grounding the answer in the complete transcript is both
    simpler and structurally more reliable than top-k similarity search,
    which can miss relevant content depending on how a question is phrased
    (this was the source of several wrong/incomplete answers in testing).

    Only transcripts LONGER than the limit (genuinely long recordings,
    multi-hour meetings) fall back to vector retrieval, since those don't
    fit in the model's context window at all.
    """
    meeting = get_meeting(meeting_id)
    transcript = _require_transcript(meeting)

    if len(transcript) <= settings.full_context_char_limit:
        chain = _get_full_context_chain(meeting_id, transcript, meeting.source_transcript)
    else:
        chain = get_rag_chain(meeting_id)

    return ask_question(chain, question)


_full_context_chain_cache: dict[str, object] = {}


def _get_full_context_chain(meeting_id: str, transcript: str, source_transcript: str | None = None):
    if meeting_id not in _full_context_chain_cache:
        _full_context_chain_cache[meeting_id] = build_full_context_chain(transcript, source_transcript)
    return _full_context_chain_cache[meeting_id]