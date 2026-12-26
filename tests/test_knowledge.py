from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth.dependencies import AuthContext, require_owner
from app.auth.permissions import allowed_visibilities_for
from app.core.errors import AppError
from app.db.base import Base
from app.db.models import UserRole
from app.db.session import get_db
from app.knowledge.text import extract_text_from_file
from app.main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def test_db() -> Generator[None, None, None]:
    """Use an isolated in-memory SQLite DB so tests never modify live Neon data."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_get_db() -> Generator[Session, None, None]:
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_owner] = lambda: AuthContext(
        role=UserRole.OWNER,
        subject="owner@test.local",
        allowed_visibilities=allowed_visibilities_for(UserRole.OWNER),
    )
    yield
    app.dependency_overrides.clear()
    Base.metadata.drop_all(engine)


def test_ingest_deduplicates_and_versions_document() -> None:
    payload = {
        "title": "Harshvardhan Bio",
        "category": "biography",
        "content": "Harshvardhan Aman builds Harvish.\r\n\r\n\r\nHe loves clean Python.  ",
        "source_ref": "manual:bio",
    }

    first = client.post("/api/v1/knowledge/documents", json=payload)
    assert first.status_code == 200
    body = first.json()
    assert body["status"] == "created"
    assert body["document"]["visibility"] == "PRIVATE"
    assert body["document"]["version"] == 1

    # Sending the exact same content again should be a no-op.
    second = client.post("/api/v1/knowledge/documents", json=payload)
    assert second.json()["status"] == "unchanged"
    assert second.json()["document"]["version"] == 1

    # Changing the text should update the document and bump the version to 2.
    payload["content"] = "Harshvardhan Aman builds Harvish with FastAPI and PostgreSQL."
    payload["visibility"] = "PUBLIC"
    third = client.post("/api/v1/knowledge/documents", json=payload)
    assert third.json()["status"] == "updated"
    assert third.json()["document"]["visibility"] == "PUBLIC"
    assert third.json()["document"]["version"] == 2


def test_list_get_and_delete_documents() -> None:
    res = client.post(
        "/api/v1/knowledge/documents",
        json={
            "title": "Projects Overview",
            "category": "projects",
            "visibility": "PUBLIC",
            "content": "Harvish is a personal AI representative.",
        },
    )
    doc_id = res.json()["document"]["id"]

    listed = client.get("/api/v1/knowledge/documents?category=projects&visibility=PUBLIC")
    assert listed.status_code == 200
    assert len(listed.json()) == 1

    detail = client.get(f"/api/v1/knowledge/documents/{doc_id}")
    assert detail.status_code == 200
    assert detail.json()["content"] == "Harvish is a personal AI representative."

    deleted = client.delete(f"/api/v1/knowledge/documents/{doc_id}")
    assert deleted.status_code == 204

    missing = client.get(f"/api/v1/knowledge/documents/{doc_id}")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "DOCUMENT_NOT_FOUND"


def test_extract_text_accepts_markdown_and_rejects_unsupported(tmp_path: Path) -> None:
    md_file = tmp_path / "skills.md"
    md_file.write_text("# Skills\r\n\r\n\r\nPython & FastAPI   ", encoding="utf-8")
    assert extract_text_from_file(md_file) == "# Skills\n\nPython & FastAPI"

    bad_file = tmp_path / "malware.exe"
    bad_file.write_bytes(b"binary")
    with pytest.raises(AppError) as exc_info:
        extract_text_from_file(bad_file)
    assert exc_info.value.code == "UNSUPPORTED_FILE_TYPE"
