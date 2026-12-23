# Retrieval Evaluation and Experiments

## Objective and scope

The current evaluation asks whether retrieval returns chunks whose source files are labelled relevant. It does not measure generated-answer correctness, faithfulness, completeness, or user satisfaction.

## Dataset

`data/evaluation_dataset.json` contains five questions and expected source filenames.

| Topic | Expected sources |
|---|---|
| Annual leave entitlement | `leave_policy.txt`, `employee_benefits.txt` |
| Remote-work security | `remote_work_policy.txt`, `security_policy.txt` |
| Expense deadline and approval | `expense_policy.txt` |
| Employee benefits | `employee_benefits.txt` |
| Security practices | `security_policy.txt` |

The data is synthetic and manually labelled. It is a development smoke/evaluation set, not a representative enterprise benchmark.

## Evaluation workflow

```mermaid
flowchart TD
  A[Load evaluation dataset] --> B[For each question]
  B --> C[Run multi-query retrieval]
  C --> D[Ranked chunks]
  D --> E[Convert chunks to unique source names]
  E --> F[Compare with relevant source labels]
  F --> P[Precision@3]
  F --> R[Recall@3]
  F --> M[Reciprocal Rank]
  P --> AGG[Aggregate]
  R --> AGG
  M --> AGG
  AGG --> OUT[Print summary]
```

The runner is `app/evaluate_retrieval.py`; metric functions are in `app/evaluation.py`.

## Protected evaluation endpoint

The API also exposes `POST /evaluate` for an external evaluation client, such as a Project 5 harness, to obtain an answer together with the evidence used to produce it. This endpoint does not calculate evaluation metrics. The local `app/evaluate_retrieval.py` workflow remains a separate source-level retrieval evaluator.

Enable it in the API process environment:

```bash
ENABLE_EVALUATION_ENDPOINT=true
EVALUATION_API_KEY=replace-with-a-long-random-value
```

`ENABLE_EVALUATION_ENDPOINT` defaults to `false`; `EVALUATION_API_KEY` defaults to an empty string. Even when the feature flag is enabled, an empty key makes the route unavailable with HTTP 503. A client must send the configured key using `X-Evaluation-Key`.

Request:

```http
POST /evaluate
Content-Type: application/json
X-Evaluation-Key: YOUR_EVALUATION_API_KEY

{"question":"How many annual leave days do employees receive?"}
```

Successful response shape (values are illustrative):

```json
{
  "answer": "Generated answer based on the retrieved evidence.",
  "sources": ["leave_policy.txt"],
  "retrieval_strategy": "single_query",
  "retrieved_chunks": [
    {
      "chunk_id": "leave_policy.txt_0",
      "text": "Example retrieved passage passed into answer generation.",
      "source": "leave_policy.txt",
      "rerank_score": 2.71,
      "rrf_score": 0.0325
    }
  ]
}
```

The returned chunks are the exact selected texts joined to form generation context. Each item includes its chunk ID, source filename, Cross-Encoder `rerank_score`, and RRF score (`rrf_score`; for multi-query retrieval this is the multi-query fusion score). The response may contain an empty chunk list when the pipeline short-circuits or retrieval finds no matches. The retrieval strategy may then be null.

The endpoint follows the same intent, scope, and retrieval pipeline as `/ask`: an LLM router selects `single_query` or `multi_query`; both paths use dense vector and BM25 retrieval, RRF fusion, and Cross-Encoder reranking. The active pipeline requests 10 candidates, applies the experimental rerank threshold `-5`, and returns up to 5 chunks. Multi-query mode generates alternative queries, includes the original, fuses the resulting hybrid rankings, and reranks using the original question. If query expansion fails or multi-query retrieval returns no accepted candidates, the application retries using single-query retrieval on the original question. A score is a ranking signal, not a probability.

The source-level metrics below are historical results from the earlier three-chunk configuration. They are not results for the current five-chunk recovery configuration. Re-run the Project 5 benchmark after deploying the updated API before reporting refreshed performance.

Error responses from the endpoint's access checks:

| Status | Detail | Cause |
|---|---|---|
| 404 | `Evaluation endpoint is disabled.` | Feature flag is false or unset (checked first) |
| 503 | `Evaluation API key is not configured.` | Feature flag is true but key is empty |
| 401 | `Invalid evaluation API key.` | Header is missing or does not match |

Invalid request bodies use FastAPI/Pydantic's standard HTTP 422 validation response.

### Project 5 integration

A separate Project 5 evaluation client can send questions to this endpoint, then compare the returned answer and exact evidence with its own expected answers, labels, or scoring process. The endpoint does not implement that client, accept a dataset upload, or calculate answer-quality metrics.

