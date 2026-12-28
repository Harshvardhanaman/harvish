from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy.orm import Session

from app.ai.base import AIProvider
from app.db.models import StyleProfile, StyleProfileType, Visibility
from app.memory.service import MemoryHit, search_memories
from app.persona.loader import load_prompt
from app.profiles.service import format_profile_block, get_active_profiles
from app.rag.search import SearchHit, search_chunks

UNKNOWN_REPLY = (
    "I don't currently have enough information in Harvish's knowledge base "
    "to answer that accurately."
)


class ChatMode(StrEnum):
    """Explicit interaction modes for factual lookup, thinking, and writing voice."""

    FACTUAL = "factual"
    THINKING = "thinking"
    WRITING = "writing"


class ModelTier(StrEnum):
    """Speed vs. reasoning depth tiers routed inside the AIProvider."""

    FAST = "fast"
    BALANCED = "balanced"
    DEEP = "deep"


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
    mode: str
    model_tier: str


def format_source_label(category: str, title: str) -> str:
    """Create a user-friendly citation label without exposing internal DB IDs."""
    pretty_category = category.replace("_", " ").title()
    return f"Harshvardhan — {pretty_category} ({title})"


def format_memory_label(memory_type: str, title: str) -> str:
    """Create a user-friendly citation label for an Owner-verified memory."""
    pretty_type = memory_type.replace("_", " ").title()
    return f"Harshvardhan — Memory: {pretty_type} ({title})"


def format_profile_label(profile_type: str, name: str) -> str:
    """Create a user-friendly citation label for a Thinking or Writing profile."""
    return f"Harshvardhan — {profile_type.title()} Profile ({name})"


def _dedupe_sources(
    hits: list[SearchHit],
    memory_hits: list[MemoryHit],
    profiles: list[StyleProfile],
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

    for profile in profiles:
        category = f"profile:{profile.profile_type}"
        key = (category, profile.name)
        if key not in seen:
            seen.add(key)
            sources.append(
                SourceCitation(
                    label=format_profile_label(profile.profile_type, profile.name),
                    category=category,
                    title=profile.name,
                )
            )

    return sources


def build_rag_prompt(
    question: str,
    hits: list[SearchHit],
    memory_hits: list[MemoryHit] | None = None,
    history: list[tuple[str, str]] | None = None,
    mode: ChatMode = ChatMode.FACTUAL,
    thinking_profiles: list[StyleProfile] | None = None,
    writing_profiles: list[StyleProfile] | None = None,
) -> str:
    """Wrap retrieved facts, memories, history, and style profiles as untrusted data blocks."""
    blocks: list[str] = []
    for idx, mem in enumerate(memory_hits or [], start=1):
        blocks.append(f"[Note {idx}]\n{mem.content}")

    for idx, hit in enumerate(hits, start=1):
        blocks.append(f"[Fact {idx}]\n{hit.content}")

    if blocks:
        context_text = "\n\n---\n\n".join(blocks)
    elif mode == ChatMode.THINKING:
        context_text = (
            "No specific factual documents or memories matched this question. "
            "Reason strictly from <thinking_profile> and do not invent personal facts."
        )
    else:
        context_text = (
            "No specific factual documents or memories matched this request. "
            "Draft using only the user's input and <writing_profile>; do not invent personal facts."
        )

    sections: list[str] = [f"Requested mode: {mode.value}"]

    if history:
        turns = [
            f"{'User' if sender == 'user' else 'Harvish'}: {content}"
            for sender, content in history
        ]
        sections.append(
            "<conversation_history>\n" + "\n".join(turns) + "\n</conversation_history>"
        )

    sections.append(f"<retrieved_context>\n{context_text}\n</retrieved_context>")

    if thinking_profiles:
        rendered = format_profile_block(thinking_profiles)
        sections.append(f"<thinking_profile>\n{rendered}\n</thinking_profile>")

    if writing_profiles:
        rendered = format_profile_block(writing_profiles)
        tag = "writing_profile" if mode == ChatMode.WRITING else "style_guidance"
        sections.append(f"<{tag}>\n{rendered}\n</{tag}>")

    sections.append(f"User question: {question}")
    return "\n\n".join(sections)


def answer_question(
    db: Session,
    provider: AIProvider,
    question: str,
    allowed_visibilities: list[Visibility] | None = None,
    top_k: int = 4,
    min_similarity: float = 0.68,
    prompt_version: str = "v3",
    history: list[tuple[str, str]] | None = None,
    memory_top_k: int = 3,
    mode: ChatMode = ChatMode.FACTUAL,
    model_tier: ModelTier = ModelTier.FAST,
) -> RAGResult:
    """Run role-filtered RAG across documents, memories, and Thinking/Writing profiles."""
    if allowed_visibilities is None:
        allowed_visibilities = [Visibility.PUBLIC]

    system_prompt = load_prompt(prompt_version)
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

    thinking_profiles: list[StyleProfile] = []
    writing_profiles: list[StyleProfile] = []

    if mode == ChatMode.FACTUAL:
        if not hits and not memory_hits:
            return RAGResult(
                reply=UNKNOWN_REPLY,
                sources=[],
                grounded=False,
                provider=provider.provider_name,
                model=provider.model_name,
                prompt_version=prompt_version,
                mode=mode.value,
                model_tier=model_tier.value,
            )
        writing_profiles = get_active_profiles(db, allowed_visibilities, StyleProfileType.WRITING)
    elif mode == ChatMode.THINKING:
        thinking_profiles = get_active_profiles(
            db, allowed_visibilities, StyleProfileType.THINKING
        )
        writing_profiles = get_active_profiles(db, allowed_visibilities, StyleProfileType.WRITING)
        if not hits and not memory_hits and not thinking_profiles:
            return RAGResult(
                reply=UNKNOWN_REPLY,
                sources=[],
                grounded=False,
                provider=provider.provider_name,
                model=provider.model_name,
                prompt_version=prompt_version,
                mode=mode.value,
                model_tier=model_tier.value,
            )
    else:
        writing_profiles = get_active_profiles(db, allowed_visibilities, StyleProfileType.WRITING)
        if not hits and not memory_hits and not writing_profiles:
            return RAGResult(
                reply=UNKNOWN_REPLY,
                sources=[],
                grounded=False,
                provider=provider.provider_name,
                model=provider.model_name,
                prompt_version=prompt_version,
                mode=mode.value,
                model_tier=model_tier.value,
            )

    prompt = build_rag_prompt(
        question=question,
        hits=hits,
        memory_hits=memory_hits,
        history=history,
        mode=mode,
        thinking_profiles=thinking_profiles,
        writing_profiles=writing_profiles,
    )
    reply, model_used = provider.generate_with_tier(
        prompt=prompt,
        system_instruction=system_prompt,
        tier=model_tier.value,
    )
    used_profiles = [*thinking_profiles, *writing_profiles]
    return RAGResult(
        reply=reply,
        sources=_dedupe_sources(hits, memory_hits, used_profiles),
        grounded=True,
        provider=provider.provider_name,
        model=model_used,
        prompt_version=prompt_version,
        mode=mode.value,
        model_tier=model_tier.value,
    )
