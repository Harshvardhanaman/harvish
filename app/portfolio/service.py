import json
import math
import re
import uuid
from datetime import UTC, datetime

from sqlalchemy import asc, desc, select
from sqlalchemy.orm import Session

from app.ai.base import AIProvider
from app.core.errors import AppError
from app.db.models import MemoryType, Visibility
from app.memory import service as memory_service
from app.memory.schemas import MemoryCreateRequest
from app.portfolio.models import (
    PortfolioMediaMeta,
    PortfolioMilestone,
    PortfolioPost,
    PortfolioProject,
    PortfolioSettings,
)
from app.portfolio.schemas import (
    MediaMetaPayload,
    MilestonePayload,
    PostPayload,
    ProjectPayload,
    SiteSettingsPayload,
)

DEFAULT_SITE_SETTINGS: dict[str, str] = {
    "hero_first_name": "Harshvardhan",
    "hero_last_name": "Aman",
    "hero_location": "Patna · Bihar",
    "hero_cta_label": "Scroll to explore",
    "work_eyebrow": "Selected Work",
    "work_heading": "Scroll or hover through any build to explore every layer.",
    "archive_eyebrow": "Archive",
    "archive_heading": "Every chapter, organized in quiet space.",
    "archive_subtitle": (
        "Step through engineering builds, IIT Patna campus photographs, "
        "travel frames, timeline milestones, and written reflections."
    ),
    "footer_text": "Harshvardhan Aman · 2027",
    "harvish_url": "https://harvish.onrender.com",
}


def slugify(raw: str) -> str:
    """Convert any title or custom slug string into a clean URL-safe slug."""
    lowered = raw.strip().lower()
    cleaned = re.sub(r"[^a-z0-9]+", "-", lowered).strip("-")
    return cleaned[:120] or f"item-{uuid.uuid4().hex[:6]}"


def estimate_reading_time(content_md: str) -> int:
    """Estimate reading time at ~200 words/minute with a minimum of 1 minute."""
    words = len(re.findall(r"\S+", content_md))
    return max(1, math.ceil(words / 200))


