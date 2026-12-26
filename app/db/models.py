import uuid
from enum import StrEnum
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    JSON,
    CheckConstraint,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin

EMBEDDING_DIMENSIONS = 768


class Visibility(StrEnum):
    """Access tiers enforced at the database layer before data reaches the AI."""

    PUBLIC = "PUBLIC"
    FRIENDS = "FRIENDS"
    PRIVATE = "PRIVATE"
    SECRET = "SECRET"


class KnowledgeCategory(StrEnum):
    """Structured categories for everything Harvish knows about Harshvardhan."""

    IDENTITY = "identity"
    BIOGRAPHY = "biography"
    EDUCATION = "education"
    CAREER = "career"
    SKILLS = "skills"
    PROJECTS = "projects"
    ACHIEVEMENTS = "achievements"
    RESUME = "resume"
    SOCIAL = "social"
    PORTFOLIO = "portfolio"
    WRITING = "writing"
    COMMUNICATION = "communication"
    THINKING = "thinking"
    DECISION_MAKING = "decision_making"
    GOALS = "goals"
    IDEAS = "ideas"
    PREFERENCES = "preferences"
    MEMORIES = "memories"


class Document(TimestampMixin, Base):
    """Source document stored in Harvish's knowledge base."""

    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint(
            "visibility IN ('PUBLIC', 'FRIENDS', 'PRIVATE', 'SECRET')",
            name="ck_documents_visibility",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    # Fail-closed default: new documents stay PRIVATE unless explicitly marked PUBLIC.
    visibility: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=Visibility.PRIVATE.value,
        index=True,
    )
    source_type: Mapped[str] = mapped_column(String(32), nullable=False, default="manual")
    source_ref: Mapped[str | None] = mapped_column(String(512), unique=True, nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSON,
        nullable=False,
        default=dict,
        server_default=text("'{}'"),
    )

    chunks: Mapped[list["DocumentChunk"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
    )


class DocumentChunk(TimestampMixin, Base):
    """Searchable text slice of a Document paired with its pgvector embedding."""

    __tablename__ = "document_chunks"
    __table_args__ = (
        UniqueConstraint("document_id", "chunk_index", name="uq_document_chunks_doc_idx"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    document_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    token_estimate: Mapped[int] = mapped_column(Integer, nullable=False)
    # Uses native pgvector on PostgreSQL and JSON during offline SQLite unit tests.
    embedding: Mapped[list[float]] = mapped_column(
        Vector(EMBEDDING_DIMENSIONS).with_variant(JSON(), "sqlite"),
        nullable=False,
    )

    document: Mapped[Document] = relationship(back_populates="chunks")
