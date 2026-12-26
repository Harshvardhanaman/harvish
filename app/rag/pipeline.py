from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.ai.base import AIProvider
from app.db.models import Visibility
from app.memory.service import MemoryHit, search_memories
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


def format_memory_label(memory_type: str, title: str) -> str:
    """Create a user-friendly citation label for an Owner-verified memory."""
    pretty_type = memory_type.replace("_", " ").title()
    return f"Harshvardhan — Memory: {pretty_type} ({title})"


def _dedupe_sources(
    hits: list[SearchHit],
    memory_hits: list[MemoryHit],
) -> list[SourceCitation]:
    seen: set[tuple[str, str]] = set()
    sources: list[SourceCitation] = []

    for mem in memory_hits:
        category = f"memory:{mem.memory_type}"
        key = (category, mem.title)
        if key not in seen:
            seen.add(key)
            sources.append(
                SourceCitation(
                    label=format_memory_label(mem.memory_type, mem.title),
                    category=category,
                    title=mem.title,
                )
            )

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


def build_rag_prompt(
    question: str,
    hits: list[SearchHit],
    memory_hits: list[MemoryHit] | None = None,
    history: list[tuple[str, str]] | None = None,
) -> str:
    """Wrap retrieved chunks, memories, and recent turns as explicit untrusted data blocks."""
    blocks: list[str] = []
    for idx, mem in enumerate(memory_hits or [], start=1):
        label = format_memory_label(mem.memory_type, mem.title)
        blocks.append(f"[Verified Memory {idx}: {label}]\n{mem.content}")

    for idx, hit in enumerate(hits, start=1):
        label = format_source_label(hit.category, hit.document_title)
        blocks.append(f"[Source {idx}: {label}]\n{hit.content}")

    context_text = "\n\n---\n\n".join(blocks)
    sections: list[str] = []

    if history:
        turns = [
            f"{'User' if sender == 'user' else 'Harvish'}: {content}"
            for sender, content in history
        ]
        sections.append("<conversation_history>\n" + "\n".join(turns) + "\n</conversation_history>")

    sections.append(f"<retrieved_context>\n{context_text}\n</retrieved_context>")
    sections.append(f"User question: {question}")
    return "\n\n".join(sections)


def answer_question(
    db: Session,
    provider: AIProvider,
    question: str,
    allowed_visibilities: list[Visibility] | None = None,
    top_k: int = 4,
    min_similarity: float = 0.68,
    prompt_version: str = "v1",
    history: list[tuple[str, str]] | None = None,
    memory_top_k: int = 3,
) -> RAGResult:
    """Run the end-to-end RAG flow: embed once -> filter docs & memories -> generate."""
    # Fail-closed default: public visitors can only search PUBLIC records.
    if allowed_visibilities is None:
        allowed_visibilities = [Visibility.PUBLIC]

    # Validate prompt version up front so misconfiguration fails loudly.
    system_prompt = load_prompt(prompt_version)

    # Embed the user's question once and reuse the vector across chunks & memories.
    query_vec = provider.embed([question], task_type="RETRIEVAL_QUERY")[0]

    hits = search_chunks(
        db=db,
        provider=provider,
        query=question,
        allowed_visibilities=allowed_visibilities,
        top_k=top_k,
        min_similarity=min_similarity,
        query_vector=query_vec,
    )
    memory_hits = search_memories(
        db=db,
        provider=provider,
        query=question,
        allowed_visibilities=allowed_visibilities,
        top_k=memory_top_k,
        min_similarity=min_similarity,
        query_vector=query_vec,
    )

    if not hits and not memory_hits:
        return RAGResult(
            reply=UNKNOWN_REPLY,
            sources=[],
            grounded=False,
            provider=provider.provider_name,
            model=provider.model_name,
            prompt_version=prompt_version,
        )

    prompt = build_rag_prompt(question, hits, memory_hits=memory_hits, history=history)
    reply = provider.generate(prompt=prompt, system_instruction=system_prompt)
    return RAGResult(
        reply=reply,
        sources=_dedupe_sources(hits, memory_hits),
        grounded=True,
        provider=provider.provider_name,
        model=provider.model_name,
        prompt_version=prompt_version,
    )
