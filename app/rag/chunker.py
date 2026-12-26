def _split_long_paragraph(paragraph: str, chunk_size: int, chunk_overlap: int) -> list[str]:
    """Break an oversized paragraph on word boundaries so words are never cut in half."""
    words = paragraph.split()
    pieces: list[str] = []
    current: list[str] = []
    current_len = 0

    for word in words:
        extra = len(word) + (1 if current else 0)
        if current and current_len + extra > chunk_size:
            text = " ".join(current)
            pieces.append(text)
            # Carry a short tail into the next chunk so context is not lost.
            tail = text[-chunk_overlap:].lstrip() if chunk_overlap else ""
            current = tail.split() if tail else []
            current_len = len(" ".join(current))
        current.append(word)
        current_len += len(word) + (1 if len(current) > 1 else 0)

    if current:
        pieces.append(" ".join(current))
    return pieces


def chunk_text(text: str, chunk_size: int = 800, chunk_overlap: int = 120) -> list[str]:
    """Split cleaned text into overlapping, paragraph-aware chunks."""
    if chunk_overlap >= chunk_size:
        raise ValueError("chunk_overlap must be smaller than chunk_size.")

    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    if not paragraphs:
        return []

    chunks: list[str] = []
    buffer = ""

    for para in paragraphs:
        if len(para) > chunk_size:
            if buffer:
                chunks.append(buffer)
                buffer = ""
            chunks.extend(_split_long_paragraph(para, chunk_size, chunk_overlap))
            continue

        candidate = f"{buffer}\n\n{para}" if buffer else para
        if len(candidate) <= chunk_size:
            buffer = candidate
            continue

        chunks.append(buffer)
        tail = buffer[-chunk_overlap:].lstrip() if chunk_overlap else ""
        if tail and len(tail) + len(para) + 2 <= chunk_size:
            buffer = f"{tail}\n\n{para}"
        else:
            buffer = para

    if buffer:
        chunks.append(buffer)
    return chunks
