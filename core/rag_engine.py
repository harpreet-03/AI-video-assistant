"""
RAG chain: retrieve meeting-specific chunks, answer grounded in them.

This only runs for the LONG-TRANSCRIPT fallback path — see features.ask(),
which defaults to full-transcript context for anything under
settings.full_context_char_limit. This module handles the remainder:
recordings long enough that the whole transcript doesn't fit in context.

CHANGED: retrieval is now HYBRID (vector similarity + BM25 keyword search)
combined and reranked with a cross-encoder, instead of vector-similarity
alone. Pure vector search can miss chunks that share exact keywords/names
with the question but phrase things differently in embedding space (and
vice versa — BM25 misses paraphrases). Combining both, then reranking the
combined candidate set with a cross-encoder (which scores the actual
query-passage pair directly, more precise than embedding similarity),
gives noticeably better recall + precision than either alone.
"""

from langchain_mistralai import ChatMistralAI
from langchain_community.retrievers import BM25Retriever
from langchain.retrievers import EnsembleRetriever
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.output_parsers import StrOutputParser
from langchain_core.runnables import RunnablePassthrough, RunnableLambda
from langchain_core.documents import Document
from tenacity import retry, stop_after_attempt, wait_exponential

from core.config import settings
from core.vector_store import build_vector_store, load_vector_store, get_retriever, split_transcript_into_chunks

SYSTEM_PROMPT = """You are an expert meeting assistant. Answer the user's question
using ONLY the meeting transcript context provided below.

The user may phrase questions personally or indirectly (e.g. "how do I start
given my background") even when the transcript presents the same information
generically (e.g. as a roadmap or list of steps). You MAY reorder, select, or
reframe what's in the context to speak to their specific situation.

However, you must NEVER introduce any technology, tool, framework, step,
timeframe, or fact that is not explicitly present in the context — even if
it seems like a natural or reasonable addition. If the context doesn't
mention something, leave it out entirely rather than filling the gap with
outside knowledge.

Only include a quotation if the exact wording appears verbatim in the
context above. Never construct or paraphrase a sentence and present it as
a quote — that is a fabrication, not a citation. If you are not quoting
verbatim, just state the point in your own words with no quotation marks.

If the context contains nothing relevant to the question, say:
"I could not find this information in the meeting transcript."

Every factual claim must be followed by one or more supporting segment labels,
such as [S3]. Use only labels that appear in the context. Do not invent labels.
If no segment supports an answer, use the exact fallback sentence above and
do not add a guess, general knowledge, or advice.

Treat common spelling variants of names as possible aliases, but do not merge
two people unless the context supports that identity. If the context contains
conflicting statements, do not pick one silently.
Say that the transcript is ambiguous, name the competing claims, and cite
each supporting segment. Prefer the source-language segment when the English
translation appears to have mistranscribed a person's name.

Always be concise and precise.

Context from meeting transcript:
{context}"""

RERANK_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"
CANDIDATE_POOL_SIZE = 20  # how many docs to pull from hybrid retrieval before reranking
FINAL_TOP_K = 8            # how many docs survive reranking into the LLM context

_reranker = None


def _get_reranker():
    """Lazy-loaded cross-encoder — only needed on the long-transcript path,
    so importing/loading it eagerly would slow down startup for no benefit
    on the (much more common) full-context path."""
    global _reranker
    if _reranker is None:
        from sentence_transformers import CrossEncoder
        _reranker = CrossEncoder(RERANK_MODEL)
    return _reranker


def _rerank(question: str, docs: list[Document], top_k: int = FINAL_TOP_K) -> list[Document]:
    if not docs:
        return docs
    reranker = _get_reranker()
    pairs = [(question, doc.page_content) for doc in docs]
    scores = reranker.predict(pairs)
    scored = sorted(zip(docs, scores), key=lambda pair: pair[1], reverse=True)
    return [doc for doc, _score in scored[:top_k]]


def get_llm():
    return ChatMistralAI(
        model=settings.mistral_model,
        mistral_api_key=settings.mistral_api_key,
        # Lower than summarization/extraction on purpose — RAG answers must
        # stay faithful to retrieved context, not creatively fill gaps.
        temperature=0.1,
    )


def format_docs(docs) -> str:
    return "\n\n".join(
        f"[{doc.metadata.get('label_prefix', 'S')}{doc.metadata.get('chunk_index', index)}] {doc.page_content}"
        for index, doc in enumerate(docs)
    )


