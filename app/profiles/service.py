import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.db.models import StyleProfile, StyleProfileType, Visibility
from app.knowledge.text import clean_text
from app.profiles.schemas import (
    StyleProfileCreateRequest,
    StyleProfileResponse,
    StyleProfileUpdateRequest,
)


def to_profile_response(profile: StyleProfile) -> StyleProfileResponse:
    return StyleProfileResponse(
        id=profile.id,
        profile_type=profile.profile_type,
        name=profile.name,
        visibility=profile.visibility,
        summary=profile.summary,
        principles=list(profile.principles_json),
        samples=list(profile.samples_json),
        do_not_rules=list(profile.do_not_rules_json),
        is_active=profile.is_active,
        created_at=profile.created_at,
        updated_at=profile.updated_at,
    )


def create_profile(db: Session, payload: StyleProfileCreateRequest) -> StyleProfile:
    """Create a structured Thinking or Writing Style profile."""
    profile = StyleProfile(
        profile_type=payload.profile_type.value,
        name=clean_text(payload.name),
        visibility=payload.visibility.value,
        summary=clean_text(payload.summary),
        principles_json=[clean_text(item) for item in payload.principles],
        samples_json=[clean_text(item) for item in payload.samples],
        do_not_rules_json=[clean_text(item) for item in payload.do_not_rules],
        is_active=True,
    )
    db.add(profile)
    db.commit()
    db.refresh(profile)
    return profile


def list_profiles(
    db: Session,
    profile_type: StyleProfileType | None = None,
    visibility: Visibility | None = None,
    include_inactive: bool = False,
) -> list[StyleProfile]:
    stmt = select(StyleProfile).order_by(StyleProfile.updated_at.desc())
    if not include_inactive:
        stmt = stmt.where(StyleProfile.is_active.is_(True))
    if profile_type is not None:
        stmt = stmt.where(StyleProfile.profile_type == profile_type.value)
    if visibility is not None:
        stmt = stmt.where(StyleProfile.visibility == visibility.value)
    return list(db.scalars(stmt).all())


def get_profile(db: Session, profile_id: uuid.UUID) -> StyleProfile:
    profile = db.get(StyleProfile, profile_id)
    if profile is None:
        raise AppError("PROFILE_NOT_FOUND", "Style profile not found.", status_code=404)
    return profile


def update_profile(
    db: Session,
    profile_id: uuid.UUID,
    payload: StyleProfileUpdateRequest,
) -> StyleProfile:
    """Update, pause, or reclassify an existing style profile."""
    profile = get_profile(db, profile_id)
    if payload.name is not None:
        profile.name = clean_text(payload.name)
    if payload.visibility is not None:
        profile.visibility = payload.visibility.value
    if payload.summary is not None:
        profile.summary = clean_text(payload.summary)
    if payload.principles is not None:
        profile.principles_json = [clean_text(item) for item in payload.principles]
    if payload.samples is not None:
        profile.samples_json = [clean_text(item) for item in payload.samples]
    if payload.do_not_rules is not None:
        profile.do_not_rules_json = [clean_text(item) for item in payload.do_not_rules]
    if payload.is_active is not None:
        profile.is_active = payload.is_active

    db.commit()
    db.refresh(profile)
    return profile


def delete_profile(db: Session, profile_id: uuid.UUID) -> None:
    profile = get_profile(db, profile_id)
    db.delete(profile)
    db.commit()


def get_active_profiles(
    db: Session,
    allowed_visibilities: list[Visibility] | None,
    profile_type: StyleProfileType,
    limit: int = 3,
) -> list[StyleProfile]:
    """Fetch active profiles of one type with visibility enforced inside SQL."""
    if allowed_visibilities is None:
        allowed_visibilities = [Visibility.PUBLIC]
    allowed = [v.value for v in allowed_visibilities]
    if not allowed:
        return []

    stmt = (
        select(StyleProfile)
        .where(
            StyleProfile.is_active.is_(True),
            StyleProfile.profile_type == profile_type.value,
            StyleProfile.visibility.in_(allowed),
        )
        .order_by(StyleProfile.updated_at.desc())
        .limit(limit)
    )
    return list(db.scalars(stmt).all())


def format_profile_block(profiles: list[StyleProfile]) -> str:
    """Render structured profiles as readable reference data for the LLM."""
    rendered: list[str] = []
    for profile in profiles:
        lines = [f"[{profile.profile_type.title()} Profile: {profile.name}]"]
        lines.append(f"Summary: {profile.summary}")
        if profile.principles_json:
            lines.append("Principles:")
            lines.extend(f"- {item}" for item in profile.principles_json)
        if profile.samples_json:
            lines.append("Reference Samples:")
            lines.extend(f"- {item}" for item in profile.samples_json)
        if profile.do_not_rules_json:
            lines.append("Avoid:")
            lines.extend(f"- {item}" for item in profile.do_not_rules_json)
        rendered.append("\n".join(lines))
    return "\n\n---\n\n".join(rendered)
