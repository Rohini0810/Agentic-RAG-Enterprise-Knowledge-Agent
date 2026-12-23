from app.multi_query_retrieval import multi_query_retrieve


def _candidate(document_id="1", score=4.9):
    return {
        "id": document_id,
        "document": "Professional development reimbursement is subject to manager approval.",
        "metadata": {"source": "employee_benefits.txt"},
        "rerank_score": score,
    }


def test_threshold_filters_irrelevant_documents(monkeypatch):
    candidates = [
        _candidate("1", 4.9),
        {
            "id": "2",
            "document": "Employees receive health insurance.",
            "metadata": {"source": "employee_benefits.txt"},
            "rerank_score": -10.0,
        },
    ]

    monkeypatch.setattr(
        "app.multi_query_retrieval.generate_multiple_queries",
        lambda question: [],
    )
    monkeypatch.setattr(
        "app.multi_query_retrieval.hybrid_search",
        lambda **kwargs: candidates,
    )
    monkeypatch.setattr(
        "app.multi_query_retrieval.rerank_documents",
        lambda **kwargs: candidates,
    )

    results = multi_query_retrieve(
        question="What is the professional development reimbursement approval process?",
        top_k=3,
        score_threshold=-5,
    )

    assert len(results) == 1
    assert results[0]["id"] == "1"


def test_none_threshold_disables_filtering(monkeypatch):
    candidates = [_candidate("1", 4.9), _candidate("2", -10.0)]

    monkeypatch.setattr(
        "app.multi_query_retrieval.generate_multiple_queries",
        lambda question: [],
    )
    monkeypatch.setattr(
        "app.multi_query_retrieval.hybrid_search",
        lambda **kwargs: candidates,
    )
    monkeypatch.setattr(
        "app.multi_query_retrieval.rerank_documents",
        lambda **kwargs: candidates,
    )

    results = multi_query_retrieve(
        question="Test question",
        top_k=3,
        score_threshold=None,
    )

    assert len(results) == 2


def test_cross_encoder_receives_original_question(monkeypatch):
    question = "What is the annual reimbursement limit and approval process?"
    candidate = _candidate()
    captured = {}

    monkeypatch.setattr(
        "app.multi_query_retrieval.generate_multiple_queries",
        lambda value: [],
    )
    monkeypatch.setattr(
        "app.multi_query_retrieval.hybrid_search",
        lambda **kwargs: [candidate],
    )

    def fake_rerank(**kwargs):
        captured.update(kwargs)
        return kwargs["documents"]

    monkeypatch.setattr(
        "app.multi_query_retrieval.rerank_documents",
        fake_rerank,
    )

    results = multi_query_retrieve(
        question=question,
        score_threshold=None,
    )

    assert results
    assert captured["query"] == question


def test_empty_multi_query_results_fall_back_to_single_query(monkeypatch):
    fallback = [_candidate()]
    captured = {}

    monkeypatch.setattr(
        "app.multi_query_retrieval.generate_multiple_queries",
        lambda question: [],
    )
    monkeypatch.setattr(
        "app.multi_query_retrieval.hybrid_search",
        lambda **kwargs: [],
    )

    def fake_fallback(**kwargs):
        captured.update(kwargs)
        return fallback

    monkeypatch.setattr(
        "app.multi_query_retrieval.advanced_retrieve",
        fake_fallback,
    )

    results = multi_query_retrieve(
        question="What is the annual reimbursement limit?",
        candidate_count=10,
        top_k=5,
        score_threshold=-5,
    )

    assert results == fallback
    assert captured == {
        "query": "What is the annual reimbursement limit?",
        "candidate_count": 10,
        "top_k": 5,
        "score_threshold": -5,
    }


def test_query_generation_failure_uses_original_question(monkeypatch):
    candidate = _candidate()
    seen_queries = []

    def fail_query_generation(question):
        raise RuntimeError("Local query model unavailable")

    def fake_hybrid_search(query, top_k):
        seen_queries.append(query)
        return [candidate]

    monkeypatch.setattr(
        "app.multi_query_retrieval.generate_multiple_queries",
        fail_query_generation,
    )
    monkeypatch.setattr(
        "app.multi_query_retrieval.hybrid_search",
        fake_hybrid_search,
    )
    monkeypatch.setattr(
        "app.multi_query_retrieval.rerank_documents",
        lambda **kwargs: kwargs["documents"],
    )

    results = multi_query_retrieve(
        question="What is the annual reimbursement limit?",
        score_threshold=None,
    )

    assert results
    assert seen_queries == ["What is the annual reimbursement limit?"]


def test_all_candidates_filtered_fall_back_to_single_query(monkeypatch):
    candidate = _candidate(score=-9.0)
    fallback = [_candidate(score=2.0)]

    monkeypatch.setattr(
        "app.multi_query_retrieval.generate_multiple_queries",
        lambda question: [],
    )
    monkeypatch.setattr(
        "app.multi_query_retrieval.hybrid_search",
        lambda **kwargs: [candidate],
    )
    monkeypatch.setattr(
        "app.multi_query_retrieval.rerank_documents",
        lambda **kwargs: [candidate],
    )
    monkeypatch.setattr(
        "app.multi_query_retrieval.advanced_retrieve",
        lambda **kwargs: fallback,
    )

    results = multi_query_retrieve(
        question="What is the annual reimbursement limit?",
        score_threshold=-5,
    )

    assert results == fallback
