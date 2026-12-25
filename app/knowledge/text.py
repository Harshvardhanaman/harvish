import hashlib
import re
from pathlib import Path

from app.core.errors import AppError

ALLOWED_EXTENSIONS = {".md", ".txt"}
MAX_FILE_BYTES = 1_000_000  # 1 MB safety cap for plain-text documents


def clean_text(raw: str) -> str:
    """Normalize line endings and trim noisy whitespace without altering meaning."""
    normalized = raw.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in normalized.split("\n")]
    collapsed = re.sub(r"\n{3,}", "\n\n", "\n".join(lines))
    return collapsed.strip()


def hash_content(content: str) -> str:
    """Return a SHA-256 fingerprint to detect unchanged documents."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def extract_text_from_file(path: Path) -> str:
    """Safely read and clean a local Markdown or TXT file."""
    if not path.is_file():
        raise AppError("FILE_NOT_FOUND", f"File not found: {path.name}", status_code=404)

    suffix = path.suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise AppError(
            "UNSUPPORTED_FILE_TYPE",
            f"Only {', '.join(sorted(ALLOWED_EXTENSIONS))} files are supported right now.",
            status_code=400,
        )

    if path.stat().st_size > MAX_FILE_BYTES:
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
