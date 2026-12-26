import json
import logging
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

from google.auth.transport.requests import AuthorizedSession
from google.oauth2 import service_account

from app.core.config import get_settings
from app.core.errors import AppError
from app.knowledge.text import (
    MAX_PDF_BYTES,
    MAX_TEXT_BYTES,
    clean_text,
    extract_text_from_pdf_bytes,
)

logger = logging.getLogger("harvish.ingestion.drive")

DRIVE_API_BASE = "https://www.googleapis.com/drive/v3"
DRIVE_READONLY_SCOPE = ("https://www.googleapis.com/auth/drive.readonly",)
FOLDER_MIME = "application/vnd.google-apps.folder"
GOOGLE_DOC_MIME = "application/vnd.google-apps.document"
PDF_MIME = "application/pdf"
TEXT_MIMES = {"text/plain", "text/markdown", "text/x-markdown"}
# Allow only valid Google Drive IDs to prevent query injection in Drive's `q` filter.
DRIVE_ID_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{5,128}$")


@dataclass(frozen=True)
class DriveItem:
    """Metadata for a single file or subfolder inside Google Drive."""

    id: str
    name: str
    mime_type: str
    modified_time: str = ""
    size: int = 0

    @property
    def is_folder(self) -> bool:
        return self.mime_type == FOLDER_MIME

    @property
    def is_supported_document(self) -> bool:
        if self.is_folder:
            return False
        if self.mime_type in {GOOGLE_DOC_MIME, PDF_MIME} or self.mime_type in TEXT_MIMES:
            return True
        return Path(self.name).suffix.lower() in {".md", ".txt", ".pdf"}


class DriveClient(ABC):
    """Minimal Drive interface so sync logic can be tested 100% offline."""

    @abstractmethod
    def list_children(self, folder_id: str) -> list[DriveItem]:
        """List non-trashed files and subfolders directly inside one folder."""

    @abstractmethod
    def download_text(self, item: DriveItem) -> str:
        """Download or export a supported Drive file and return cleaned text."""


class GoogleDriveClient(DriveClient):
    """Read-only Google Drive API v3 client authenticated via a Service Account."""

    def __init__(self, credentials_path: str = "", credentials_json: str = "") -> None:
        creds = self._load_credentials(credentials_path, credentials_json)
        self._session = AuthorizedSession(creds)

    @staticmethod
    def _load_credentials(
        credentials_path: str,
        credentials_json: str,
    ) -> service_account.Credentials:
        try:
            if credentials_json.strip():
                info = json.loads(credentials_json)
                return service_account.Credentials.from_service_account_info(
                    info,
                    scopes=DRIVE_READONLY_SCOPE,
                )
            path = Path(credentials_path)
            if not path.is_file():
                raise AppError(
                    "DRIVE_NOT_CONFIGURED",
                    f"Drive credentials file not found at '{credentials_path}'.",
                    status_code=503,
                )
            return service_account.Credentials.from_service_account_file(
                str(path),
                scopes=DRIVE_READONLY_SCOPE,
            )
        except AppError:
            raise
        except Exception:
            logger.exception("Failed to load Google Drive service account credentials")
            raise AppError(
                "DRIVE_CREDENTIALS_INVALID",
                "Could not load Google Drive service account credentials.",
                status_code=503,
            ) from None

    @staticmethod
    def _validate_id(item_id: str) -> str:
        cleaned = item_id.strip()
        if not DRIVE_ID_PATTERN.match(cleaned):
            raise AppError("INVALID_DRIVE_ID", "Invalid Google Drive folder or file ID.", 400)
        return cleaned

    def list_children(self, folder_id: str) -> list[DriveItem]:
        safe_id = self._validate_id(folder_id)
        items: list[DriveItem] = []
        page_token: str | None = None

        while True:
            params: dict[str, str | int] = {
                "q": f"'{safe_id}' in parents and trashed = false",
                "fields": "nextPageToken, files(id, name, mimeType, modifiedTime, size)",
                "pageSize": 100,
                "supportsAllDrives": "true",
                "includeItemsFromAllDrives": "true",
            }
            if page_token:
                params["pageToken"] = page_token

            resp = self._session.get(f"{DRIVE_API_BASE}/files", params=params, timeout=30)
            if resp.status_code != 200:
                logger.error("Drive list failed (%s): %s", resp.status_code, resp.text[:300])
                raise AppError("DRIVE_API_ERROR", "Failed to list Google Drive folder.", 502)

            payload = resp.json()
            for raw in payload.get("files", []):
                items.append(
                    DriveItem(
                        id=raw["id"],
                        name=raw["name"],
                        mime_type=raw.get("mimeType", ""),
                        modified_time=raw.get("modifiedTime", ""),
                        size=int(raw.get("size", 0) or 0),
                    )
                )

            page_token = payload.get("nextPageToken")
            if not page_token:
                break

        return items

    def download_text(self, item: DriveItem) -> str:
        safe_id = self._validate_id(item.id)
        suffix = Path(item.name).suffix.lower()

        if item.mime_type == GOOGLE_DOC_MIME:
            url = f"{DRIVE_API_BASE}/files/{safe_id}/export"
            resp = self._session.get(url, params={"mimeType": "text/markdown"}, timeout=30)
            if resp.status_code != 200:
                logger.error("Drive export failed for %s (%s)", item.name, resp.status_code)
                raise AppError("DRIVE_EXPORT_ERROR", f"Failed to export '{item.name}'.", 502)
            cleaned = clean_text(resp.content.decode("utf-8", errors="replace"))
            if not cleaned:
                raise AppError("EMPTY_DOCUMENT", f"'{item.name}' has no readable text.", 400)
            return cleaned

        is_pdf = item.mime_type == PDF_MIME or suffix == ".pdf"
        max_bytes = MAX_PDF_BYTES if is_pdf else MAX_TEXT_BYTES
        if item.size > max_bytes:
            raise AppError("FILE_TOO_LARGE", f"'{item.name}' exceeds the size limit.", 413)

        url = f"{DRIVE_API_BASE}/files/{safe_id}"
        resp = self._session.get(url, params={"alt": "media"}, timeout=30)
        if resp.status_code != 200:
            logger.error("Drive download failed for %s (%s)", item.name, resp.status_code)
            raise AppError("DRIVE_DOWNLOAD_ERROR", f"Failed to download '{item.name}'.", 502)

        if is_pdf:
            return extract_text_from_pdf_bytes(resp.content)

        if len(resp.content) > MAX_TEXT_BYTES:
            raise AppError("FILE_TOO_LARGE", f"'{item.name}' exceeds the 1 MB limit.", 413)

        try:
            cleaned = clean_text(resp.content.decode("utf-8"))
        except UnicodeDecodeError:
            raise AppError("INVALID_ENCODING", f"'{item.name}' is not valid UTF-8.", 400) from None

        if not cleaned:
            raise AppError("EMPTY_DOCUMENT", f"'{item.name}' has no readable text.", 400)
        return cleaned


def get_drive_client() -> DriveClient:
    """FastAPI/CLI factory returning a configured GoogleDriveClient."""
    settings = get_settings()
    return GoogleDriveClient(
        credentials_path=settings.harvish_drive_credentials_path,
        credentials_json=settings.harvish_drive_credentials_json,
    )
