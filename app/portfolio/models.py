import json
import uuid
from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


class PortfolioProject(Base):
    """Project dossier rendered on harshvardhan-portfolio and optionally synced to RAG."""

    __tablename__ = "portfolio_projects"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    roman: Mapped[str] = mapped_column(String(12), nullable=False, default="I")
    slug: Mapped[str] = mapped_column(String(120), unique=True, index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(140), nullable=False)
    role: Mapped[str] = mapped_column(String(140), nullable=False)
    stack: Mapped[str] = mapped_column(String(220), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="Live")
    is_flagship: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    cover_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    live_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    github_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    linkedin_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    social_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    social_label: Mapped[str | None] = mapped_column(String(60), nullable=True)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    case_study_md: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # Dynamic JSON array storing 0..20 ordered layer cards for each project.
    layers_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="[]", server_default="[]"
    )
    # Legacy layer columns retained for zero-loss backward compatibility.
    layer_1_stage: Mapped[str | None] = mapped_column(String(60), nullable=True)
    layer_1_title: Mapped[str | None] = mapped_column(String(120), nullable=True)
    layer_1_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    layer_2_stage: Mapped[str | None] = mapped_column(String(60), nullable=True)
    layer_2_title: Mapped[str | None] = mapped_column(String(120), nullable=True)
    layer_2_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_published: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    synced_memory_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    @property
    def layers(self) -> list[dict[str, str]]:
        """Return ordered layer cards from layers_json, falling back to legacy columns."""
        try:
            raw = json.loads(self.layers_json or "[]")
        except (TypeError, ValueError):
            raw = []

        if isinstance(raw, list) and raw:
            parsed: list[dict[str, str]] = []
            for entry in raw:
                if not isinstance(entry, dict):
                    continue
                title = str(entry.get("title") or "").strip()
                detail = str(entry.get("detail") or "").strip()
                stage = str(entry.get("stage") or "Layer").strip() or "Layer"
                if title and detail:
                    parsed.append({"stage": stage, "title": title, "detail": detail})
            if parsed:
                return parsed

        legacy: list[dict[str, str]] = []
        if self.layer_1_title and self.layer_1_detail:
            legacy.append(
                {
                    "stage": self.layer_1_stage or "Foundation",
                    "title": self.layer_1_title,
                    "detail": self.layer_1_detail,
                }
            )
        if self.layer_2_title and self.layer_2_detail:
            legacy.append(
                {
                    "stage": self.layer_2_stage or "Core Experience",
                    "title": self.layer_2_title,
                    "detail": self.layer_2_detail,
                }
            )
        return legacy


class PortfolioMediaMeta(Base):
    """Metadata layered on top of ImageKit files without leaking raw filenames."""

    __tablename__ = "portfolio_media_meta"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    imagekit_file_id: Mapped[str] = mapped_column(
        String(120), unique=True, index=True, nullable=False
    )
    folder: Mapped[str] = mapped_column(String(40), index=True, nullable=False, default="campus")
    image_url: Mapped[str] = mapped_column(String(600), nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    caption: Mapped[str] = mapped_column(Text, nullable=False, default="")
    location_name: Mapped[str | None] = mapped_column(String(140), nullable=True)
    coordinates: Mapped[str | None] = mapped_column(String(80), nullable=True)
    taken_date: Mapped[str | None] = mapped_column(String(40), nullable=True)
    album_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_video: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_featured: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_hidden: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )


class PortfolioPost(Base):
    """Journal / blog dispatch with SEO metadata and optional Harvish RAG indexing."""

    __tablename__ = "portfolio_posts"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    slug: Mapped[str] = mapped_column(String(160), unique=True, index=True, nullable=False)
    excerpt: Mapped[str] = mapped_column(Text, nullable=False)
    content_md: Mapped[str] = mapped_column(Text, nullable=False)
    cover_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    tags: Mapped[str] = mapped_column(String(240), nullable=False, default="")
    seo_description: Mapped[str | None] = mapped_column(String(300), nullable=True)
    reading_time_min: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_published: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    synced_memory_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )


class PortfolioMilestone(Base):
    """Verified chronological entry rendered on the /journey timeline."""

    __tablename__ = "portfolio_milestones"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    roman: Mapped[str] = mapped_column(String(12), nullable=False, default="I")
    phase: Mapped[str] = mapped_column(String(80), nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    date_label: Mapped[str] = mapped_column(String(60), nullable=False)
    location: Mapped[str | None] = mapped_column(String(120), nullable=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    image_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_published: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )


class PortfolioSettings(Base):
    """Single-row public copy configuration editable inside /admin/portfolio?tab=settings."""

    __tablename__ = "portfolio_settings"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    singleton_key: Mapped[str] = mapped_column(
        String(32), unique=True, nullable=False, default="main"
    )
    hero_first_name: Mapped[str] = mapped_column(
        String(80), nullable=False, default="Harshvardhan"
    )
    hero_last_name: Mapped[str] = mapped_column(String(80), nullable=False, default="Aman")
    hero_location: Mapped[str] = mapped_column(
        String(120), nullable=False, default="Patna · Bihar"
    )
    hero_cta_label: Mapped[str] = mapped_column(
        String(60), nullable=False, default="Scroll to explore"
    )
    work_eyebrow: Mapped[str] = mapped_column(
        String(60), nullable=False, default="Selected Work"
    )
    work_heading: Mapped[str] = mapped_column(
        String(160),
        nullable=False,
        default="Hover or scroll through any build to unlayer it.",
    )
    archive_eyebrow: Mapped[str] = mapped_column(
        String(60), nullable=False, default="Archive"
    )
    archive_heading: Mapped[str] = mapped_column(
        String(160),
        nullable=False,
        default="Every chapter, organized in quiet space.",
    )
    archive_subtitle: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default=(
            "Step through engineering builds, IIT Patna campus photographs, "
            "travel frames, timeline milestones, and written reflections."
        ),
    )
    footer_text: Mapped[str] = mapped_column(
        String(140), nullable=False, default="Harshvardhan Aman · 2027"
    )
    harvish_url: Mapped[str] = mapped_column(
        String(500), nullable=False, default="https://harvish.onrender.com"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )
