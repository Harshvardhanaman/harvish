import uuid
from datetime import datetime
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator

ALLOWED_FOLDERS = {"portraits", "campus", "travel", "projects", "broll"}
ALLOWED_STATUSES = {"Live", "In Progress", "Upcoming"}


def validate_safe_url(value: str | None) -> str | None:
    """Allow only https://, http://, or single-slash relative paths."""
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if cleaned.startswith("/") and not cleaned.startswith("//"):
        return cleaned
    parsed = urlparse(cleaned)
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        return cleaned
    raise ValueError("URL must start with https://, http://, or a single '/'.")


class ProjectLayerItem(BaseModel):
    stage: str = Field(default="Layer", max_length=60)
    title: str = Field(..., min_length=1, max_length=120)
    detail: str = Field(..., min_length=1, max_length=1000)


class ProjectPayload(BaseModel):
    roman: str = Field(default="I", min_length=1, max_length=12)
    slug: str | None = Field(default=None, max_length=120)
    title: str = Field(..., min_length=1, max_length=140)
    role: str = Field(..., min_length=1, max_length=140)
    stack: str = Field(..., min_length=1, max_length=220)
    status: str = Field(default="Live", max_length=32)
    is_flagship: bool = False
    cover_url: str | None = Field(default=None, max_length=500)
    live_url: str | None = Field(default=None, max_length=500)
    github_url: str | None = Field(default=None, max_length=500)
    linkedin_url: str | None = Field(default=None, max_length=500)
    social_url: str | None = Field(default=None, max_length=500)
    social_label: str | None = Field(default=None, max_length=60)
    summary: str = Field(..., min_length=1, max_length=1200)
    case_study_md: str = Field(default="", max_length=40000)
    # Supports 0 to 20 ordered layer cards per project.
    layers: list[ProjectLayerItem] = Field(default_factory=list, max_length=20)
    # Legacy layer fields retained so existing clients stay compatible.
    layer_1_stage: str | None = Field(default=None, max_length=60)
    layer_1_title: str | None = Field(default=None, max_length=120)
    layer_1_detail: str | None = Field(default=None, max_length=1000)
    layer_2_stage: str | None = Field(default=None, max_length=60)
    layer_2_title: str | None = Field(default=None, max_length=120)
    layer_2_detail: str | None = Field(default=None, max_length=1000)
    sort_order: int = 0
    is_published: bool = True

    @field_validator("status")
    @classmethod
    def check_status(cls, value: str) -> str:
        cleaned = value.strip()
        if cleaned not in ALLOWED_STATUSES:
            allowed = ", ".join(sorted(ALLOWED_STATUSES))
            raise ValueError(f"Status must be one of: {allowed}.")
        return cleaned

    @field_validator("cover_url", "live_url", "github_url", "linkedin_url", "social_url")
    @classmethod
    def check_urls(cls, value: str | None) -> str | None:
        return validate_safe_url(value)


class ProjectResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    roman: str
    slug: str
    title: str
    role: str
    stack: str
    status: str
    is_flagship: bool
    cover_url: str | None
    live_url: str | None
    github_url: str | None
    linkedin_url: str | None
    social_url: str | None
    social_label: str | None
    summary: str
    case_study_md: str
    layers: list[ProjectLayerItem] = Field(default_factory=list)
    layer_1_stage: str | None
    layer_1_title: str | None
    layer_1_detail: str | None
    layer_2_stage: str | None
    layer_2_title: str | None
    layer_2_detail: str | None
    sort_order: int
    is_published: bool
    synced_memory_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class MediaMetaPayload(BaseModel):
    imagekit_file_id: str = Field(..., min_length=4, max_length=120)
    folder: str = Field(default="campus", max_length=40)
    image_url: str = Field(..., min_length=1, max_length=600)
    title: str = Field(default="", max_length=160)
    caption: str = Field(default="", max_length=2000)
    location_name: str | None = Field(default=None, max_length=140)
    coordinates: str | None = Field(default=None, max_length=80)
    taken_date: str | None = Field(default=None, max_length=40)
    album_name: str | None = Field(default=None, max_length=100)
    width: int | None = Field(default=None, ge=1, le=20000)
    height: int | None = Field(default=None, ge=1, le=20000)
    is_video: bool = False
    is_featured: bool = False
    is_hidden: bool = False
    sort_order: int = 0

    @field_validator("folder")
    @classmethod
    def check_folder(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if cleaned not in ALLOWED_FOLDERS:
            allowed = ", ".join(sorted(ALLOWED_FOLDERS))
            raise ValueError(f"Folder must be one of: {allowed}.")
        return cleaned

    @field_validator("image_url")
    @classmethod
    def check_image_url(cls, value: str) -> str:
        validated = validate_safe_url(value)
        if not validated:
            raise ValueError("Image URL is required.")
        return validated


class MediaMetaResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    imagekit_file_id: str
    folder: str
    image_url: str
    title: str
    caption: str
    location_name: str | None
    coordinates: str | None
    taken_date: str | None
    album_name: str | None
    width: int | None
    height: int | None
    is_video: bool
    is_featured: bool
    is_hidden: bool
    sort_order: int
    created_at: datetime
    updated_at: datetime


class PostPayload(BaseModel):
    title: str = Field(..., min_length=1, max_length=180)
    slug: str | None = Field(default=None, max_length=160)
    excerpt: str = Field(..., min_length=1, max_length=600)
    content_md: str = Field(..., min_length=1, max_length=60000)
    cover_url: str | None = Field(default=None, max_length=500)
    tags: str = Field(default="", max_length=240)
    seo_description: str | None = Field(default=None, max_length=300)
    is_published: bool = False

    @field_validator("cover_url")
    @classmethod
    def check_cover_url(cls, value: str | None) -> str | None:
        return validate_safe_url(value)


class PostResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    slug: str
    excerpt: str
    content_md: str
    cover_url: str | None
    tags: str
    seo_description: str | None
    reading_time_min: int
    is_published: bool
    published_at: datetime | None
    synced_memory_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class MilestonePayload(BaseModel):
    roman: str = Field(default="I", min_length=1, max_length=12)
    phase: str = Field(..., min_length=1, max_length=80)
    title: str = Field(default="", max_length=160)
    date_label: str = Field(..., min_length=1, max_length=60)
    location: str | None = Field(default=None, max_length=120)
    description: str = Field(..., min_length=1, max_length=2000)
    image_url: str | None = Field(default=None, max_length=500)
    sort_order: int = 0
    is_published: bool = True

    @field_validator("image_url")
    @classmethod
    def check_image_url(cls, value: str | None) -> str | None:
        return validate_safe_url(value)


class MilestoneResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    roman: str
    phase: str
    title: str
    date_label: str
    location: str | None
    description: str
    image_url: str | None
    sort_order: int
    is_published: bool
    created_at: datetime
    updated_at: datetime


class SiteSettingsPayload(BaseModel):
    hero_first_name: str = Field(..., min_length=1, max_length=80)
    hero_last_name: str = Field(default="", max_length=80)
    hero_location: str = Field(default="", max_length=120)
    hero_cta_label: str = Field(..., min_length=1, max_length=60)
    work_eyebrow: str = Field(..., min_length=1, max_length=60)
    work_heading: str = Field(..., min_length=1, max_length=160)
    archive_eyebrow: str = Field(..., min_length=1, max_length=60)
    archive_heading: str = Field(..., min_length=1, max_length=160)
    archive_subtitle: str = Field(default="", max_length=600)
    footer_text: str = Field(..., min_length=1, max_length=140)
    harvish_url: str = Field(..., min_length=1, max_length=500)

    @field_validator("harvish_url")
    @classmethod
    def check_harvish_url(cls, value: str) -> str:
        validated = validate_safe_url(value)
        if not validated:
            raise ValueError("Harvish URL is required.")
        return validated


class SiteSettingsResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    hero_first_name: str
    hero_last_name: str
    hero_location: str
    hero_cta_label: str
    work_eyebrow: str
    work_heading: str
    archive_eyebrow: str
    archive_heading: str
    archive_subtitle: str
    footer_text: str
    harvish_url: str
