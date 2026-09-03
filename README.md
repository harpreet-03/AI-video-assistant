# AI-video-assistant

Repository for the AI video assistant project.

## Input and transcription

The app accepts local video/audio files and browser recordings only. All recordings use Groq cloud transcription for fast English and Hinglish processing; no local transcription model is loaded.

For 24/7 hosting, Docker and the persistent-storage requirements are documented in [DEPLOYMENT.md](DEPLOYMENT.md). The production roadmap is in [PRODUCTION_PLAN.md](PRODUCTION_PLAN.md).
