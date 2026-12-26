from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.ai.base import AIProvider
from app.db.models import Visibility
from app.persona.loader import load_prompt
from app.rag.search import SearchHit, search_chunks

UNKNOWN_REPLY = (
    "I don't currently have enough information in Harvish's knowledge base "
    "to answer that accurately."
)


@dataclass
class SourceCitation:
    label: str
    category: str
    title: str


@dataclass
class RAGResult:
    reply: str
    sources: list[SourceCitation]
    grounded: bool
    provider: str
    model: str
    prompt_version: str


def format_source_label(category: str, title: str) -> str:
    """Create a user-friendly citation label without exposing internal DB IDs."""
    pretty_category = category.replace("_", " ").title()
    return f"Harshvardhan — {pretty_category} ({title})"


def _dedupe_sources(hits: list[SearchHit]) -> list[SourceCitation]:
    seen: set[tuple[str, str]] = set()
    sources: list[SourceCitation] = []
    for hit in hits:
        key = (hit.category, hit.document_title)
        if key not in seen:
            seen.add(key)
            sources.append(
                SourceCitation(
                    label=format_source_label(hit.category, hit.document_title),
                    category=hit.category,
                    title=hit.document_title,
                )
            )
    return sources


def build_rag_prompt(question: str, hits: list[SearchHit]) -> str:
    """Wrap retrieved chunks as explicit data blocks to defend against prompt injection."""
    blocks = []
    for idx, hit in enumerate(hits, start=1):
        label = format_source_label(hit.category, hit.document_title)
        blocks.append(f"[Source {idx}: {label}]\n{hit.content}")

    context_text = "\n\n---\n\n".join(blocks)
    return (
        "<retrieved_context>\n"
        f"{context_text}\n"
        "</retrieved_context>\n\n"
        f"User question: {question}"
    )


def answer_question(
    db: Session,
    provider: AIProvider,
    question: str,
    allowed_visibilities: list[Visibility] | None = None,
    top_k: int = 4,
    min_similarity: float = 0.68,
    prompt_version: str = "v1",
) -> RAGResult:
    """Run the end-to-end RAG flow: filter -> retrieve -> persona -> generate."""
    # Fail-closed default: public visitors can only search PUBLIC documents.
    if allowed_visibilities is None:
        allowed_visibilities = [Visibility.PUBLIC]

    # Validate prompt version up front so misconfiguration fails loudly.
    system_prompt = load_prompt(prompt_version)

    hits = search_chunks(
        db=db,
        provider=provider,
        query=question,
        allowed_visibilities=allowed_visibilities,
        top_k=top_k,
        min_similarity=min_similarity,
    )

    if not hits:
        return RAGResult(
            reply=UNKNOWN_REPLY,
            sources=[],
            grounded=False,
            provider=provider.provider_name,
            model=provider.model_name,
            prompt_version=prompt_version,
        )

    prompt = build_rag_prompt(question, hits)
    reply = provider.generate(prompt=prompt, system_instruction=system_prompt)
    return RAGResult(
        reply=reply,
        sources=_dedupe_sources(hits),
        grounded=True,
        provider=provider.provider_name,
        model=provider.model_name,
        prompt_version=prompt_version,
    )
