from app.rag_pipeline import ask_question


def test_ask_question_generates_answer(monkeypatch):
    """Test the single-query retrieval path and answer generation."""
    retrieved_documents = [
        {
            "document": "Employees receive 20 days of annual leave.",
            "metadata": {"source": "leave_policy.txt"},
            "rerank_score": 4.5,
        },
        {
            "document": "Leave requests require manager approval.",
            "metadata": {"source": "leave_policy.txt"},
            "rerank_score": 3.2,
        },
    ]

    monkeypatch.setattr(
        "app.rag_pipeline.decide_retrieval_strategy",
        lambda question: {
            "strategy": "single_query",
            "reason": "One information requirement",
        },
    )
    monkeypatch.setattr(
        "app.rag_pipeline.advanced_retrieve",
        lambda **kwargs: retrieved_documents,
    )
    monkeypatch.setattr(
        "app.rag_pipeline.generate_answer",
        lambda question, context: "Employees receive 20 days of annual leave.",
    )

    response = ask_question("How many annual leave days do employees receive?")

    assert response["answer"] == (
        "Employees receive 20 days of annual leave."
    )
    assert response["sources"] == ["leave_policy.txt"]


def test_ask_question_handles_empty_retrieval(monkeypatch):
    """Test that the pipeline handles empty multi-query results."""
    monkeypatch.setattr(
        "app.rag_pipeline.decide_retrieval_strategy",
        lambda question: {
            "strategy": "multi_query",
            "reason": "Multiple information requirements",
        },
    )
    monkeypatch.setattr(
        "app.rag_pipeline.multi_query_retrieve",
        lambda **kwargs: [],
    )

    def fail_if_called(*args, **kwargs):
        raise AssertionError("LLM should not be called for empty retrieval")

    monkeypatch.setattr("app.rag_pipeline.generate_answer", fail_if_called)

    response = ask_question("What is the company policy for an unknown topic?")

    assert response["answer"] == "I couldn't find relevant information."
    assert response["sources"] == []


def test_ask_question_uses_expanded_context_window(monkeypatch):
    """Keep enough ranked chunks for multi-policy synthesis."""
    captured_arguments = {}

    def fake_retrieve(**kwargs):
        captured_arguments.update(kwargs)
        return [
            {
                "document": "Employees receive 20 days of annual leave.",
                "metadata": {"source": "leave_policy.txt"},
                "rerank_score": 4.5,
            }
        ]

    monkeypatch.setattr(
        "app.rag_pipeline.decide_retrieval_strategy",
        lambda question: {
            "strategy": "multi_query",
            "reason": "Multiple information requirements",
        },
    )
    monkeypatch.setattr("app.rag_pipeline.multi_query_retrieve", fake_retrieve)
    monkeypatch.setattr(
        "app.rag_pipeline.generate_answer",
        lambda question, context: "20 days.",
    )

    ask_question("What is the expense claim deadline and approval process?")

    assert captured_arguments["score_threshold"] == -5
    assert captured_arguments["candidate_count"] == 10
    assert captured_arguments["top_k"] == 5


def test_single_query_also_keeps_expanded_context_window(monkeypatch):
    captured_arguments = {}

    def fake_retrieve(**kwargs):
        captured_arguments.update(kwargs)
        return [
            {
                "document": "Remote workers must use company-approved devices.",
                "metadata": {"source": "remote_work_policy.txt"},
                "rerank_score": 4.5,
            }
        ]

    monkeypatch.setattr(
        "app.rag_pipeline.decide_retrieval_strategy",
        lambda question: {
            "strategy": "single_query",
            "reason": "One broad requirement with several policy details",
        },
    )
    monkeypatch.setattr("app.rag_pipeline.advanced_retrieve", fake_retrieve)
    monkeypatch.setattr(
        "app.rag_pipeline.generate_answer",
        lambda question, context: "Use approved devices.",
    )

    ask_question("What security requirements apply to remote work?")

    assert captured_arguments["candidate_count"] == 10
    assert captured_arguments["top_k"] == 5
