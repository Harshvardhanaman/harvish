import re
from functools import lru_cache
from pathlib import Path

from app.core.errors import AppError

PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"
# Allow only strict version names like "v1", "v2" to prevent path traversal.
VERSION_PATTERN = re.compile(r"^v[0-9]+$")


def list_prompt_versions() -> list[str]:
    """Return all available prompt version names sorted numerically."""
    if not PROMPTS_DIR.is_dir():
        return []
    versions = [p.stem for p in PROMPTS_DIR.glob("*.txt") if VERSION_PATTERN.match(p.stem)]
    return sorted(versions, key=lambda v: int(v[1:]))


@lru_cache
def load_prompt(version: str = "v1") -> str:
    """Load and cache a versioned Harvish persona prompt from disk."""
    cleaned = version.strip()
    if not VERSION_PATTERN.match(cleaned):
        raise AppError("INVALID_PROMPT_VERSION", "Prompt version must look like 'v1'.", 400)

    prompt_path = PROMPTS_DIR / f"{cleaned}.txt"
    if not prompt_path.is_file():
        raise AppError("PROMPT_NOT_FOUND", f"Prompt version '{cleaned}' was not found.", 404)

    text = prompt_path.read_text(encoding="utf-8").strip()
    if not text:
        raise AppError("EMPTY_PROMPT", f"Prompt version '{cleaned}' is empty.", 500)
    return text
