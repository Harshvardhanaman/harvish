"""Evaluate Harvish's retrieval (and optional LLM grounding) against a test dataset."""

import argparse
import json
from pathlib import Path

from app.ai.factory import get_ai_provider
from app.core.config import get_settings
from app.db.models import Visibility
from app.db.session import get_session_factory
from app.rag.pipeline import answer_question
from app.rag.search import search_chunks


def main() -> None:
    parser = argparse.ArgumentParser(description="Run RAG retrieval evaluation.")
    parser.add_argument(
        "--dataset",
        type=Path,
        default=Path("docs/rag_eval_dataset.json"),
        help="Path to the JSON evaluation dataset",
    )
    parser.add_argument(
        "--with-llm",
        action="store_true",
        help="Also generate full answers via Gemini (uses more free-tier quota)",
    )
    args = parser.parse_args()

    cases = json.loads(args.dataset.read_text(encoding="utf-8"))
    settings = get_settings()
    provider = get_ai_provider()
    passed = 0

    with get_session_factory()() as db:
        for idx, case in enumerate(cases, start=1):
            question = case["question"]
            should_answer = bool(case["should_answer"])
            expected_title = case.get("expected_source_title")

            hits = search_chunks(
                db=db,
                provider=provider,
                query=question,
                allowed_visibilities=[Visibility.PUBLIC],
                top_k=settings.rag_top_k,
                min_similarity=settings.rag_min_similarity,
            )
            top_score = hits[0].similarity if hits else 0.0
            titles = [hit.document_title for hit in hits]

            if should_answer:
                ok = expected_title in titles if expected_title else bool(hits)
            else:
                ok = len(hits) == 0

            passed += int(ok)
            badge = "PASS" if ok else "FAIL"
            print(f"[{badge}] Q{idx}: {question}")
            print(f"       top_similarity={top_score:.4f} | matched_sources={titles}")

            if args.with_llm:
                result = answer_question(
                    db=db,
                    provider=provider,
                    question=question,
                    allowed_visibilities=[Visibility.PUBLIC],
                    top_k=settings.rag_top_k,
                    min_similarity=settings.rag_min_similarity,
                    prompt_version=settings.harvish_prompt_version,
                )
                print(
                    f"       prompt={result.prompt_version} | grounded={result.grounded} "
                    f"| reply={result.reply[:140]}"
                )

    print(f"\nEvaluation summary: {passed}/{len(cases)} cases passed.")


if __name__ == "__main__":
    main()
