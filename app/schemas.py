"""
Pydantic schemas for the Agentic RAG API.

Defines:
1. QuestionRequest - incoming user question.
2. QuestionResponse - normal answer returned by /ask.
3. RetrievedChunk - individual retrieved evidence chunk.
4. EvaluationResponse - detailed response returned by /evaluate.
"""

from pydantic import BaseModel, Field


class QuestionRequest(BaseModel):
    """
    Validates the question received from the user.

    Used by:
        POST /ask
        POST /evaluate
    """

    question: str = Field(
        ...,
        min_length=1,
        description="Question asked by the user"
    )


class QuestionResponse(BaseModel):
    """
    Normal response returned to the user.

    Used by:
        POST /ask
    """

    answer: str = Field(
        ...,
        description="Generated answer from the RAG application"
    )

    sources: list[str] = Field(
        default_factory=list,
        description="Unique source filenames used to generate the answer"
    )


class RetrievedChunk(BaseModel):
    """
    Represents one retrieved passage from the knowledge base.

    Used by:
        EvaluationResponse

    Contains the actual evidence passed to the LLM.
    """

    chunk_id: str = Field(
        ...,
        description="Unique identifier of the retrieved chunk"
    )

    text: str = Field(
        ...,
        description="Actual retrieved text content"
    )

    source: str = Field(
        ...,
        description="Original source document filename"
    )

    rerank_score: float | None = Field(
        default=None,
        description="Cross-Encoder relevance score"
    )

    rrf_score: float | None = Field(
        default=None,
        description="Reciprocal Rank Fusion score"
    )


class EvaluationResponse(BaseModel):
    """
    Detailed response returned to the evaluation pipeline.

    Used by:
        POST /evaluate

    Includes the generated answer and the actual retrieved evidence.
    """

    answer: str = Field(
        ...,
        description="Generated answer from the RAG application"
    )

    sources: list[str] = Field(
        default_factory=list,
        description="Unique source filenames retrieved"
    )

    retrieval_strategy: str | None = Field(
        default=None,
        description="Retrieval strategy selected by the router"
    )

    retrieved_chunks: list[RetrievedChunk] = Field(
        default_factory=list,
        description="Actual retrieved chunks used as generation context"
    )