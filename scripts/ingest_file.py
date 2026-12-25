"""CLI helper to ingest a local .md or .txt file into Harvish's knowledge base."""

import argparse
from pathlib import Path

from app.db.models import KnowledgeCategory, Visibility
from app.db.session import get_session_factory
from app.knowledge.schemas import DocumentIngestRequest
from app.knowledge.service import upsert_document
from app.knowledge.text import extract_text_from_file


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


if __name__ == "__main__":
    main()
