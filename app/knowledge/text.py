import hashlib
import io
import re
from pathlib import Path

from pypdf import PdfReader

from app.core.errors import AppError

ALLOWED_TEXT_EXTENSIONS = {".md", ".txt"}
ALLOWED_EXTENSIONS = {".md", ".txt", ".pdf"}
MAX_TEXT_BYTES = 1_000_000   # 1 MB cap for plain-text documents
MAX_PDF_BYTES = 10_000_000   # 10 MB cap for PDF documents


def clean_text(raw: str) -> str:
    """Normalize line endings and trim noisy whitespace without altering meaning."""
    normalized = raw.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in normalized.split("\n")]
    collapsed = re.sub(r"\n{3,}", "\n\n", "\n".join(lines))
    return collapsed.strip()


def hash_content(content: str) -> str:
    """Return a SHA-256 fingerprint to detect unchanged documents."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def extract_text_from_pdf_bytes(raw_bytes: bytes) -> str:
    """Extract and clean text from raw PDF bytes using pypdf."""
    if len(raw_bytes) > MAX_PDF_BYTES:
        raise AppError("FILE_TOO_LARGE", "PDF exceeds the 10 MB limit.", status_code=413)

    try:
        reader = PdfReader(io.BytesIO(raw_bytes))
        pages = [page.extract_text() or "" for page in reader.pages]
    except Exception:
        raise AppError(
            "INVALID_PDF",
            "Could not read text from PDF file.",
            status_code=400,
        ) from None

    cleaned = clean_text("\n\n".join(pages))
    if not cleaned:
        raise AppError(
            "EMPTY_DOCUMENT",
            "PDF contains no selectable text (scanned image PDFs need OCR).",
            status_code=400,
        )
    return cleaned


def extract_text_from_file(path: Path) -> str:
    """Safely read and clean a local Markdown, TXT, or PDF file."""
    if not path.is_file():
        raise AppError("FILE_NOT_FOUND", f"File not found: {path.name}", status_code=404)

    suffix = path.suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise AppError(
            "UNSUPPORTED_FILE_TYPE",
            f"Only {', '.join(sorted(ALLOWED_EXTENSIONS))} files are supported right now.",
            status_code=400,
        )

    size = path.stat().st_size
    if suffix == ".pdf":
        if size > MAX_PDF_BYTES:
            raise AppError("FILE_TOO_LARGE", "PDF exceeds the 10 MB limit.", status_code=413)
        return extract_text_from_pdf_bytes(path.read_bytes())

    if size > MAX_TEXT_BYTES:
        raise AppError("FILE_TOO_LARGE", "Document exceeds the 1 MB limit.", status_code=413)

    try:
        cleaned = clean_text(path.read_text(encoding="utf-8"))
    except UnicodeDecodeError:
        raise AppError(
            "INVALID_ENCODING",
            "File must be valid UTF-8 text.",
            status_code=400,
        ) from None

    if not cleaned:
        raise AppError("EMPTY_DOCUMENT", "Document contains no readable text.", status_code=400)
    return cleaned
