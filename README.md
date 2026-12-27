# Harvish

**Harvish** is the personal AI representative and interactive AI Engineering portfolio of **Harshvardhan Aman**.

> *"If someone wants to understand Harshvardhan Aman, they can ask Harvish."*

Harvish answers questions about Harshvardhan's background, skills, projects, thinking style, and writing voice using Retrieval-Augmented Generation (RAG) grounded strictly in documented knowledge—with source citations, zero fabrication, and database-enforced privacy boundaries.

## AI Engineering Capabilities Demonstrated

- **End-to-End Hybrid RAG (`pgvector`):** Custom paragraph-aware chunking, 768d L2-normalized Gemini embeddings (`gemini-embedding-001`), cosine similarity thresholding, structured citations, and zero-token unknown fallback
- **Database-Enforced 4-Tier Privacy:** Google Sign-In (`openid email profile` only) for `OWNER`, HMAC-SHA256 hashed invite codes for `FRIEND`, revocable `HttpOnly` DB sessions, and SQL `WHERE visibility IN (...)` enforcement across `PUBLIC / FRIENDS / PRIVATE / SECRET`
- **Multimodal 3D Voice Persona:** Real-time 3D Web Canvas neural core + Gemini multimodal audio transcription (`POST /api/v1/voice/transcribe`, accent & Hinglish friendly) + natural male Neural TTS (`edge-tts`) with live Web Audio reactivity
- **Controlled Long-Term Memory & 3-Day Recycle Bin:** Owner-curated `pgvector` memories, role-isolated multi-turn conversations, unanswered-question gap queue, and 3-day soft-delete Recycle Bin with Restore & Auto-Purge
- **Versioned Persona & Style Profiles:** Version-controlled system prompts (`v1.txt`, `v2.txt`) with prompt-injection defense + Thinking & Writing Style profiles (`factual`, `thinking`, `writing` modes)
- **Owner Admin Control Center (`/admin`):** Visual Google Drive sync, indexed document inspection, 1-click knowledge-gap resolution into live embeddings, style profile manager, and Friend invite administration
- **Production Hardening & Container Packaging:** Sliding-window per-IP rate limiting, strict CSP / HSTS / Permissions-Policy headers, non-root `Dockerfile`, `render.yaml` Blueprint, and 48 isolated offline Pytest suites

## Project Structure

```text
harvish/
├── alembic/             # Versioned PostgreSQL migrations (reads URL from .env)
├── app/
│   ├── main.py          # FastAPI app factory, CORS, middleware & web UI mount
│   ├── core/            # Settings (.env), logging, rate limiter, security headers & errors
│   ├── db/              # SQLAlchemy models (documents, chunks, memories, profiles, logs)
│   ├── auth/            # Google OAuth, Friend invite codes, sessions & privacy guards
│   ├── ai/              # Vendor-agnostic AIProvider interface & GeminiProvider
│   ├── voice/           # Natural male Neural TTS provider & speech text cleaner
│   ├── knowledge/       # Document cleaning (TXT/MD/PDF), deduplication & CRUD
│   ├── ingestion/       # Scoped read-only Google Drive API v3 client & folder sync
│   ├── memory/          # Controlled memories, conversation logs, gap queue & 3-day bin
│   ├── profiles/        # Owner-curated Thinking & Writing Style profiles
│   ├── persona/         # Versioned Harvish prompts (v1, v2) & path-safe loader
│   ├── rag/             # Chunker, embedding indexer, vector search & multi-mode RAG
│   ├── web/             # Obsidian Prism 3D UI, Owner Admin Center (/admin), 3D voice & Markdown
│   └── api/v1/          # Versioned API endpoints (/health, /auth, /chat, /voice, /knowledge, /memory, /conversations, /profiles)
├── scripts/             # CLI helpers (Drive sync, local file ingest, RAG evaluator)
├── docs/                # Architecture notes and RAG evaluation dataset
├── tests/               # 48 offline automated tests (security, admin, voice, 3-day bin, UI, auth, Drive, RAG)
├── Dockerfile           # Non-root production container with automatic Alembic migration
├── .dockerignore        # Blocks local secrets and virtualenvs from container builds
├── render.yaml          # Free-tier cloud deployment Blueprint for Render
├── alembic.ini          # Alembic runner configuration (no secrets)
├── pyproject.toml       # Dependencies, Ruff linter, and Pytest config
├── .env.example         # Safe environment variable template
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

# Start the local development server (open [http://127.0.0.1:8000/](http://127.0.0.1:8000/) or /admin)
uvicorn app.main:app --reload

# Run RAG retrieval quality evaluation against live Neon + Gemini
python scripts/eval_rag.py --with-llm

# Run all 48 offline automated tests (uses fake AI, fake TTS, fake Drive, fake OAuth & SQLite)
pytest

# Check code quality and formatting rules
ruff check .
```

