import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.db.models import StyleProfileType, Visibility


def _clean_string_list(values: list[str], max_items: int = 15) -> list[str]:
    cleaned = [item.strip() for item in values if item and item.strip()]
    if len(cleaned) > max_items:
        raise ValueError(f"List cannot contain more than {max_items} entries.")
    return cleaned


class StyleProfileCreateRequest(BaseModel):
    """Owner payload for creating a Thinking or Writing Style profile."""

    profile_type: StyleProfileType
    name: str = Field(..., min_length=1, max_length=150)
    visibility: Visibility = Visibility.PRIVATE
    summary: str = Field(..., min_length=1, max_length=2000)
    principles: list[str] = Field(default_factory=list)
    samples: list[str] = Field(default_factory=list)
    do_not_rules: list[str] = Field(default_factory=list)

    @field_validator("name", "summary")
    @classmethod
    def require_non_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank.")
        return cleaned

    @field_validator("principles", "samples", "do_not_rules")
    @classmethod
    def normalize_lists(cls, values: list[str]) -> list[str]:
        return _clean_string_list(values)


class StyleProfileUpdateRequest(BaseModel):
    """Partial update payload for refining, reclassifying, or pausing a profile."""

    name: str | None = Field(default=None, min_length=1, max_length=150)
    visibility: Visibility | None = None
    summary: str | None = Field(default=None, min_length=1, max_length=2000)
    principles: list[str] | None = None
    samples: list[str] | None = None
    do_not_rules: list[str] | None = None
    is_active: bool | None = None

    @field_validator("name", "summary")
    @classmethod
    def strip_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank.")
        return cleaned

    @field_validator("principles", "samples", "do_not_rules")
    @classmethod
    def normalize_optional_lists(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        return _clean_string_list(values)


class StyleProfileResponse(BaseModel):
    id: uuid.UUID
    profile_type: str
    name: str
    visibility: str
    summary: str
    principles: list[str]
    samples: list[str]
    do_not_rules: list[str]
    is_active: bool
    created_at: datetime
    updated_at: datetime