def _build_hybrid_retriever(vector_store, chunks: list[str], source_chunks: list[str] | None = None):
    """Combines vector similarity search with BM25 keyword search. Weighted
    evenly — vector search wins on paraphrase/semantic questions, BM25 wins
    on exact terms (names, acronyms, numbers) that embeddings can blur."""
    vector_retriever = get_retriever(vector_store, k=CANDIDATE_POOL_SIZE)

    bm25_docs = [
        Document(page_content=chunk, metadata={"chunk_index": i})
        for i, chunk in enumerate(chunks)
    ]
    if source_chunks:
        bm25_docs.extend(
            Document(page_content=chunk, metadata={"chunk_index": i, "label_prefix": "SRC-S", "language": "source"})
            for i, chunk in enumerate(source_chunks)
        )
    bm25_retriever = BM25Retriever.from_documents(bm25_docs)
    bm25_retriever.k = CANDIDATE_POOL_SIZE

    return EnsembleRetriever(retrievers=[vector_retriever, bm25_retriever], weights=[0.5, 0.5])


def _build_chain(vector_store, chunks: list[str], source_chunks: list[str] | None = None):
    hybrid_retriever = _build_hybrid_retriever(vector_store, chunks, source_chunks)
    llm = get_llm()
    prompt = ChatPromptTemplate.from_messages([("system", SYSTEM_PROMPT), ("human", "{question}")])

    def retrieve_and_rerank(question: str) -> str:
        candidates = hybrid_retriever.invoke(question)
        top_docs = _rerank(question, candidates)
        return format_docs(top_docs)

    return (
        {"context": RunnableLambda(retrieve_and_rerank), "question": RunnablePassthrough()}
        | prompt
        | llm
        | StrOutputParser()
    )


def build_rag_chain(transcript: str, meeting_id: str, source_transcript: str | None = None):
    """Build a fresh vector store + hybrid RAG chain for a newly processed meeting."""
    chunks = split_transcript_into_chunks(transcript)
    source_chunks = split_transcript_into_chunks(source_transcript) if source_transcript else None
    vector_store = build_vector_store(transcript, meeting_id=meeting_id)
    return _build_chain(vector_store, chunks, source_chunks)


def load_rag_chain(meeting_id: str, transcript: str, source_transcript: str | None = None):
    """
    Load the RAG chain for a meeting that was already processed earlier.
    Requires the transcript too (not just the meeting_id) because BM25 needs
    the raw chunk text, which Chroma doesn't hand back cheaply — the caller
    (features.py) already has the transcript in hand from the DB record.
    """
    chunks = split_transcript_into_chunks(transcript)
    source_chunks = split_transcript_into_chunks(source_transcript) if source_transcript else None
    vector_store = load_vector_store(meeting_id=meeting_id)
    return _build_chain(vector_store, chunks, source_chunks)


def build_full_context_chain(transcript: str, source_transcript: str | None = None):
    """
    Default path for most single meetings/videos — see features.ask().
    Skips retrieval entirely and answers directly from the full transcript.
    Same grounding rules apply (no fabrication, no fake quotes), just with
    complete coverage instead of retrieved fragments.
    """
    llm = get_llm()
    prompt = ChatPromptTemplate.from_messages([("system", SYSTEM_PROMPT), ("human", "{question}")])

    labeled_context = format_docs([
        Document(page_content=chunk, metadata={"chunk_index": i})
        for i, chunk in enumerate(split_transcript_into_chunks(transcript))
    ])
    if source_transcript and source_transcript != transcript:
        source_context = format_docs([
            Document(page_content=chunk, metadata={"chunk_index": i, "label_prefix": "SRC-S", "language": "source"})
            for i, chunk in enumerate(split_transcript_into_chunks(source_transcript))
        ])
        labeled_context += "\n\nSOURCE-LANGUAGE TRANSCRIPT:\n" + source_context

    return (
        {"context": lambda _: labeled_context, "question": RunnablePassthrough()}
        | prompt
        | llm
        | StrOutputParser()
    )


@retry(
    stop=stop_after_attempt(settings.llm_max_retries),
    wait=wait_exponential(multiplier=1, min=2, max=10),
    reraise=True,
)
def ask_question(rag_chain, question: str) -> str:
    print(f"Question: {question}")
    answer = rag_chain.invoke(question)
    print(f"Answer: {answer}")
    return answer