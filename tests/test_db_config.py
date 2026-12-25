from app.core.config import Settings
from app.db.models import Document, Visibility


def test_neon_url_converts_to_psycopg_driver() -> None:
    settings = Settings(database_url="postgresql://user:pass@ep-demo.neon.tech/harvish")
    assert settings.sqlalchemy_database_url == (
        "postgresql+psycopg://user:pass@ep-demo.neon.tech/harvish"
    )


def test_legacy_postgres_prefix_converts_to_psycopg_driver() -> None:
    settings = Settings(database_url="postgres://user:pass@host/harvish")
    assert settings.sqlalchemy_database_url == "postgresql+psycopg://user:pass@host/harvish"


def test_document_visibility_defaults_to_private() -> None:
    col = Document.__table__.c.visibility
    assert col.default is not None
    assert col.default.arg == Visibility.PRIVATE.value
