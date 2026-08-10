"""
Action items / key decisions / open questions extraction.

CHANGED FROM ORIGINAL:
- Added chunking (map-reduce) for long transcripts. The original passed the
  FULL raw transcript into a single prompt with no chunking — for a 1hr+
  meeting this risks silent truncation or hitting Mistral's context limit.
  This now splits, extracts per-chunk, and merges — same pattern already
  used correctly in summarize.py.
- Added retry with backoff around LLM calls (transient API errors/rate limits
  no longer kill the whole extraction).
"""

from langchain_mistralai import ChatMistralAI
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.output_parsers import StrOutputParser
from langchain_text_splitters import RecursiveCharacterTextSplitter
from tenacity import retry, stop_after_attempt, wait_exponential

from core.config import settings

CHUNK_SIZE = 4000
CHUNK_OVERLAP = 200


def get_llm():
    return ChatMistralAI(
        model=settings.mistral_model,
        mistral_api_key=settings.mistral_api_key,
        temperature=0.2,
    )


def _split(transcript: str) -> list[str]:
    splitter = RecursiveCharacterTextSplitter(chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP)
    return splitter.split_text(transcript)


@retry(stop=stop_after_attempt(settings.llm_max_retries), wait=wait_exponential(multiplier=1, min=2, max=10))
def _invoke_chain(chain, text: str) -> str:
    return chain.invoke({"text": text})


def _extract_with_mapreduce(transcript: str, per_chunk_system_prompt: str, merge_system_prompt: str) -> str:
    llm = get_llm()
    chunks = _split(transcript)

    per_chunk_prompt = ChatPromptTemplate.from_messages(
        [("system", per_chunk_system_prompt), ("human", "{text}")]
    )
    per_chunk_chain = per_chunk_prompt | llm | StrOutputParser()

    # Single chunk (most meetings) — skip the merge step entirely.
    if len(chunks) == 1:
        return _invoke_chain(per_chunk_chain, chunks[0])

    partial_results = [_invoke_chain(per_chunk_chain, chunk) for chunk in chunks]
    combined = "\n\n".join(partial_results)

    merge_prompt = ChatPromptTemplate.from_messages(
        [("system", merge_system_prompt), ("human", "{text}")]
    )
    merge_chain = merge_prompt | llm | StrOutputParser()
    return _invoke_chain(merge_chain, combined)


def extract_action_items(transcript: str) -> str:
    return _extract_with_mapreduce(
        transcript,
        per_chunk_system_prompt=(
            "You are analyzing a transcript that may be a meeting (multiple speakers, "
            "assigned tasks) OR a solo video/tutorial (one speaker giving recommendations "
            "to an audience). From this portion, extract actionable items:\n"
            "- If it's a meeting: tasks assigned to specific people, with owner and deadline.\n"
            "- If it's a solo video/tutorial: concrete recommended actions or steps the "
            "audience/viewer should take, with 'Owner' as 'Viewer/Audience' and deadline "
            "'Not specified' unless a timeframe is actually mentioned.\n\n"
            "Format as a numbered list: Task description / Owner / Deadline. "
            "If none found in this portion, say 'None in this portion.'"
        ),
        merge_system_prompt=(
            "You are merging partial actionable-item lists from different portions of the "
            "same transcript into one final deduplicated numbered list. Keep the same "
            "Task/Owner/Deadline format. If nothing was found anywhere, say "
            "'No action items found.'"
        ),
    )


def extract_key_decisions(transcript: str) -> str:
    return _extract_with_mapreduce(
        transcript,
        per_chunk_system_prompt=(
            "You are analyzing a transcript that may be a meeting (decisions made by "
            "participants) OR a solo video/tutorial (strong recommendations, best-practice "
            "claims, or 'you should do X, not Y' statements from the speaker). From this "
            "portion, extract the key decisions or firm recommendations. Format as a "
            "numbered list. If none found in this portion, say 'None in this portion.'"
        ),
        merge_system_prompt=(
            "Merge these partial decision/recommendation lists into one final deduplicated "
            "numbered list. If nothing was found anywhere, say 'No key decisions found.'"
        ),
    )


def extract_questions(transcript: str) -> str:
    return _extract_with_mapreduce(
        transcript,
        per_chunk_system_prompt=(
            "From this portion of a meeting transcript, extract all unresolved questions "
            "or topics needing follow-up. Format as a numbered list. "
            "If none found in this portion, say 'None in this portion.'"
        ),
        merge_system_prompt=(
            "Merge these partial open-question lists into one final deduplicated numbered list. "
            "If nothing was found anywhere, say 'No open questions found.'"
        ),
    )