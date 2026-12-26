import logging
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.base import AIProvider
from app.core.errors import AppError
from app.db.models import Document, KnowledgeCategory, Visibility
from app.ingestion.drive_client import DriveClient, DriveItem
from app.knowledge.schemas import DocumentIngestRequest
from app.knowledge.service import upsert_document
from app.rag.indexer import count_document_chunks, index_document

logger = logging.getLogger("harvish.ingestion.sync")
MAX_FOLDER_DEPTH = 4

VISIBILITY_BY_FOLDER = {v.value: v for v in Visibility}
CATEGORY_BY_FOLDER = {c.value: c for c in KnowledgeCategory}


@dataclass
class SyncFileOutcome:
    drive_path: str
    title: str
    category: str
    visibility: str
    status: str  # created | updated | unchanged | skipped | error
    chunks_indexed: int = 0
    detail: str = ""


@dataclass
class SyncSummary:
    scanned: int = 0
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    skipped: int = 0
    errors: int = 0
    items: list[SyncFileOutcome] = field(default_factory=list)


def resolve_folder_metadata(folder_path: list[str]) -> tuple[Visibility, KnowledgeCategory]:
    """Map Harvish/<VISIBILITY>/<Category>/ folders with fail-closed PRIVATE default."""
    if not folder_path:
        return Visibility.PRIVATE, KnowledgeCategory.MEMORIES

    first = folder_path[0].strip().upper()
    if first in VISIBILITY_BY_FOLDER:
        visibility = VISIBILITY_BY_FOLDER[first]
        cat_raw = folder_path[1] if len(folder_path) >= 2 else ""
    else:
        # Fail-closed: files outside PUBLIC/FRIENDS/PRIVATE/SECRET stay PRIVATE.
        visibility = Visibility.PRIVATE
        cat_raw = folder_path[0]

    normalized_cat = cat_raw.strip().lower().replace(" ", "_").replace("-", "_")
    category = CATEGORY_BY_FOLDER.get(normalized_cat, KnowledgeCategory.MEMORIES)
    return visibility, category


def _format_title(filename: str) -> str:
    stem = Path(filename).stem
    cleaned = stem.replace("_", " ").replace("-", " ").strip()
    return cleaned.title() if cleaned else filename


def _walk_folder(
    client: DriveClient,
    folder_id: str,
    path_parts: list[str],
    visited: set[str],
    depth: int = 0,
) -> list[tuple[list[str], DriveItem]]:
    """Recursively collect files strictly under the pinned Harvish root folder."""
    if depth > MAX_FOLDER_DEPTH or folder_id in visited:
        return []
    visited.add(folder_id)

    found: list[tuple[list[str], DriveItem]] = []
    for item in client.list_children(folder_id):
        if item.is_folder:
            found.extend(
                _walk_folder(client, item.id, [*path_parts, item.name], visited, depth + 1)
            )
        else:
            found.append((path_parts, item))
    return found


def sync_drive_folder(
    db: Session,
    drive_client: DriveClient,
    provider: AIProvider | None,
    root_folder_id: str,
    index_chunks: bool = True,
) -> SyncSummary:
    """Sync supported documents from the pinned Drive folder into Neon + pgvector."""
    if not root_folder_id.strip() or root_folder_id == "your_dedicated_harvish_folder_id":
        raise AppError(
            "DRIVE_FOLDER_NOT_CONFIGURED",
            "HARVISH_DRIVE_FOLDER_ID is missing or still using the placeholder in .env.",
            status_code=503,
        )

    if index_chunks and provider is None:
        raise AppError("AI_NOT_CONFIGURED", "AI provider is required when indexing.", 503)

    summary = SyncSummary()
    discovered = _walk_folder(drive_client, root_folder_id.strip(), [], set())

    for folder_path, item in discovered:
        summary.scanned += 1
        drive_path = "/".join([*folder_path, item.name])
        visibility, category = resolve_folder_metadata(folder_path)
        title = _format_title(item.name)

        if not item.is_supported_document:
            summary.skipped += 1
            summary.items.append(
                SyncFileOutcome(
                    drive_path=drive_path,
                    title=title,
                    category=category.value,
                    visibility=visibility.value,
                    status="skipped",
                    detail=f"Unsupported file type ({item.mime_type})",
                )
            )
            continue

        source_ref = f"gdrive:{item.id}"
        existing = db.scalar(select(Document).where(Document.source_ref == source_ref))

        # Fast-path skip: if modifiedTime, folder placement, and chunks are unchanged,
        # avoid re-downloading from Drive and re-embedding with Gemini.
        if (
            existing is not None
            and item.modified_time
            and existing.metadata_json.get("drive_modified_time") == item.modified_time
            and existing.title == title
            and existing.category == category.value
            and existing.visibility == visibility.value
            and (not index_chunks or count_document_chunks(db, existing) > 0)
        ):
            summary.unchanged += 1
            summary.items.append(
                SyncFileOutcome(
                    drive_path=drive_path,
                    title=title,
                    category=category.value,
                    visibility=visibility.value,
                    status="unchanged",
                )
            )
            continue

        try:
            text = drive_client.download_text(item)
            payload = DocumentIngestRequest(
                title=title,
                category=category,
                visibility=visibility,
                content=text,
                source_type="google_drive",
                source_ref=source_ref,
                metadata={
                    "drive_file_id": item.id,
                    "drive_path": drive_path,
                    "drive_mime_type": item.mime_type,
                    "drive_modified_time": item.modified_time,
                },
            )
            doc, status = upsert_document(db, payload)
            chunks = 0
            if index_chunks and provider is not None:
                if status != "unchanged" or count_document_chunks(db, doc) == 0:
                    chunks = index_document(db, doc, provider)

            if status == "created":
                summary.created += 1
            elif status == "updated":
                summary.updated += 1
            else:
                summary.unchanged += 1

            summary.items.append(
                SyncFileOutcome(
                    drive_path=drive_path,
                    title=doc.title,
                    category=doc.category,
                    visibility=doc.visibility,
                    status=status,
                    chunks_indexed=chunks,
                )
            )
        except AppError as exc:
            summary.errors += 1
            logger.warning("Skipping Drive file '%s': %s", drive_path, exc.message)
            summary.items.append(
                SyncFileOutcome(
                    drive_path=drive_path,
                    title=title,
                    category=category.value,
                    visibility=visibility.value,
                    status="error",
                    detail=exc.message,
                )
            )

    return summary
