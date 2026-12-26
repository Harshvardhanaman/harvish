"""CLI helper to sync and index documents from your pinned Harvish/ Google Drive folder."""

import argparse

from app.ai.factory import get_ai_provider
from app.core.config import get_settings
from app.db.session import get_session_factory
from app.ingestion.drive_client import get_drive_client
from app.ingestion.drive_sync import sync_drive_folder


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync Harvish/ Google Drive folder into Neon.")
    parser.add_argument(
        "--no-index",
        action="store_true",
        help="Store synced documents without generating Gemini embeddings",
    )
    args = parser.parse_args()

    settings = get_settings()
    drive_client = get_drive_client()
    provider = None if args.no_index else get_ai_provider()

    with get_session_factory()() as db:
        summary = sync_drive_folder(
            db=db,
            drive_client=drive_client,
            provider=provider,
            root_folder_id=settings.harvish_drive_folder_id,
            index_chunks=not args.no_index,
        )

    for item in summary.items:
        extra = f" | {item.chunks_indexed} chunks" if item.chunks_indexed else ""
        note = f" | {item.detail}" if item.detail else ""
        print(
            f"[{item.status.upper():9}] {item.drive_path} -> "
            f"{item.visibility}/{item.category}{extra}{note}"
        )

    print(
        f"\nSync complete: scanned={summary.scanned}, created={summary.created}, "
        f"updated={summary.updated}, unchanged={summary.unchanged}, "
        f"skipped={summary.skipped}, errors={summary.errors}"
    )


if __name__ == "__main__":
    main()
