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
├── app/          # FastAPI backend, RAG core, AI provider, and UI templates
├── docs/         # PRD, architecture decisions, and evaluation notes
├── tests/        # Automated unit, RAG quality, and security tests
├── .env.example  # Environment variable template (safe to commit)
├── .gitignore    # Blocks secrets and virtual environments from Git
└── SECURITY.md   # Security architecture and privacy rules
```

## Local Setup (Windows PowerShell)

```powershell
git clone [https://github.com/](https://github.com/)<your-username>/harvish.git
cd harvish
python -m venv .venv
.\.venv\Scripts\Activate.ps1
copy .env.example .env
```

*(Dependency installation and server run commands will be added in Phase 3.)*

## Build Progress

- [x] **Phase 0:** PRD, Architecture Decisions & MVP Scope
- [x] **Phase 1:** Local Environment Verification
- [x] **Phase 2:** Repository Setup, Virtual Environment & Security Baseline
- [ ] **Phase 3:** FastAPI Foundation & Health Endpoint
- [ ] **Phase 4:** Neon PostgreSQL + `pgvector` Setup
- [ ] **Phase 5:** Gemini `AIProvider` Integration
