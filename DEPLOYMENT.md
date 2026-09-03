# Deployment

## Recommended first deployment

Use a paid Railway service with a persistent volume. A small always-on container is suitable for early testing and keeps the FastAPI process alive 24/7. Render paid web services are also suitable, but attach persistent storage because this project currently uses SQLite and local Chroma data.

Do not use a free sleeping web service for production transcription. Sleeping causes slow first requests and can interrupt background processing.

## Required environment variables

```env
GROQ_API_KEY=...
MISTRAL_API_KEY=...
GROQ_MAX_CONCURRENT_REQUESTS=1
API_REQUESTS_PER_MINUTE=30
API_REQUESTS_PER_DAY=300
MAX_UPLOAD_MB=500
MAX_AUDIO_MINUTES=180
DATA_DB_PATH=/data/meetings.db
DOWNLOADS_DIR=/data/downloads
VECTOR_DB_DIR=/data/vector_db
```

Keep API keys in the host's secret environment settings. Never commit `.env`.

## Docker

Build and run locally:

```bash
docker build -t video-assistant .
docker run --env-file .env -p 8000:8000 -v video-assistant-data:/data video-assistant
```

For a hosted service, mount the persistent volume at `/data` and set the three `/data` paths above. The container installs FFmpeg; the host does not need a separate FFmpeg installation.

## Usage and cost controls

The application currently applies an in-process per-IP limiter:

- 30 API requests per minute per IP
- 300 API requests per day per IP
- 500 MB maximum upload
- 180 minutes maximum recording

These limits protect a single container. They reset when the process restarts and are not shared across replicas. For a real public deployment, put a reverse proxy or API gateway in front of the service and enforce limits in Redis or the gateway itself.

Recommended production controls:

1. Require authentication before accepting uploads or chat requests.
2. Apply quotas by user account, not only IP address.
3. Track transcription minutes and LLM tokens per user in a database.
4. Reject new jobs when a user exceeds their monthly minute/token budget.
5. Put upload files in object storage with lifecycle deletion instead of local disk.
6. Replace daemon threads with a durable Redis-backed worker queue before scaling beyond one instance.
7. Set provider spend alerts and hard billing limits at Groq and Mistral.
8. Add a reverse proxy limit for request body size and HTTPS termination.

## Scaling warning

The current SQLite database, local Chroma directory, and in-process background thread are appropriate for a single always-on instance only. Before running multiple replicas, migrate persistence to managed Postgres/object storage/vector storage and move processing to a durable worker queue. Move the rate limiter to Redis so every replica shares the same quota.