## Free Cloud Deployment (Render + Neon)

1. Push this repository to GitHub (never commit `.env` or `credentials.json`).
2. In **Render Dashboard**, click **New +** → **Blueprint** and connect your GitHub repo (`render.yaml` auto-configures the Docker build and `/api/v1/health` check).
3. Under **Environment → Secret Files**, add **`credentials.json`** (Render mounts it at `/etc/secrets/credentials.json`, matching `HARVISH_DRIVE_CREDENTIALS_PATH`).
4. Fill in the remaining environment variables (`DATABASE_URL`, `GEMINI_API_KEY`, `HARVISH_DRIVE_FOLDER_ID`, `SECRET_KEY`, `OWNER_EMAIL`, `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, `ALLOWED_ORIGINS=https://<your-app>.onrender.com`, `GOOGLE_OAUTH_REDIRECT_URI=https://<your-app>.onrender.com/api/v1/auth/google/callback`).
5. Add `https://<your-app>.onrender.com/api/v1/auth/google/callback` to **Authorized redirect URIs** in Google Cloud Console.

## Build Progress

- [x] **Phase 0:** PRD, Architecture Decisions & MVP Scope
- [x] **Phase 1:** Local Environment Verification
- [x] **Phase 2:** Repository Setup, Virtual Environment & Security Baseline
- [x] **Phase 3:** FastAPI Foundation & Health Endpoint
- [x] **Phase 4:** Neon PostgreSQL + `pgvector` Setup & Initial Migration
- [x] **Phase 5:** Vendor-Agnostic `AIProvider` & Gemini Integration (`POST /api/v1/chat`)
- [x] **Phase 6:** Knowledge Base, Document Versioning & `.md`/`.txt` Ingestion
- [x] **Phase 7:** Chunking, Gemini Embeddings & `pgvector` Similarity Search
- [x] **Phase 8:** Full RAG Pipeline, Source Citations & Retrieval Evaluation
- [x] **Phase 9:** Versioned Harvish Persona & Anti-Hallucination Rules
- [x] **Phase 10:** Scoped Google Drive Integration (`Harvish/` Folder + PDF Extraction)
- [x] **Phase 11 & 12:** Google Owner Auth, Friend Invite Codes & 4-Tier SQL Privacy
- [x] **Phase 13:** Controlled Long-Term Memory & Conversation Logging
- [x] **Phase 14 & 15:** Thinking & Writing Style Profiles (`v2` Persona & Multi-Mode Chat)
- [x] **Phase 16:** Obsidian Prism 3D Web UI, Light/Dark Mode & Safe Markdown
- [x] **Phase 17:** Left Sidebar History & Memory, 3-Day Recycle Bin, 3D Voice Persona (Gemini Smart Listen + Male Neural TTS)
- [x] **Phase 18:** Owner Admin Control Center (`/admin` — Visual Drive Sync, Gap Resolution, Profiles & Friend Invites)
- [x] **Phase 19:** Production Security Hardening (Rate Limiting, Security Headers, Non-Root Docker & Render Blueprint)
