# Video Assistant Production Plan

## Product direction

Build a cloud-first video intelligence workflow: ingest YouTube links, uploaded media, or browser recordings; transcribe English and Hinglish quickly; generate useful outputs; and answer questions only from transcript evidence.

## Provider strategy

- Primary transcription: Groq Whisper API for low-latency English transcription and Hinglish-to-English translation.
- Hinglish failover: Sarvam speech-to-text translation API.
- Local emergency fallback: faster-whisper, downloaded and warmed during deployment, with an explicit degraded-mode status. It must never be the only production path for fast responses.
- LLM and extraction: keep Mistral behind a provider interface so the application can switch models without changing the workflow.
- Embeddings and reranking: move from per-process CPU model loading to a managed or warmed worker when traffic grows.

Free-tier and short-term pay-as-you-go providers to evaluate in the current account region: Groq, Google Gemini, OpenRouter, Sarvam AI, AssemblyAI, and Deepgram. Verify current quotas, supported languages, retention, rate limits, and billing before selecting a production provider; free tiers change frequently.

## Implemented in this pass

- Landing page copy now matches the cloud-first architecture and does not claim 100% local processing.
- Working app supports English/Hinglish selection.
- Working app supports browser microphone recording and sends the recording through the existing upload API.
- Browser video remains muted, autoplaying, looping, and without visible controls.
- API rejects unsupported language values at the boundary.
- Groq Hinglish failures can fall back to Sarvam when its key is configured.
- RAG context is labeled with source segments and the answer prompt requires segment evidence or an exact not-found response.

## Next production milestones

1. Replace daemon threads with a durable queue and worker system (Redis + Celery/RQ/Arq), with retries, idempotency, cancellation, and progress events.
2. Add durable object storage for source media, signed upload URLs, retention policies, and cleanup jobs.
3. Add transcription timestamps, speaker diarization, confidence signals, and an editable transcript review step.
4. Add provider health checks, timeout budgets, circuit breakers, quota-aware routing, and explicit degraded-mode errors.
5. Replace SQLite and local Chroma with managed Postgres/vector storage for multi-user deployment.
6. Make RAG retrieval timestamp-aware and score-aware: hybrid candidates, reranking, minimum relevance threshold, deduplication, and citations returned as structured data.
7. Add authentication, authorization per meeting, rate limits, request-size limits, audit logs, secret management, and structured logging.
8. Add tests for ingestion, language routing, provider failures, cleanup, RAG no-answer behavior, API validation, and browser recording.
9. Add CI with formatting, type checks, unit tests, integration tests using mocked providers, and a smoke test against a staging deployment.
10. Measure transcription latency, queue time, cost per hour, retrieval hit rate, citation validity, and answer abstention rate before launch.
