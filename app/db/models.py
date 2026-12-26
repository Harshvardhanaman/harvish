import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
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


class UserRole(StrEnum):
    """Caller access roles mapped directly to allowed document visibility tiers."""

    PUBLIC = "PUBLIC"
    FRIEND = "FRIEND"
    OWNER = "OWNER"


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


class MemoryType(StrEnum):
    """Controlled long-term memory types curated explicitly by the Owner."""

    FACT = "fact"
    PREFERENCE = "preference"
    DECISION = "decision"
    STYLE = "style"
    CORRECTION = "correction"


class StyleProfileType(StrEnum):
    """Structured reasoning or writing style profile curated by the Owner."""

    THINKING = "thinking"
    WRITING = "writing"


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


class InviteCode(TimestampMixin, Base):
    """Owner-generated access code (stored hashed) granting FRIEND role access."""

    __tablename__ = "invite_codes"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    label: Mapped[str] = mapped_column(String(100), nullable=False)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    max_uses: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    uses_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_revoked: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )


class UserSession(TimestampMixin, Base):
    """Revocable server-side session for authenticated OWNER or FRIEND callers."""

    __tablename__ = "user_sessions"
    __table_args__ = (
        CheckConstraint("role IN ('FRIEND', 'OWNER')", name="ck_user_sessions_role"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    invite_code_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("invite_codes.id", ondelete="SET NULL"),
        nullable=True,
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class MemoryItem(TimestampMixin, Base):
    """Owner-curated long-term memory searchable by meaning with 3-day recycle bin."""

    __tablename__ = "memories"
    __table_args__ = (
        CheckConstraint(
            "visibility IN ('PUBLIC', 'FRIENDS', 'PRIVATE', 'SECRET')",
            name="ck_memories_visibility",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    memory_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    # Fail-closed default: new memories stay PRIVATE unless explicitly marked PUBLIC/FRIENDS.
    visibility: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=Visibility.PRIVATE.value,
        index=True,
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
        index=True,
    )
    # Soft-delete timestamp: items stay in Recycle Bin for 3 days before permanent purge.
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        index=True,
    )
    embedding: Mapped[list[float]] = mapped_column(
        Vector(EMBEDDING_DIMENSIONS).with_variant(JSON(), "sqlite"),
        nullable=False,
    )


class Conversation(TimestampMixin, Base):
    """Logged chat thread isolated by caller role and session with 3-day recycle bin."""

    __tablename__ = "conversations"
    __table_args__ = (
        CheckConstraint("role IN ('PUBLIC', 'FRIEND', 'OWNER')", name="ck_conversations_role"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    role: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("user_sessions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Soft-delete timestamp: trashed chats stay recoverable for 3 days before auto-purge.
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        index=True,
    )

    messages: Mapped[list["ConversationMessage"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="ConversationMessage.sequence_number",
    )


class ConversationMessage(TimestampMixin, Base):
    """Single user question or Harvish reply stored inside a Conversation."""

    __tablename__ = "conversation_messages"
    __table_args__ = (
        CheckConstraint("sender IN ('user', 'assistant')", name="ck_conv_messages_sender"),
        UniqueConstraint("conversation_id", "sequence_number", name="uq_conv_messages_seq"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sequence_number: Mapped[int] = mapped_column(Integer, nullable=False)
    sender: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # True/False on assistant replies (powers the unanswered-questions queue); None on user turns.
    grounded: Mapped[bool | None] = mapped_column(Boolean, nullable=True, index=True)
    prompt_version: Mapped[str | None] = mapped_column(String(16), nullable=True)
    sources_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON,
        nullable=False,
        default=list,
        server_default=text("'[]'"),
    )

    conversation: Mapped[Conversation] = relationship(back_populates="messages")


class StyleProfile(TimestampMixin, Base):
    """Owner-curated Thinking or Writing Style profile with SQL privacy enforcement."""

    __tablename__ = "style_profiles"
    __table_args__ = (
        CheckConstraint(
            "profile_type IN ('thinking', 'writing')",
            name="ck_style_profiles_type",
        ),
        CheckConstraint(
            "visibility IN ('PUBLIC', 'FRIENDS', 'PRIVATE', 'SECRET')",
            name="ck_style_profiles_visibility",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    profile_type: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    # Fail-closed default: profiles stay PRIVATE until explicitly opened to FRIENDS or PUBLIC.
    visibility: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=Visibility.PRIVATE.value,
        index=True,
    )
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    principles_json: Mapped[list[str]] = mapped_column(
        JSON,
        nullable=False,
        default=list,
        server_default=text("'[]'"),
    )
    samples_json: Mapped[list[str]] = mapped_column(
        JSON,
        nullable=False,
        default=list,
        server_default=text("'[]'"),
    )
    do_not_rules_json: Mapped[list[str]] = mapped_column(
        JSON,
        nullable=False,
        default=list,
        server_default=text("'[]'"),
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
        index=True,
    )
