# Harvish

**Harvish** is the personal AI representative and interactive portfolio of **Harshvardhan Aman**.

> *"If someone wants to understand Harshvardhan Aman, they can ask Harvish."*

Harvish answers questions about Harshvardhan's background, skills, projects, thinking style, and writing voice using Retrieval-Augmented Generation (RAG) grounded strictly in documented knowledge—with source citations, zero fabrication, and database-enforced privacy boundaries.

## Architecture (Python-First Monolith)

- **Backend:** Python 3.15 + FastAPI + Uvicorn + Pydantic v2
- **Frontend:** Jinja2 + HTMX + Tailwind CSS + Claymorphism UI + SSE streaming
- **Database & Vector Search:** Neon PostgreSQL + `pgvector` (SQLAlchemy 2 + Alembic)
- **RAG Pipeline:** Custom Python ingestion, chunking, and permission-filtered retrieval
- **AI Provider:** Modular `AIProvider` interface starting with Gemini API (`google-genai`)
- **Knowledge Source:** Scoped Google Drive (`Harvish/` folder only)

## Project Structure

```text
harvish/
├── alembic/             # Versioned PostgreSQL migrations (reads URL from .env)
├── app/
│   ├── main.py          # FastAPI app factory, CORS, and middleware
│   ├── core/            # Settings (.env), logging, and global JSON error handlers
│   ├── db/              # SQLAlchemy engine, sessions, and database models
│   ├── ai/              # Vendor-agnostic AIProvider interface & GeminiProvider
│   └── api/v1/          # Versioned API endpoints (/health, /health/db, /chat)
├── docs/                # Architecture notes and evaluation datasets
├── tests/               # Automated unit, RAG quality, and security tests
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

# Run automated tests (offline; uses a fake AI provider so zero quota is spent)
pytest

# Check code quality and formatting rules
ruff check .
```

Once running, test the live API:
- Health check: `http://127.0.0.1:8000/api/v1/health`
- Database + `pgvector` check: `http://127.0.0.1:8000/api/v1/health/db`
- Interactive Swagger docs (test `POST /api/v1/chat` directly): `http://127.0.0.1:8000/docs`

## Build Progress

- [x] **Phase 0:** PRD, Architecture Decisions & MVP Scope
- [x] **Phase 1:** Local Environment Verification
- [x] **Phase 2:** Repository Setup, Virtual Environment & Security Baseline
- [x] **Phase 3:** FastAPI Foundation & Health Endpoint
- [x] **Phase 4:** Neon PostgreSQL + `pgvector` Setup & Initial Migration
- [x] **Phase 5:** Vendor-Agnostic `AIProvider` & Gemini Integration (`POST /api/v1/chat`)
- [ ] **Phase 6:** Knowledge Base & Document Ingestion
