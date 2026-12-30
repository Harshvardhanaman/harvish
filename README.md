# Harvish

[![Harvish CI](https://github.com/Harshvardhanaman/harvish/actions/workflows/ci.yml/badge.svg)](https://github.com/Harshvardhanaman/harvish/actions/workflows/ci.yml)

**Harvish** is the personal AI representative and interactive portfolio of **Harshvardhan Aman**.

- **Live App:** https://harvish.onrender.com
- **API Docs (OpenAPI / Swagger):** https://harvish.onrender.com/docs

Harvish answers questions about Harshvardhan's background, engineering work, decision-making approach, and writing style using Retrieval-Augmented Generation (RAG) grounded strictly in synced documents and curated memories—with database-enforced privacy tiers and a real-time 3D voice interface.

## Architecture & Engineering Highlights

- **Hybrid RAG on `pgvector`:** Custom paragraph-aware chunking, 768-dimensional L2-normalized Gemini embeddings (`gemini-embedding-001`), cosine similarity thresholding, and a zero-token fallback when no matching evidence exists.
- **Multi-Tier Gemini Routing:** Runtime speed/reasoning selector routing between `gemini-3.5-flash-lite` (`minimal` thinking) for low-latency chat and voice transcription, and `gemini-helium` (`low` / `high` thinking) for deeper analysis.
- **Database-Enforced 4-Tier Privacy:** Google OAuth (`openid email profile` only) for `OWNER`, HMAC-SHA256 hashed invite codes for `FRIEND`, revocable `HttpOnly` server-side sessions, and SQL `WHERE visibility IN (...)` filtering across `PUBLIC / FRIENDS / PRIVATE / SECRET`.
- **3D Interactive Voice Persona:** 60 FPS Web Canvas 3D neural core driven by Web Audio energy, paired with Gemini multimodal audio transcription (Indian English & Hinglish capable), browser `en-IN` fallback, and male Neural TTS (`edge-tts`).
- **Controlled Memory, Logs & 3-Day Recycle Bin:** Owner-curated `pgvector` memories, role-isolated multi-turn conversations, an unanswered-question gap queue, and a 3-day soft-delete Recycle Bin with Restore and automatic expiry purge.
- **Versioned Persona & Style Profiles:** File-versioned system prompts (`v1.txt`–`v3.txt`) with prompt-injection boundaries plus Thinking and Writing Style profiles supporting `factual`, `thinking`, and `writing` modes.
- **Owner Admin Control Center (`/admin`):** One-click scoped Google Drive sync (`Harvish/` folder only), indexed document table, inline knowledge-gap resolution into live embeddings, profile management, and Friend invite administration.
- **Production Hardening & CI:** Thread-safe sliding-window per-IP rate limiting, strict HTTP security headers (CSP, HSTS, `X-Frame-Options`, `Permissions-Policy`), non-root `Dockerfile`, Render Blueprint (`render.yaml`), and 51 offline automated tests via dependency injection.
- **Portfolio CMS & Owner Studio (`/admin/portfolio`):** Cross-database `portfolio_*` tables for Projects, Media Metadata, Blog Posts, and Journey Milestones with public read-only `/api/v1/portfolio/*` endpoints and 1-click RAG sync into Harvish memory.

## Tech Stack

| Layer | Technologies |
| :--- | :--- |
| **Backend** | Python 3.12+, FastAPI, Uvicorn, Pydantic v2, SQLAlchemy 2, Alembic |
| **Database & Vector Search** | Neon PostgreSQL + `pgvector` |
| **AI & Voice** | `google-genai` (`gemini-3.5-flash-lite`, `gemini-helium`, `gemini-embedding-001`), `edge-tts`, Web Audio API |
| **Frontend** | Jinja2, HTMX, Tailwind CSS, Claymorphism + Glassmorphism responsive UI, HTML5 3D Canvas |
| **Integrations & Security** | Google Drive API v3 (read-only Service Account), Google OAuth 2.0, HMAC-SHA256 tokens, PyPDF |
| **Quality & Deployment** | Pytest (51 tests), Ruff, GitHub Actions CI, Docker, Render |

## Project Structure

```text
harvish/
├── .github/workflows/   # GitHub Actions CI (Ruff + 51 offline Pytest checks)
├── alembic/             # Versioned PostgreSQL migrations (reads URL from .env)
├── app/
│   ├── main.py          # FastAPI app factory, CORS, middleware & web UI mount
│   ├── core/            # Settings (.env), logging, rate limiter, security headers & errors
│   ├── db/              # SQLAlchemy models (documents, chunks, memories, profiles, logs)
│   ├── auth/            # Google OAuth, Friend invite codes, sessions & privacy guards
│   ├── ai/              # Vendor-agnostic AIProvider interface & multi-tier GeminiProvider
│   ├── voice/           # Male Neural TTS provider & speech text cleaner
│   ├── knowledge/       # Document cleaning (TXT/MD/PDF), deduplication & CRUD
│   ├── ingestion/       # Scoped read-only Google Drive API v3 client & folder sync
│   ├── memory/          # Controlled memories, conversation logs, gap queue & 3-day bin
│   ├── profiles/        # Owner-curated Thinking & Writing Style profiles
│   ├── persona/         # Versioned Harvish prompts (v1, v2, v3) & path-safe loader
│   ├── rag/             # Chunker, embedding indexer, vector search & multi-mode RAG
│   ├── web/             # Responsive Clay-Glass 3D UI, Owner Admin Center (/admin) & 3D voice
│   └── api/v1/          # Versioned API endpoints (/health, /auth, /chat, /voice, /knowledge, /memory, /conversations, /profiles)
├── scripts/             # CLI helpers (Drive sync, local file ingest, RAG evaluator)
├── docs/                # Architecture notes and RAG evaluation dataset
├── tests/               # 51 isolated offline automated tests
├── Dockerfile           # Non-root production container with automatic Alembic migration
├── .dockerignore        # Excludes local secrets and virtual environments from builds
├── render.yaml          # Render deployment Blueprint
├── alembic.ini          # Alembic runner configuration
├── pyproject.toml       # Dependencies, Ruff linter, and Pytest config (v1.0.0)
├── .env.example         # Environment variable template (no real secrets)
└── SECURITY.md          # Security architecture and privacy rules
```

## Local Setup (Windows PowerShell)

```powershell
git clone [https://github.com/Harshvardhanaman/harvish.git](https://github.com/Harshvardhanaman/harvish.git)
cd harvish
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
copy .env.example .env
# Fill in DATABASE_URL, GEMINI_API_KEY, HARVISH_DRIVE_FOLDER_ID,
# SECRET_KEY, OWNER_EMAIL, and Google OAuth credentials in .env.
# Place your read-only Service Account key at credentials.json (git-ignored).
alembic upgrade head
```

## Running & Testing Locally

```powershell
# Apply latest database migrations
alembic upgrade head

# Sync and embed your Harvish/ Google Drive folder into Neon pgvector
python scripts/sync_drive.py

# Start the local development server ([http://127.0.0.1:8000/](http://127.0.0.1:8000/) and /admin)
uvicorn app.main:app --reload

# Run RAG retrieval evaluation against live Neon + Gemini
python scripts/eval_rag.py --with-llm

# Run all 51 offline automated tests
pytest -v

# Check linting and formatting rules
ruff check .
```

## Build Roadmap (Completed — `v1.0.0`)

- [x] **Phases 0–3:** Architecture, Repo Security Baseline & FastAPI Foundation
- [x] **Phases 4–8:** Neon PostgreSQL + `pgvector`, Gemini Provider, Chunking, Embeddings, Citations & RAG Evaluation
- [x] **Phases 9–10:** Versioned Persona Prompts & Scoped Google Drive Sync (`Harvish/` + PDF Extraction)
- [x] **Phases 11–12:** Google Owner OAuth, Hashed Friend Invite Codes, DB Sessions & 4-Tier SQL Privacy
- [x] **Phases 13–15:** Controlled Long-Term Memory, Conversation Logging, Gap Queue & Thinking/Writing Style Profiles
- [x] **Phases 16–17:** Responsive Clay-Glass 3D UI, Left Sidebar History/Memory, 3-Day Recycle Bin & 3D Voice Persona (Male Neural TTS + Gemini Audio STT)
- [x] **Phases 18–21:** Owner Admin Control Center (`/admin`), Production Rate Limiting & Security Headers, Docker + Render Deployment, Multi-Tier Gemini Speed Switcher & `v3` Jarvis Persona
- [x] **Phase 22:** GitHub Actions CI & `v1.0.0` Production Release
- [x] **Phase 23:** Portfolio CMS Backend, Alembic Migration & Owner Studio (`/admin/portfolio`) — `v1.1.0`
