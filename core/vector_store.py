"""
Vector storage for RAG.

Every meeting gets its own Chroma collection, named from a required
`meeting_id` — no shared/default collection, to prevent cross-user data
leakage in RAG answers.

CHANGED: split_transcript_into_chunks() is now a standalone function (not
inlined in build_vector_store) so rag_engine.py can build a BM25 keyword
retriever over the EXACT SAME chunks used for vector search — hybrid
retrieval requires both indexes to agree on what a "chunk" is.
"""

from langchain_chroma import Chroma
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_core.documents import Document
from chromadb.config import Settings as ChromaSettings

from core.config import settings

EMBEDDING_MODEL = "all-MiniLM-L6-v2"
CHUNK_SIZE = 2000
CHUNK_OVERLAP = 300

_CHROMA_CLIENT_SETTINGS = ChromaSettings(anonymized_telemetry=False)

_embeddings = None


def get_embeddings() -> HuggingFaceEmbeddings:
    global _embeddings
    if _embeddings is None:
        _embeddings = HuggingFaceEmbeddings(
            model_name=EMBEDDING_MODEL,
            model_kwargs={"device": "cpu"},
        )
    return _embeddings


def _collection_name(meeting_id: str) -> str:
    safe_id = "".join(c for c in meeting_id if c.isalnum() or c in ("-", "_"))
    if not safe_id:
        raise ValueError("meeting_id must contain at least one alphanumeric character.")
    return f"meeting_{safe_id}"


def split_transcript_into_chunks(transcript: str) -> list[str]:
    """Single source of truth for chunking — used by both the vector index
    and the BM25 keyword index so hybrid retrieval operates over identical
    text spans."""
    splitter = RecursiveCharacterTextSplitter(chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP)
    return splitter.split_text(transcript)


def build_vector_store(transcript: str, meeting_id: str) -> Chroma:
    if not meeting_id:
        raise ValueError("build_vector_store requires a meeting_id (no shared collection allowed).")

    print(f"Building vector store for meeting {meeting_id}")
    chunks = split_transcript_into_chunks(transcript)

    docs = [
        Document(page_content=chunk, metadata={"chunk_index": i, "meeting_id": meeting_id})
        for i, chunk in enumerate(chunks)
    ]

    vector_store = Chroma.from_documents(
        documents=docs,
        embedding=get_embeddings(),
        collection_name=_collection_name(meeting_id),
        persist_directory=settings.vector_db_dir,
        client_settings=_CHROMA_CLIENT_SETTINGS,
    )
    return vector_store


def load_vector_store(meeting_id: str) -> Chroma:
    if not meeting_id:
        raise ValueError("load_vector_store requires a meeting_id.")

    return Chroma(
        collection_name=_collection_name(meeting_id),
        embedding_function=get_embeddings(),
        persist_directory=settings.vector_db_dir,
        client_settings=_CHROMA_CLIENT_SETTINGS,
    )


def get_retriever(vector_store: Chroma, k: int = 10):
    return vector_store.as_retriever(search_type="similarity", search_kwargs={"k": k})


def delete_meeting_vectors(meeting_id: str) -> None:
    if not meeting_id:
        raise ValueError("delete_meeting_vectors requires a meeting_id.")
    try:
        vector_store = load_vector_store(meeting_id)
        vector_store.delete_collection()
        print(f"Deleted vector collection for meeting {meeting_id}")
    except Exception as e:
        print(f"Could not delete vector collection for {meeting_id} (may not exist): {e}")