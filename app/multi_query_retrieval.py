"""Multi-query retrieval with deterministic reranking and single-query fallback."""

import re
from openai import OpenAI

from app.config import OLLAMA_BASE_URL, LLM_MODEL
from app.hybrid_retrieval import hybrid_search, reciprocal_rank_fusion
from app.advanced_retrieval import advanced_retrieve
from app.reranking import rerank_documents


# Connect to Ollama using its OpenAI-compatible API.
client = OpenAI(
    base_url=f"{OLLAMA_BASE_URL}/v1",
    api_key="ollama",
)


def generate_multiple_queries(
    question: str,
    num_queries: int = 3,
) -> list[str]:
    """Generate focused search queries; the caller always retains the original."""
    prompt = f"""
You are an enterprise knowledge-base search assistant.

Break the user's question into distinct information requirements and
generate up to {num_queries} concise search queries.

Rules:
1. Cover only requirements explicitly mentioned or clearly implied.
2. Each query should cover a different requirement.
3. Preserve names, numbers, dates, conditions, and constraints.
4. Use terms likely to appear in enterprise policy documents.
5. Do not answer the question or introduce assumptions.
6. Return one query per line, without numbering or explanations.

User question:
{question}

Search queries:
"""

    response = client.chat.completions.create(
        model=LLM_MODEL,
        messages=[{"role": "user", "content": prompt}],
        temperature=0,
    )

    content = response.choices[0].message.content or ""
    queries = [
        re.sub(r"^\s*[-*\d.)]+\s*", "", line).strip()
        for line in content.splitlines()
        if line.strip()
    ]
    queries = [
        query for query in queries
        if query and query.lower() != question.lower()
    ]
    return list(dict.fromkeys(queries))[:num_queries]


def multi_query_retrieve(
    question: str,
    candidate_count: int = 10,
    top_k: int = 5,
    score_threshold: float | None = None,
) -> list[dict]:
    """Fuse alternative-query rankings, then rerank against the original question.

    The original question is used for Cross-Encoder scoring to avoid an additional
    generative rewrite changing the intent. If multi-query retrieval returns no
    accepted results, retry through the deterministic single-query path.
    """
    try:
        queries = generate_multiple_queries(question)
    except Exception:
        # Query expansion is an enhancement, not a dependency. Continue with
        # the original user query if the local chat model is temporarily unavailable.
        queries = []

    all_queries = list(dict.fromkeys([question] + queries))
    rankings: list[list[str]] = []
    document_lookup: dict[str, dict] = {}

    for query in all_queries:
        results = hybrid_search(query=query, top_k=candidate_count)
        ranking = []

        for result in results:
            document_id = result["id"]
            ranking.append(document_id)
            document_lookup[document_id] = result

        rankings.append(ranking)

    fused_scores = reciprocal_rank_fusion(rankings)
    ranked_ids = sorted(
        fused_scores,
        key=fused_scores.get,
        reverse=True,
    )[:candidate_count]

    candidates = []
    for document_id in ranked_ids:
        result = document_lookup[document_id].copy()
        result["multi_query_rrf_score"] = fused_scores[document_id]
        candidates.append(result)

    if candidates:
        # Rerank with the exact user question. A second LLM rewrite introduced
        # an unnecessary source of query drift and latency.
        ranked_results = rerank_documents(
            query=question,
            documents=candidates,
            top_k=len(candidates),
        )

        if score_threshold is not None:
            ranked_results = [
                result for result in ranked_results
                if result["rerank_score"] >= score_threshold
            ]

        if ranked_results:
            return ranked_results[:top_k]

    # A multi-query miss should not become a hard failure. Retry the original
    # question through the simpler retrieval path before abstaining.
    return advanced_retrieve(
        query=question,
        candidate_count=candidate_count,
        top_k=top_k,
        score_threshold=score_threshold,
    )


if __name__ == "__main__":
    question = "What is the expense claim deadline and approval process?"
    results = multi_query_retrieve(
        question=question,
        candidate_count=10,
        top_k=5,
        score_threshold=-5,
    )

    print("\nFinal retrieved documents:")
    for result in results:
        print("\nDocument:", result["document"])
        print("Source:", result["metadata"]["source"])
        print("Multi-query RRF score:", result.get("multi_query_rrf_score"))
        print("Rerank score:", result["rerank_score"])
