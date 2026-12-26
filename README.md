# Harvish

**Harvish** is the personal AI representative and interactive portfolio of **Harshvardhan Aman**.

> *"If someone wants to understand Harshvardhan Aman, they can ask Harvish."*

Harvish answers questions about Harshvardhan's background, skills, projects, thinking style, and writing voice using Retrieval-Augmented Generation (RAG) grounded strictly in documented knowledge—with source citations, zero fabrication, and database-enforced privacy boundaries.

## Architecture (Python-First Monolith)

- **Backend:** Python 3.15 + FastAPI + Uvicorn + Pydantic v2
- **Frontend:** Jinja2 + HTMX + Tailwind CSS + Claymorphism UI + SSE streaming
- **Database & Vector Search:** Neon PostgreSQL + `pgvector` (SQLAlchemy 2 + Alembic)
- **RAG Pipeline:** Custom Python chunking, Gemini embeddings (`gemini-embedding-001`, 768d), SQL permission filtering, source citations & honest unknown fallback
- **Persona Engine:** Version-controlled system prompts (`app/persona/prompts/v1.txt`) with strict grounding and prompt-injection defense
- **AI Provider:** Modular `AIProvider` interface starting with Gemini API (`google-genai`)
- **Knowledge Source:** Scoped Google Drive (`Harvish/` folder only)

## Project Structure

```text
harvish/
├── alembic/             # Versioned PostgreSQL migrations (reads URL from .env)
├── app/
│   ├── main.py          # FastAPI app factory, CORS, and middleware
│   ├── core/            # Settings (.env), logging, and global JSON error handlers
│   ├── db/              # SQLAlchemy engine, sessions, documents & pgvector chunks
│   ├── ai/              # Vendor-agnostic AIProvider interface & GeminiProvider
│   ├── knowledge/       # Document cleaning, deduplication, versioning & CRUD
│   ├── persona/         # Versioned Harvish prompts & path-safe prompt loader
│   ├── rag/             # Chunker, embedding indexer, vector search & grounded RAG pipeline
│   └── api/v1/          # Versioned API endpoints (/health, /chat, /knowledge)
├── scripts/             # CLI helpers (local ingestion + RAG retrieval evaluator)
├── docs/                # Architecture notes and RAG evaluation dataset
├── tests/               # Offline automated unit, persona, RAG privacy & citation tests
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
# Add your Neon DATABASE_URL and Google AI Studio GEMINI_API_KEY to .env, then run:
alembic upgrade head
```

## Running & Testing Locally

```powershell
# Apply latest database migrations
alembic upgrade head

# Start the local development server (auto-reloads on file save)
uvicorn app.main:app --reload

# Ingest and index a local Markdown or TXT file into pgvector
python scripts/ingest_file.py path\to\bio.md --category biography --visibility PUBLIC --index

# Run RAG retrieval quality evaluation against live Neon + Gemini
python scripts/eval_rag.py --with-llm

# Run offline automated tests (uses fake AI + in-memory SQLite; zero quota spent)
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
- [ ] **Phase 10:** Scoped Google Drive Integration (`Harvish/` Folder Only)
