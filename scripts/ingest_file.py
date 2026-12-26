"""CLI helper to ingest (and optionally embed/index) a local .md or .txt file."""

import argparse
from pathlib import Path

from app.ai.factory import get_ai_provider
from app.db.models import KnowledgeCategory, Visibility
from app.db.session import get_session_factory
from app.knowledge.schemas import DocumentIngestRequest
from app.knowledge.service import upsert_document
from app.knowledge.text import extract_text_from_file
from app.rag.indexer import count_document_chunks, index_document


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest a Markdown or TXT file into Harvish.")
    parser.add_argument("file", type=Path, help="Path to a .md or .txt file")
    parser.add_argument("--category", required=True, choices=[c.value for c in KnowledgeCategory])
    parser.add_argument(
        "--visibility",
        default=Visibility.PRIVATE.value,
        choices=[v.value for v in Visibility],
    )
    parser.add_argument("--title", default=None, help="Display title (defaults to filename)")
    parser.add_argument(
        "--index",
        action="store_true",
        help="Chunk and embed the document into pgvector after ingesting",
    )
    args = parser.parse_args()

    text = extract_text_from_file(args.file)
    payload = DocumentIngestRequest(
        title=args.title or args.file.stem.replace("_", " ").replace("-", " ").title(),
        category=KnowledgeCategory(args.category),
        visibility=Visibility(args.visibility),
        content=text,
        source_type="file",
        source_ref=f"file:{args.file.name}",
        metadata={"filename": args.file.name},
    )

    with get_session_factory()() as db:
        doc, status = upsert_document(db, payload)
        print(f"[{status.upper()}] {doc.title} (v{doc.version}, {doc.visibility}, id={doc.id})")

        if args.index:
            # Skip re-embedding unchanged docs that already have chunks to save API quota.
            existing_chunks = count_document_chunks(db, doc)
            if status == "unchanged" and existing_chunks > 0:
                print(f"[SKIPPED INDEX] Already indexed ({existing_chunks} chunks).")
            else:
                chunks = index_document(db, doc, get_ai_provider())
                print(f"[INDEXED] Stored {chunks} chunks in pgvector.")


if __name__ == "__main__":
    main()
