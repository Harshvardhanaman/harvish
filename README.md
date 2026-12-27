# Harvish

**Harvish** is the personal AI representative and interactive portfolio of **Harshvardhan Aman**.

> *"If someone wants to understand Harshvardhan Aman, they can ask Harvish."*

Harvish answers questions about Harshvardhan's background, skills, projects, thinking style, and writing voice using Retrieval-Augmented Generation (RAG) grounded strictly in documented knowledge—with source citations, zero fabrication, and database-enforced privacy boundaries.

## Architecture (Python-First Monolith)

- **Backend:** Python 3.15 + FastAPI + Uvicorn + Pydantic v2
- **Frontend:** Jinja2 + HTMX + Tailwind CSS + Obsidian Prism 3D UI (`GET /`) with Light/Dark mode, XSS-safe Markdown, left-sidebar history/memory/bin, and a 3D Interactive Voice Persona
- **Voice Engine:** Gemini multimodal audio transcription (`POST /api/v1/voice/transcribe`, accent & Hinglish friendly) + natural male neural TTS (`POST /api/v1/voice/speak` via `edge-tts`) synced to the 3D Web Audio core
- **Database & Vector Search:** Neon PostgreSQL + `pgvector` (SQLAlchemy 2 + Alembic)
- **RAG Pipeline:** Custom Python chunking, Gemini embeddings (`gemini-embedding-001`, 768d), SQL permission filtering, source citations & honest unknown fallback
- **Memory, Logs & 3-Day Recycle Bin:** Owner-controlled long-term memories (`pgvector`), role-isolated multi-turn conversations, unanswered-question gap queue, and 3-day soft-delete Recycle Bin with Restore & Auto-Purge
- **Thinking & Writing Profiles:** Owner-curated reasoning frameworks & writing-style anchors supporting `factual`, `thinking`, and `writing` chat modes with SQL privacy enforcement
- **Persona Engine:** Version-controlled system prompts (`app/persona/prompts/v1.txt`, `v2.txt`) with strict grounding and prompt-injection defense
- **Auth & Privacy:** Google Sign-In (`openid email profile` only) for `OWNER`, HMAC-hashed invite codes for `FRIEND`, revocable `HttpOnly` DB sessions, and SQL-enforced `PUBLIC / FRIENDS / PRIVATE / SECRET` boundaries
- **AI Provider:** Modular `AIProvider` interface starting with Gemini API (`google-genai`)
- **Knowledge Source:** Read-only Service Account sync pinned strictly to `Harvish/` on Google Drive (`.pdf`, Google Docs, `.md`, `.txt`)

## Project Structure

```text
harvish/
├── alembic/             # Versioned PostgreSQL migrations (reads URL from .env)
├── app/
│   ├── main.py          # FastAPI app factory, CORS, middleware & web UI mount
│   ├── core/            # Settings (.env), logging, and global JSON error handlers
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
│   ├── web/             # Obsidian Prism 3D UI, sidebar history/bin, 3D voice & safe Markdown
│   └── api/v1/          # Versioned API endpoints (/health, /auth, /chat, /voice, /knowledge, /memory, /conversations, /profiles)
├── scripts/             # CLI helpers (Drive sync, local file ingest, RAG evaluator)
├── docs/                # Architecture notes and RAG evaluation dataset
├── tests/               # Offline automated tests (voice, 3-day bin, UI, auth, privacy, Drive, RAG)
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

# Start the local development server (open [http://127.0.0.1:8000/](http://127.0.0.1:8000/) in your browser)
uvicorn app.main:app --reload

# Run RAG retrieval quality evaluation against live Neon + Gemini
python scripts/eval_rag.py --with-llm

# Run offline automated tests (uses fake AI, fake TTS, fake Drive, fake OAuth & SQLite)
pytest

# Check code quality and formatting rules
ruff check .
```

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
- [x] **Phase 17:** Left Sidebar History & Memory, 3-Day Recycle Bin, 3D Voice Persona (Gemini Smart Listen + Human Male Neural TTS)
- [ ] **Phase 18:** Owner Admin Dashboard (Visual Drive Sync, Gap Queue, Invite & Profile Manager)