def _opt_clean(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def _ensure_unique_slug(
    db: Session,
    model: type[PortfolioProject] | type[PortfolioPost],
    base_slug: str,
    exclude_id: uuid.UUID | None = None,
) -> str:
    candidate = base_slug
    counter = 2
    while True:
        stmt = select(model).where(model.slug == candidate)
        existing = db.scalar(stmt)
        if existing is None or (exclude_id is not None and existing.id == exclude_id):
            return candidate
        suffix = f"-{counter}"
        candidate = f"{base_slug[: 120 - len(suffix)]}{suffix}"
        counter += 1


def _replace_synced_memory(
    db: Session,
    provider: AIProvider,
    old_memory_id: uuid.UUID | None,
    title: str,
    content: str,
) -> uuid.UUID:
    """Soft-delete previous linked memory (if still active) and index updated PUBLIC text."""
    if old_memory_id is not None:
        try:
            memory_service.delete_memory(db, old_memory_id)
        except AppError as exc:
            if exc.code != "MEMORY_NOT_FOUND":
                raise
    payload = MemoryCreateRequest(
        title=title[:140],
        content=content[:4000],
        memory_type=MemoryType.FACT,
        visibility=Visibility.PUBLIC,
    )
    created = memory_service.create_memory(db, provider, payload)
    return created.id


# --- Projects ---


def list_projects(db: Session, include_unpublished: bool = False) -> list[PortfolioProject]:
    stmt = select(PortfolioProject)
    if not include_unpublished:
        stmt = stmt.where(PortfolioProject.is_published.is_(True))
    stmt = stmt.order_by(asc(PortfolioProject.sort_order), desc(PortfolioProject.created_at))
    return list(db.scalars(stmt).all())


def get_project_by_slug(
    db: Session, slug: str, include_unpublished: bool = False
) -> PortfolioProject:
    stmt = select(PortfolioProject).where(PortfolioProject.slug == slug)
    if not include_unpublished:
        stmt = stmt.where(PortfolioProject.is_published.is_(True))
    project = db.scalar(stmt)
    if project is None:
        raise AppError("PROJECT_NOT_FOUND", "Project not found.", status_code=404)
    return project


def get_project_by_id(db: Session, project_id: uuid.UUID) -> PortfolioProject:
    project = db.get(PortfolioProject, project_id)
    if project is None:
        raise AppError("PROJECT_NOT_FOUND", "Project not found.", status_code=404)
    return project


def _resolve_layers(payload: ProjectPayload) -> list[dict[str, str]]:
    if payload.layers:
        return [
            {
                "stage": item.stage.strip() or f"Layer {idx + 1}",
                "title": item.title.strip(),
                "detail": item.detail.strip(),
            }
            for idx, item in enumerate(payload.layers)
        ]

    legacy: list[dict[str, str]] = []
    if payload.layer_1_title and payload.layer_1_detail:
        legacy.append(
            {
                "stage": _opt_clean(payload.layer_1_stage) or "Foundation",
                "title": payload.layer_1_title.strip(),
                "detail": payload.layer_1_detail.strip(),
            }
        )
    if payload.layer_2_title and payload.layer_2_detail:
        legacy.append(
            {
                "stage": _opt_clean(payload.layer_2_stage) or "Core Experience",
                "title": payload.layer_2_title.strip(),
                "detail": payload.layer_2_detail.strip(),
            }
        )
    return legacy


def save_project(
    db: Session, payload: ProjectPayload, project_id: uuid.UUID | None = None
) -> PortfolioProject:
    base_slug = slugify(payload.slug or payload.title)
    if project_id is not None:
        project = get_project_by_id(db, project_id)
        project.slug = _ensure_unique_slug(db, PortfolioProject, base_slug, exclude_id=project.id)
    else:
        project = PortfolioProject(slug=_ensure_unique_slug(db, PortfolioProject, base_slug))
        db.add(project)

    resolved_layers = _resolve_layers(payload)

    project.roman = payload.roman.strip()
    project.title = payload.title.strip()
    project.role = payload.role.strip()
    project.stack = payload.stack.strip()
    project.status = payload.status
    project.is_flagship = payload.is_flagship
    project.cover_url = payload.cover_url
    project.live_url = payload.live_url
    project.github_url = payload.github_url
    project.linkedin_url = payload.linkedin_url
    project.social_url = payload.social_url
    project.social_label = _opt_clean(payload.social_label)
    project.summary = payload.summary.strip()
    project.case_study_md = payload.case_study_md.strip()
    project.layers_json = json.dumps(resolved_layers, ensure_ascii=False)

    # Mirror first two layers into legacy columns (or clear them when empty).
    if len(resolved_layers) >= 1:
        project.layer_1_stage = resolved_layers[0]["stage"]
        project.layer_1_title = resolved_layers[0]["title"]
        project.layer_1_detail = resolved_layers[0]["detail"]
    else:
        project.layer_1_stage = None
        project.layer_1_title = None
        project.layer_1_detail = None

    if len(resolved_layers) >= 2:
        project.layer_2_stage = resolved_layers[1]["stage"]
        project.layer_2_title = resolved_layers[1]["title"]
        project.layer_2_detail = resolved_layers[1]["detail"]
    else:
        project.layer_2_stage = None
        project.layer_2_title = None
        project.layer_2_detail = None

    project.sort_order = payload.sort_order
    project.is_published = payload.is_published

    db.commit()
    db.refresh(project)
    return project


def delete_project(db: Session, project_id: uuid.UUID) -> None:
    project = get_project_by_id(db, project_id)
    db.delete(project)
    db.commit()


def sync_project_to_rag(
    db: Session, provider: AIProvider, project_id: uuid.UUID
) -> PortfolioProject:
    project = get_project_by_id(db, project_id)
    parts = [
        f"Project: {project.title} ({project.status}).",
        f"Role: {project.role}.",
        f"Focus: {project.stack}.",
        f"Summary: {project.summary}",
    ]
    if project.live_url:
        parts.append(f"Live URL: {project.live_url}")
    if project.github_url:
        parts.append(f"GitHub: {project.github_url}")
    if project.linkedin_url:
        parts.append(f"LinkedIn post: {project.linkedin_url}")
    if project.social_url:
        label = project.social_label or "Social post"
        parts.append(f"{label}: {project.social_url}")
    for layer in project.layers:
        parts.append(f"{layer['stage']} — {layer['title']}: {layer['detail']}")
    if project.case_study_md:
        parts.append(project.case_study_md[:2400])

    project.synced_memory_id = _replace_synced_memory(
        db=db,
        provider=provider,
        old_memory_id=project.synced_memory_id,
        title=f"Portfolio Project — {project.title}",
        content="\n".join(parts),
    )
    db.commit()
    db.refresh(project)
    return project


# --- Media Metadata ---


def list_media_meta(
    db: Session, folder: str | None = None, include_hidden: bool = False
) -> list[PortfolioMediaMeta]:
    stmt = select(PortfolioMediaMeta)
    if folder:
        stmt = stmt.where(PortfolioMediaMeta.folder == folder.strip().lower())
    if not include_hidden:
        stmt = stmt.where(PortfolioMediaMeta.is_hidden.is_(False))
    stmt = stmt.order_by(asc(PortfolioMediaMeta.sort_order), desc(PortfolioMediaMeta.created_at))
    return list(db.scalars(stmt).all())


def get_media_meta_by_id(db: Session, media_id: uuid.UUID) -> PortfolioMediaMeta:
    item = db.get(PortfolioMediaMeta, media_id)
    if item is None:
        raise AppError("MEDIA_NOT_FOUND", "Media metadata record not found.", status_code=404)
    return item


def upsert_media_meta(
    db: Session, payload: MediaMetaPayload, media_id: uuid.UUID | None = None
) -> PortfolioMediaMeta:
    item: PortfolioMediaMeta | None = None
    if media_id is not None:
        item = get_media_meta_by_id(db, media_id)
    else:
        item = db.scalar(
            select(PortfolioMediaMeta).where(
                PortfolioMediaMeta.imagekit_file_id == payload.imagekit_file_id.strip()
            )
        )

    if item is None:
        item = PortfolioMediaMeta(imagekit_file_id=payload.imagekit_file_id.strip())
        db.add(item)
    else:
        item.imagekit_file_id = payload.imagekit_file_id.strip()

    item.folder = payload.folder
    item.image_url = payload.image_url
    item.title = payload.title.strip()
    item.caption = payload.caption.strip()
    item.location_name = _opt_clean(payload.location_name)
    item.coordinates = _opt_clean(payload.coordinates)
    item.taken_date = _opt_clean(payload.taken_date)
    item.album_name = _opt_clean(payload.album_name)
    item.width = payload.width
    item.height = payload.height
    item.is_video = payload.is_video
    item.is_featured = payload.is_featured
    item.is_hidden = payload.is_hidden
    item.sort_order = payload.sort_order

    db.commit()
    db.refresh(item)
    return item


def delete_media_meta(db: Session, media_id: uuid.UUID) -> None:
    item = get_media_meta_by_id(db, media_id)
    db.delete(item)
    db.commit()


# --- Blog / Journal Posts ---


def list_posts(db: Session, include_unpublished: bool = False) -> list[PortfolioPost]:
    stmt = select(PortfolioPost)
    if not include_unpublished:
        stmt = stmt.where(PortfolioPost.is_published.is_(True))
    stmt = stmt.order_by(desc(PortfolioPost.published_at), desc(PortfolioPost.created_at))
    return list(db.scalars(stmt).all())


def get_post_by_slug(
    db: Session, slug: str, include_unpublished: bool = False
) -> PortfolioPost:
    stmt = select(PortfolioPost).where(PortfolioPost.slug == slug)
    if not include_unpublished:
        stmt = stmt.where(PortfolioPost.is_published.is_(True))
    post = db.scalar(stmt)
    if post is None:
        raise AppError("POST_NOT_FOUND", "Blog post not found.", status_code=404)
    return post


def get_post_by_id(db: Session, post_id: uuid.UUID) -> PortfolioPost:
    post = db.get(PortfolioPost, post_id)
    if post is None:
        raise AppError("POST_NOT_FOUND", "Blog post not found.", status_code=404)
    return post


def save_post(
    db: Session, payload: PostPayload, post_id: uuid.UUID | None = None
) -> PortfolioPost:
    base_slug = slugify(payload.slug or payload.title)
    if post_id is not None:
        post = get_post_by_id(db, post_id)
        post.slug = _ensure_unique_slug(db, PortfolioPost, base_slug, exclude_id=post.id)
    else:
        post = PortfolioPost(slug=_ensure_unique_slug(db, PortfolioPost, base_slug))
        db.add(post)

    clean_excerpt = payload.excerpt.strip()
    post.title = payload.title.strip()
    post.excerpt = clean_excerpt
    post.content_md = payload.content_md.strip()
    post.cover_url = payload.cover_url
    post.tags = payload.tags.strip()
    post.seo_description = (
        payload.seo_description.strip() if payload.seo_description else clean_excerpt[:300]
    )
    post.reading_time_min = estimate_reading_time(post.content_md)

    was_published = post.is_published
    post.is_published = payload.is_published
    if payload.is_published and (not was_published or post.published_at is None):
        post.published_at = datetime.now(UTC)

    db.commit()
    db.refresh(post)
    return post


def delete_post(db: Session, post_id: uuid.UUID) -> None:
    post = get_post_by_id(db, post_id)
    db.delete(post)
    db.commit()


def sync_post_to_rag(
    db: Session, provider: AIProvider, post_id: uuid.UUID
) -> PortfolioPost:
    post = get_post_by_id(db, post_id)
    parts = [
        f"Blog Post: {post.title}",
        f"Tags: {post.tags}" if post.tags else "",
        f"Summary: {post.excerpt}",
        post.content_md[:2800],
    ]
    post.synced_memory_id = _replace_synced_memory(
        db=db,
        provider=provider,
        old_memory_id=post.synced_memory_id,
        title=f"Blog — {post.title}",
        content="\n".join(line for line in parts if line),
    )
    db.commit()
    db.refresh(post)
    return post


# --- Journey Milestones ---


def list_milestones(db: Session, include_unpublished: bool = False) -> list[PortfolioMilestone]:
    stmt = select(PortfolioMilestone)
    if not include_unpublished:
        stmt = stmt.where(PortfolioMilestone.is_published.is_(True))
    stmt = stmt.order_by(asc(PortfolioMilestone.sort_order), asc(PortfolioMilestone.created_at))
    return list(db.scalars(stmt).all())


def get_milestone_by_id(db: Session, milestone_id: uuid.UUID) -> PortfolioMilestone:
    item = db.get(PortfolioMilestone, milestone_id)
    if item is None:
        raise AppError("MILESTONE_NOT_FOUND", "Journey milestone not found.", status_code=404)
    return item


def save_milestone(
    db: Session, payload: MilestonePayload, milestone_id: uuid.UUID | None = None
) -> PortfolioMilestone:
    if milestone_id is not None:
        item = get_milestone_by_id(db, milestone_id)
    else:
        item = PortfolioMilestone()
        db.add(item)

    clean_phase = payload.phase.strip()
    item.roman = payload.roman.strip()
    item.phase = clean_phase
    item.title = payload.title.strip() or clean_phase
    item.date_label = payload.date_label.strip()
    item.location = _opt_clean(payload.location)
    item.description = payload.description.strip()
    item.image_url = payload.image_url
    item.sort_order = payload.sort_order
    item.is_published = payload.is_published

    db.commit()
    db.refresh(item)
    return item


def delete_milestone(db: Session, milestone_id: uuid.UUID) -> None:
    item = get_milestone_by_id(db, milestone_id)
    db.delete(item)
    db.commit()


# --- Site Copy Settings ---


def get_site_settings(db: Session) -> PortfolioSettings:
    """Return persisted settings row, or an unsaved defaults instance without mutating DB."""
    row = db.scalar(
        select(PortfolioSettings).where(PortfolioSettings.singleton_key == "main")
    )
    if row is not None:
        return row
    return PortfolioSettings(singleton_key="main", **DEFAULT_SITE_SETTINGS)


def save_site_settings(db: Session, payload: SiteSettingsPayload) -> PortfolioSettings:
    row = db.scalar(
        select(PortfolioSettings).where(PortfolioSettings.singleton_key == "main")
    )
    if row is None:
        row = PortfolioSettings(singleton_key="main")
        db.add(row)

    row.hero_first_name = payload.hero_first_name.strip()
    row.hero_last_name = payload.hero_last_name.strip()
    row.hero_location = payload.hero_location.strip()
    row.hero_cta_label = payload.hero_cta_label.strip()
    row.work_eyebrow = payload.work_eyebrow.strip()
    row.work_heading = payload.work_heading.strip()
    row.archive_eyebrow = payload.archive_eyebrow.strip()
    row.archive_heading = payload.archive_heading.strip()
    row.archive_subtitle = payload.archive_subtitle.strip()
    row.footer_text = payload.footer_text.strip()
    row.harvish_url = payload.harvish_url.strip()

    db.commit()
    db.refresh(row)
    return row
