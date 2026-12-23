"""Regression test: failed re-indexing must preserve the previous ChromaDB records."""

import chromadb
import pytest

from app import ingestion


def test_embedding_failure_preserves_old_document(tmp_path, monkeypatch):
    """Exercise the failure path in an isolated temporary document store."""
    documents_dir = tmp_path / "documents"
    documents_dir.mkdir()
    database_dir = tmp_path / "chroma"
    document_path = documents_dir / "employee_benefits.txt"

    original_content = (
        "Full-time employees are eligible for company-sponsored health insurance. "
        "Employees may participate in the company's retirement savings program."
    )
    document_path.write_text(original_content, encoding="utf-8")

    monkeypatch.setattr(ingestion, "DOCUMENTS_PATH", str(documents_dir))
    monkeypatch.setattr(ingestion, "CHROMA_PATH", str(database_dir))
    monkeypatch.setattr(ingestion, "COLLECTION_NAME", "ingestion_failure_test")

    # Seed the initial index without requiring a running Ollama service.
    monkeypatch.setattr(
        ingestion,
        "generate_embedding",
        lambda chunk: [0.1, 0.2, 0.3],
    )
    ingestion.ingest_documents()

    client = chromadb.PersistentClient(path=str(database_dir))
    collection = client.get_collection(name="ingestion_failure_test")
    before = collection.get(
        where={"source": "employee_benefits.txt"},
        include=["documents", "metadatas"],
    )

    assert before["ids"], "The initial document was not indexed."
    old_ids = set(before["ids"])
    old_documents = dict(zip(before["ids"], before["documents"]))

    # Change the file so ingestion must attempt to generate new embeddings.
    document_path.write_text(
        original_content + "\nTemporary failure-test content.",
        encoding="utf-8",
    )

    with monkeypatch.context() as scoped:
        from unittest.mock import patch

        with patch(
            "app.ingestion.generate_embedding",
            side_effect=RuntimeError("Simulated embedding failure"),
        ) as mock_embedding:
            with pytest.raises(
                RuntimeError,
                match="Simulated embedding failure",
            ):
                ingestion.ingest_documents()

            assert mock_embedding.called, "The simulated embedding failure was not triggered."

    after = collection.get(
        where={"source": "employee_benefits.txt"},
        include=["documents", "metadatas"],
    )

    new_ids = set(after["ids"])
    new_documents = dict(zip(after["ids"], after["documents"]))

    assert old_ids == new_ids, "Existing chunk IDs were changed."
    assert old_documents == new_documents, "Existing document content was lost."
