from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.ai.base import AIProvider
from app.ai.factory import get_ai_provider
from app.auth.dependencies import AuthContext, require_owner
from app.auth.permissions import allowed_visibilities_for
from app.core.errors import AppError
from app.db.base import Base
from app.db.models import KnowledgeCategory, UserRole, Visibility
from app.db.session import get_db
from app.ingestion.drive_client import (
    FOLDER_MIME,
    GOOGLE_DOC_MIME,
    PDF_MIME,
    DriveClient,
    DriveItem,
    get_drive_client,
)
from app.ingestion.drive_sync import resolve_folder_metadata, sync_drive_folder
from app.knowledge.text import extract_text_from_pdf_bytes
from app.main import app

client = TestClient(app)


class FakeDriveClient(DriveClient):
    """In-memory Drive tree so sync tests run offline with zero Google API calls."""

    def __init__(self, tree: dict[str, list[DriveItem]], contents: dict[str, str]) -> None:
        self.tree = tree
        self.contents = contents
        self.downloads: list[str] = []

    def list_children(self, folder_id: str) -> list[DriveItem]:
        return self.tree.get(folder_id, [])

    def download_text(self, item: DriveItem) -> str:
        self.downloads.append(item.id)
        return self.contents[item.id]


class SimpleEmbedProvider(AIProvider):
    provider_name = "fake"
    model_name = "fake-model"
    embedding_model = "fake-embed"
    embedding_dimensions = 768

    def generate(self, prompt: str, system_instruction: str | None = None) -> str:
        return "ok"

    def embed(
        self,
        texts: list[str],
        task_type: str = "RETRIEVAL_DOCUMENT",
    ) -> list[list[float]]:
        return [[1.0] + [0.0] * (self.embedding_dimensions - 1) for _ in texts]


@pytest.fixture
def isolated_db() -> Generator[Session, None, None]:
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
    db = TestingSession()
    try:
        yield db
    finally:
        db.close()
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)


def test_folder_metadata_mapping_is_fail_closed() -> None:
    assert resolve_folder_metadata(["PUBLIC", "Biography"]) == (
        Visibility.PUBLIC,
        KnowledgeCategory.BIOGRAPHY,
    )
    assert resolve_folder_metadata(["FRIENDS", "Decision Making"]) == (
        Visibility.FRIENDS,
        KnowledgeCategory.DECISION_MAKING,
    )
    # Unknown top-level folder MUST default to PRIVATE (never leak publicly).
    assert resolve_folder_metadata(["Resume"]) == (
        Visibility.PRIVATE,
        KnowledgeCategory.RESUME,
    )
    assert resolve_folder_metadata([]) == (
        Visibility.PRIVATE,
        KnowledgeCategory.MEMORIES,
    )


def test_pdf_extractor_rejects_corrupt_bytes() -> None:
    with pytest.raises(AppError) as exc_info:
        extract_text_from_pdf_bytes(b"not a real pdf file")
    assert exc_info.value.code == "INVALID_PDF"


def test_drive_sync_creates_skips_unchanged_and_updates(isolated_db: Session) -> None:
    tree = {
        "root_folder": [
            DriveItem("pub_dir", "PUBLIC", FOLDER_MIME),
            DriveItem("priv_dir", "PRIVATE", FOLDER_MIME),
        ],
        "pub_dir": [DriveItem("bio_dir", "Biography", FOLDER_MIME)],
        "bio_dir": [
            DriveItem(
                "file_pdf",
                "harshvardhan_resume.pdf",
                PDF_MIME,
                "2026-12-26T10:00:00Z",
                500,
            ),
            DriveItem("file_img", "avatar.png", "image/png", "2026-12-26T10:00:00Z", 500),
        ],
        "priv_dir": [
            DriveItem("file_doc", "Personal Goals", GOOGLE_DOC_MIME, "2026-12-26T10:00:00Z", 0),
        ],
    }
    contents = {
        "file_pdf": "Harshvardhan Aman is a Computer Science and Data Analytics student.",
        "file_doc": "Private personal goal for 2027.",
    }
    fake_drive = FakeDriveClient(tree, contents)
    provider = SimpleEmbedProvider()

    first = sync_drive_folder(isolated_db, fake_drive, provider, "root_folder")
    assert (first.scanned, first.created, first.skipped, first.errors) == (3, 2, 1, 0)
    assert len(fake_drive.downloads) == 2

    second = sync_drive_folder(isolated_db, fake_drive, provider, "root_folder")
    assert (second.unchanged, second.created, second.updated) == (2, 0, 0)
    assert len(fake_drive.downloads) == 2

    tree["bio_dir"][0] = DriveItem(
        "file_pdf", "harshvardhan_resume.pdf", PDF_MIME, "2026-12-26T11:00:00Z", 520
    )
    contents["file_pdf"] = "Updated resume with FastAPI, pgvector, and Gemini RAG."
    third = sync_drive_folder(isolated_db, fake_drive, provider, "root_folder")
    assert (third.updated, third.unchanged) == (1, 1)
    assert len(fake_drive.downloads) == 3


def test_sync_drive_endpoint_uses_injected_clients(
    isolated_db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_drive = FakeDriveClient(
        tree={
            "test_root_123": [
                DriveItem("f1", "notes.txt", "text/plain", "2026-12-26T10:00:00Z", 40),
            ]
        },
        contents={"f1": "A private note dropped in the root folder."},
    )
    app.dependency_overrides[get_drive_client] = lambda: fake_drive
    app.dependency_overrides[get_ai_provider] = lambda: SimpleEmbedProvider()
    monkeypatch.setenv("HARVISH_DRIVE_FOLDER_ID", "test_root_123")

    from app.core.config import get_settings

    get_settings.cache_clear()
    try:
        response = client.post("/api/v1/knowledge/sync/drive")
        assert response.status_code == 200
        body = response.json()
        assert body["created"] == 1
        assert body["items"][0]["visibility"] == "PRIVATE"
    finally:
        get_settings.cache_clear()