For the local Docker Compose deployment, the `api` service opts in with `ENABLE_EVALUATION_ENDPOINT=true` and receives `EVALUATION_API_KEY` from the local, Git-ignored `.env` file. The repository includes `.env.example` as a placeholder template; it does not contain a real key. After changing API source or runtime configuration, rebuild the API image and recreate only that service:

```bash
cp .env.example .env
# Replace the placeholder in .env with a locally generated secret.
docker compose config --quiet
docker compose build api
docker compose up -d --no-deps api
```

See [Docker Operations](docker-operations.md#14-enable-and-verify-the-protected-evaluation-endpoint) for secret setup, OpenAPI verification, authentication checks, and troubleshooting.

A live Docker integration smoke test was verified on December 7, 2026. The running API listed `/health`, `/ask`, and `/evaluate`; the container reported the endpoint enabled and the key configured. An incorrect key returned HTTP 401. The configured key returned HTTP 200 for the annual-leave question, with answer `Employees receive 20 days of annual paid leave.`, sources `leave_policy.txt` and `employee_benefits.txt`, strategy `single_query`, and three retrieved chunks. This is one real request, not the Project 5 31-case benchmark, a load test, or a production security assessment.

### Security limitations

The key comparison is a basic internal/development safeguard only. It is not user authentication, authorization, rate limiting, tenant isolation, or production secret management. Keep the endpoint off unless needed, keep the key out of source control, and restrict network access. Evaluation responses expose retrieved document text; that context may be sensitive. Do not enable this route over untrusted networks or with confidential documents without appropriate access controls and a security review.

## Metrics

### Precision@K

`relevant retrieved items in top K / K`

Measures how much of the returned top-K list is relevant. The current implementation uses K as the denominator even when fewer than K unique sources are returned.

### Recall@K

`relevant retrieved items in top K / total relevant items`

Measures how much of the known relevant source set was recovered.

### Reciprocal Rank

`1 / rank of first relevant result`, or zero if none appears.

### Mean Reciprocal Rank

Average reciprocal rank across all questions.

## Recorded baseline

| Metric | Result |
|---|---:|
| Precision@3 | 0.47 |
| Recall@3 | 1.00 |
| MRR | 0.90 |

On this five-question set, Recall@3 of 1.00 means all labelled relevant source files appeared within the top three source positions. Precision@3 of 0.47 indicates some returned positions were not labelled relevant. MRR of 0.90 indicates the first relevant source generally ranked near the top.

These are recorded development observations, not a guarantee on other corpora.

## Cross-Encoder threshold experiment

Thresholds tested: `-5, -3, -1, 0, 1, 2, 3`.

| Threshold | Precision@3 | Recall@3 | Questions with results |
|---:|---:|---:|---:|
| -5 | 0.47 | 1.00 | 5/5 |
| -3 | 0.40 | 0.90 | 5/5 |
| -1 | 0.40 | 0.90 | 5/5 |
| 0 | 0.33 | 0.80 | 5/5 |
| 1 | 0.33 | 0.80 | 5/5 |
| 2 | 0.27 | 0.70 | 4/5 |
| 3 | 0.27 | 0.70 | 4/5 |

The higher thresholds removed candidates but also removed relevant sources. -5 retained the best observed coverage on this dataset and is the experimental threshold currently passed by the RAG pipeline.

A Cross-Encoder score is not a probability. This threshold is not calibrated for a different corpus, model, or workload.

## Reproduce

Ensure Ollama models are available and the configured ChromaDB collection has been ingested.

```bash
python -m app.evaluate_retrieval
python -m app.threshold_experiment
```

Results can change if model versions, source files, chunking, or dependencies change.

## What is not measured

- Answer factuality and faithfulness.
- Citation entailment at chunk/page level.
- Completeness for multi-part questions.
- Prompt-injection robustness.
- Latency distributions on representative traffic.
- Token usage and cost.
- User satisfaction.
- Performance on a large, diverse, frequently changing corpus.

## Recommended evaluation evolution

1. Expand queries with paraphrases, ambiguous and multi-part questions, and out-of-domain questions.
2. Add documents and source relevance annotations.
3. Compare dense-only, BM25-only, hybrid, and reranked retrieval.
4. Preserve per-query results and dataset/model/config versions.
5. Add human or model-assisted answer correctness and faithfulness review.
6. Build adversarial prompt-injection tests.
7. Measure cold-start and warm latency separately.
8. Use a representative corpus before calibrating relevance thresholds.

A metric on five questions demonstrates behavior on those questions only. It is not evidence of production readiness.
