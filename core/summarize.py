"""
Summarization + title generation (map-reduce over long transcripts).

CHANGED FROM ORIGINAL: uses shared config (core.config.settings) instead of
its own os.getenv() calls, and retries LLM calls on transient failures.
The map-reduce chunking logic itself was already correct — kept as-is.
"""

from langchain_mistralai import ChatMistralAI
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.output_parsers import StrOutputParser
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_core.runnables import RunnablePassthrough, RunnableLambda
from tenacity import retry, stop_after_attempt, wait_exponential

from core.config import settings


def get_llm():
    return ChatMistralAI(
        model=settings.mistral_model,
        mistral_api_key=settings.mistral_api_key,
        temperature=0.3,
    )


def split_transcript(transcript: str) -> list:
    text_splitter = RecursiveCharacterTextSplitter(chunk_size=3000, chunk_overlap=200)
    return text_splitter.split_text(transcript)


@retry(stop=stop_after_attempt(settings.llm_max_retries), wait=wait_exponential(multiplier=1, min=2, max=10))
def _invoke(chain, payload):
    return chain.invoke(payload)


def summarize(transcript: str) -> str:
    llm = get_llm()

    map_prompt = ChatPromptTemplate.from_messages(
        [("system", "Summarize this portion of a meeting transcript concisely in English."), ("human", "{text}")]
    )
    map_chain = map_prompt | llm | StrOutputParser()

    chunks = split_transcript(transcript)
    chunk_summaries = [_invoke(map_chain, {"text": chunk}) for chunk in chunks]

    if len(chunk_summaries) == 1:
        combined = chunk_summaries[0]
    else:
        combined = "\n\n".join(chunk_summaries)

    combined_prompt = ChatPromptTemplate.from_messages(
        [
            (
                "system",
                "You are an expert meeting summarizer. Combine these partial summaries "
                "into one final professional meeting summary in English and bullet points.",
            ),
            ("human", "{text}"),
        ]
    )
    combined_chain = (
        RunnablePassthrough() | RunnableLambda(lambda x: {"text": x}) | combined_prompt | llm | StrOutputParser()
    )

    return _invoke(combined_chain, combined)


def generate_title(transcript: str) -> str:
    llm = get_llm()

    title_chain = (
        RunnablePassthrough()
        | RunnableLambda(lambda x: {"text": x})
        | ChatPromptTemplate.from_messages(
            [
                (
                    "system",
                    "Based on the meeting transcript, generate a short professional meeting title "
                    "(max 8 words). Only return the title, nothing else.",
                ),
                ("human", "{text}"),
            ]
        )
        | llm
        | StrOutputParser()
    )

    return _invoke(title_chain, transcript[:2000])