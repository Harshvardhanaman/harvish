import logging
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

import requests
from fastapi import UploadFile

from app.core.config import get_settings
from app.core.errors import AppError

logger = logging.getLogger("harvish.portfolio.imagekit")

IMAGEKIT_UPLOAD_URL = "https://upload.imagekit.io/api/v1/files/upload"
IMAGEKIT_FILES_URL = "https://api.imagekit.io/v1/files"

ALLOWED_IMAGE_TYPES: dict[str, str] = {
    "image/jpeg": "jpg",
    "image/jpg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "image/avif": "avif",
    "image/gif": "gif",
}
ALLOWED_VIDEO_TYPES: dict[str, str] = {
    "video/mp4": "mp4",
    "video/webm": "webm",
}
EXT_TO_MIME: dict[str, str] = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".avif": "image/avif",
    ".gif": "image/gif",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
}

MAX_IMAGE_BYTES = 20 * 1024 * 1024  # 20 MB cap (safe on Render free tier RAM)
MAX_VIDEO_BYTES = 40 * 1024 * 1024  # 40 MB cap for short B-roll clips
SAFE_FILE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,100}$")


@dataclass
class UploadedMedia:
    """Normalized metadata returned by ImageKit after a successful upload."""

    file_id: str
    file_path: str
    url: str
    width: int | None
    height: int | None
    is_video: bool


class MediaStorage(ABC):
    """Swappable media storage interface so tests never call ImageKit over the network."""

    @abstractmethod
    def upload_file(
        self,
        data: bytes,
        filename: str,
        content_type: str,
        folder: str,
        is_video: bool,
    ) -> UploadedMedia:
        """Upload raw file bytes and return normalized CDN metadata."""

    @abstractmethod
    def delete_file(self, file_id: str) -> None:
        """Best-effort delete by provider file ID (never crashes if already removed)."""


class ImageKitStorage(MediaStorage):
    """Server-side ImageKit v1 REST client authenticated with the private API key."""

    def __init__(self, private_key: str) -> None:
        self._private_key = private_key

    def upload_file(
        self,
        data: bytes,
        filename: str,
        content_type: str,
        folder: str,
        is_video: bool,
    ) -> UploadedMedia:
        target_folder = f"/{folder.strip().strip('/')}"
        try:
            response = requests.post(
                IMAGEKIT_UPLOAD_URL,
                auth=(self._private_key, ""),
                data={
                    "fileName": filename,
                    "folder": target_folder,
                    "useUniqueFileName": "true",
                },
                files={"file": (filename, data, content_type)},
                timeout=60,
            )
        except requests.RequestException as exc:
            logger.exception("ImageKit upload request failed: %s", exc)
            raise AppError(
                "MEDIA_UPLOAD_FAILED",
                "Could not reach ImageKit to upload your file. Please retry.",
                status_code=502,
            ) from None

        if not response.ok:
            logger.error(
                "ImageKit upload rejected (status=%s body=%s)",
                response.status_code,
                response.text[:240],
            )
            raise AppError(
                "MEDIA_UPLOAD_FAILED",
                f"ImageKit rejected the upload (HTTP {response.status_code}).",
                status_code=502,
            )

        body = response.json()
        file_id = str(body.get("fileId") or "").strip()
        file_path = str(body.get("filePath") or "").strip()
        url = str(body.get("url") or "").strip()
        if not file_id or not url:
            raise AppError(
                "MEDIA_UPLOAD_FAILED",
                "ImageKit returned an incomplete upload response.",
                status_code=502,
            )

        raw_w = body.get("width")
        raw_h = body.get("height")
        width = int(raw_w) if isinstance(raw_w, int) and raw_w > 0 else None
        height = int(raw_h) if isinstance(raw_h, int) and raw_h > 0 else None
        return UploadedMedia(
            file_id=file_id,
            file_path=file_path,
            url=url,
            width=width,
            height=height,
            is_video=is_video,
        )

    def delete_file(self, file_id: str) -> None:
        cleaned = (file_id or "").strip()
        # Skip legacy path strings (like "/campus/gate.webp") that aren't ImageKit file IDs.
        if not SAFE_FILE_ID_RE.match(cleaned):
            return
        try:
            response = requests.delete(
                f"{IMAGEKIT_FILES_URL}/{cleaned}",
                auth=(self._private_key, ""),
                timeout=20,
            )
            if response.status_code not in (200, 204, 404):
                logger.warning(
                    "ImageKit delete returned HTTP %s for %s",
                    response.status_code,
                    cleaned,
                )
        except requests.RequestException as exc:
            logger.warning("ImageKit delete request failed for %s: %s", cleaned, exc)


def get_optional_media_storage() -> MediaStorage | None:
    """Return configured ImageKit client, or None so text-only edits still work without keys."""
    key = get_settings().imagekit_private_key.strip()
    if not key:
        return None
    return ImageKitStorage(private_key=key)


def sanitize_filename(raw_name: str, ext: str) -> str:
    """Strip directory paths and normalize filenames to safe ASCII characters."""
    stem = Path(raw_name).stem.lower()
    cleaned = re.sub(r"[^a-z0-9-]+", "-", stem).strip("-")[:60]
    return f"{cleaned or 'frame'}.{ext}"


def title_from_filename(raw_name: str) -> str:
    """Create a readable fallback title directly from an uploaded photo's filename."""
    stem = Path(raw_name).stem
    cleaned = re.sub(r"[-_]+", " ", stem).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.title()[:140] if cleaned else "Untitled Frame"


def read_and_validate_upload(
    upload: UploadFile,
    *,
    allow_video: bool = False,
) -> tuple[bytes, str, str, bool]:
    """Read raw bytes safely with size cap and return (bytes, filename, mime, is_video)."""
    raw_name = (upload.filename or "").strip()
    if not raw_name:
        raise AppError("EMPTY_UPLOAD", "Please select a file to upload.", status_code=400)

    mime = (upload.content_type or "").split(";")[0].strip().lower()
    allowed_map = {**ALLOWED_IMAGE_TYPES, **(ALLOWED_VIDEO_TYPES if allow_video else {})}

    if mime not in allowed_map:
        ext = Path(raw_name).suffix.lower()
        fallback_mime = EXT_TO_MIME.get(ext, "")
        if fallback_mime in allowed_map:
            mime = fallback_mime
        elif fallback_mime in ALLOWED_VIDEO_TYPES and not allow_video:
            raise AppError(
                "UNSUPPORTED_FILE_TYPE",
                "Cover photos must be images (JPG, PNG, WebP, or AVIF).",
                status_code=400,
            )
        else:
            kind = (
                "JPG, PNG, WebP, AVIF, MP4, or WebM"
                if allow_video
                else "JPG, PNG, WebP, or AVIF"
            )
            raise AppError(
                "UNSUPPORTED_FILE_TYPE",
                f"Unsupported file type. Choose {kind}.",
                status_code=400,
            )

    is_video = mime in ALLOWED_VIDEO_TYPES
    max_bytes = MAX_VIDEO_BYTES if is_video else MAX_IMAGE_BYTES

    upload.file.seek(0)
    data = upload.file.read(max_bytes + 1)
    if not data:
        raise AppError("EMPTY_UPLOAD", f"'{raw_name}' is empty.", status_code=400)
    if len(data) > max_bytes:
        limit_mb = max_bytes // (1024 * 1024)
        raise AppError(
            "FILE_TOO_LARGE",
            f"'{raw_name}' exceeds the {limit_mb} MB limit.",
            status_code=400,
        )

    safe_name = sanitize_filename(raw_name, allowed_map[mime])
    return data, safe_name, mime, is_video
