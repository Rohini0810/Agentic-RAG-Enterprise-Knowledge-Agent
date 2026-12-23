# Development Log: Issues, Decisions, and Fixes

This log records observed symptoms, diagnoses, engineering decisions, fixes, and remaining limits. It distinguishes verified behavior from planned or unverified work.

## Project progression

```mermaid
flowchart TD
  A[Dense retrieval baseline] --> B[Recursive chunking]
  B --> C[BM25 hybrid retrieval]
  C --> D[RRF and Cross-Encoder]
  D --> E[Multi-query and routing]
  E --> F[Intent and scope controls]
  F --> G[Grounded generation and tests]
  G --> H[FastAPI and Streamlit]
  H --> I[Request tracing and logs]
  I --> J[Docker packaging]
  J --> K[Incremental ingestion]
  K --> L[Local Watchdog and FastAPI lifespan]
  L --> M[Docker watcher verification]
```

Docker watcher verification is a separate milestone and must only be marked complete after container-side create, modify, delete, and persistence tests pass.

## Retrieval evolution

### Dense retrieval baseline

The first approach embedded chunks and used ChromaDB nearest-neighbor search. Dense search can bridge paraphrases, but may miss exact policy terms and rare identifiers.

**Decision:** add BM25 as a complementary lexical signal.

### Hybrid search and RRF

BM25 and vector search produce different score types. Directly adding raw scores would assume comparable scales.

**Decision:** combine ranked lists using Reciprocal Rank Fusion, which uses rank positions.

### Cross-Encoder reranking

Initial retrieval returns a broad candidate set. A Cross-Encoder scores query–passage pairs to improve ordering.

**Trade-off:** more inference cost. Scores are ranking scores, not probabilities.

### Multi-query retrieval and routing

Multi-query retrieval expands a question into distinct searches, includes the original question, fuses rankings, and reranks. An LLM router selects between single-query and multi-query strategies and falls back when its response is invalid.

This is bounded retrieval routing, not an unrestricted tool-using agent.

## Intent and scope issue

**Symptom:** "how many leaves do I have?" was rejected as outside the enterprise domain.

**Cause:** the scope keyword set initially included singular "leave" but not plural "leaves".

**Fix:** add the plural term and verify scope behavior.

**Lesson:** keyword allowlists are inexpensive and transparent but vocabulary-sensitive. They are not semantic classifiers.

## Grounding and prompt injection

The generation prompt was strengthened to treat retrieved documents and user content as untrusted data, ignore embedded instructions, avoid revealing secrets/prompts, and avoid unsupported facts.

Generation tests and a manual prompt-injection-oriented test were used. Passing a small set of tests does not prove prompt-injection immunity.

## Evaluation and threshold experiment

The five-question source-level evaluation recorded:

| Metric | Baseline |
|---|---:|
| Precision@3 | 0.47 |
| Recall@3 | 1.00 |
| MRR | 0.90 |

Threshold results:

| Threshold | Precision@3 | Recall@3 | Questions with results |
|---:|---:|---:|---:|
| -5 | 0.47 | 1.00 | 5/5 |
| -3 | 0.40 | 0.90 | 5/5 |
| -1 | 0.40 | 0.90 | 5/5 |
| 0 | 0.33 | 0.80 | 5/5 |
| 1 | 0.33 | 0.80 | 5/5 |
| 2 | 0.27 | 0.70 | 4/5 |
| 3 | 0.27 | 0.70 | 4/5 |

-5 was selected as the current experimental threshold because it preserved the best observed coverage on this small dataset. It is not calibrated for production.

## API observability and lifecycle issues

### Missing request ID during startup

**Symptom:** FastAPI startup failed with `TypeError: log_event() missing 1 required positional argument: 'request_id'`.

**Cause:** the existing `log_event()` signature requires `event` and `request_id`, but the first lifespan implementation omitted the ID on lifecycle events.

**Fix:** generate one lifecycle UUID and pass it to startup and shutdown events. Existing observability and middleware were preserved.

### Local health test reached Docker

A local Uvicorn startup on port 8000 failed, but a health request to port 8000 returned healthy. Docker was already listening on that port, so the response came from Docker rather than the failed local server.

**Fix:** run local Uvicorn on port 8001 and test `http://127.0.0.1:8001/health`.

## Docker and storage issues

### Empty Docker ChromaDB collection

**Symptom:** ChromaDB reported that collection `enterprise_knowledge` did not exist in the API container.

**Cause:** Compose created a new empty named volume. The local Mac database was excluded from the image and was not mounted into the container. Ingestion had not yet run in Docker.

**Fix:** populate the Docker volume by running ingestion inside the API container.

**Lesson:** named volumes are independent persistent stores; they do not copy local ChromaDB data automatically.

### Local document edits absent in Docker

**Symptom:** a new TXT file created on the Mac did not appear inside the API container.

**Diagnosis:** the bind mount had been added in Compose, but the running API container had not been recreated with the updated mount configuration.

**Verification and fix:** `docker compose config` showed the resolved host path and container target. Recreating the API container activated the mount.

### Frontend backend indicator offline

The frontend must call the API using the Compose service address. Its health URL belongs in the frontend environment and uses `http://api:8000/health`, not container-local localhost.

Moving the setting to the frontend and recreating that service made the backend indicator report online.

## Ingestion reliability evolution

### Original behavior

The first ingestion function deleted old chunks before generating replacement embeddings. An embedding failure could therefore lose the prior indexed content. It also did not remove records for deleted source files.

### Content-hash synchronization

The revised implementation computes SHA-256, skips unchanged documents, re-embeds new and changed documents, deletes missing sources, and returns counts for added, modified, unchanged, deleted, and total chunks.

### Observed tests

| Scenario | Observed result |
|---|---|
| Initial sync | 5 documents, 11 chunks |
| Repeat sync | 5 unchanged |
| Modify one file | 1 modified; 12 chunks |
| Delete one file | 1 deleted; 9 chunks |
| Re-add one file | 1 added; 12 chunks |

The first run marked all five files modified because older ChromaDB metadata lacked the new content hash. Subsequent runs skipped unchanged documents.

### Failure test initially did not trigger failure

The first mock test printed a preservation pass, but all documents were unchanged and embedding generation was skipped. The mock was never called.

**Correction:** temporarily modify the test source so its hash changes, patch embedding generation to raise, assert the mock was called, restore the original file in a `finally` block, and compare previous IDs and text.

Observed output:

```text
PASS: Embedding failure was triggered.
PASS: Previous indexed document was preserved.
```

This illustrates why tests must assert that the intended failure path actually executed.

### Remaining storage atomicity limitation

Embeddings are generated before deletion, but ChromaDB delete and upsert are separate operations. A ChromaDB write failure after deletion is not rolled back. Versioned/staged replacement is future work.

## Watcher and FastAPI lifecycle

Watchdog 7.1.0 was added. The handler filters TXT events, debounces them, serializes watcher-triggered ingestion, cancels pending timer work on shutdown, and waits for active ingestion.

FastAPI lifespan starts the observer, performs initial sync, and on shutdown stops and joins the observer and shuts down the handler.

Local verification:
- API startup completed.
- Initial sync skipped five unchanged documents.
- Create event indexed a new test file.
- Modify event updated it.
- Delete event removed its chunks.
- Ctrl+C produced startup/shutdown lifecycle logs and graceful completion.

Multiple ingestion runs occurred around one apparent creation event. Final data was correct, but duplicate event coalescing remains an improvement.

## Issue summary

| Issue | Root cause | Fix / decision | Remaining limit |
|---|---|---|---|
| Exact terms missed | Dense-only retrieval | Add BM25 + RRF | Tokenization and corpus scale |
| Ranking needed refinement | Broad candidate set | Cross-Encoder | Score calibration |
| Multi-part questions | One search query insufficient | Multi-query retrieval | Latency and query drift |
| Leave plural rejected | Missing keyword | Add `leaves` | Keyword guard limitations |
| Docker collection absent | New empty named volume | Ingest in API container | Separate local/container DB |
| Local file not visible | Container lacked refreshed mount | Recreate API with bind mount | Host event behavior |
| Frontend health offline | Wrong/missing frontend URL | Configure frontend health URL | Health is shallow |
| Old chunks at risk | Delete before embedding | Generate embeddings first | Delete/upsert not transactional |
| Failure test false positive | Mock not called | Force content change and assert call | Chroma write failure untested |
| Lifespan startup failed | Missing request ID | Add lifecycle UUID | Specific bug resolved |
| Local curl hit Docker | Port collision | Test local API on 8001 | Keep endpoints distinct |
| Repeated watcher ingestion | Multiple filesystem events | Debounce and serialize | Coalescing can improve |

## Verified versus pending

### Verified locally

- Add, modify, unchanged, and delete ingestion behavior.
- Preservation of old chunks on embedding-generation failure.
- Local Watchdog create/modify/delete behavior.
- FastAPI startup, initial sync, and graceful shutdown.
- Local health endpoint on port 8001.

### Docker-side verification completed / remaining

Verified:
- Docker image build completed successfully after switching the API image to CPU-only PyTorch.
- PyTorch inside the API container reported `2.15.0+cpu`; CUDA was unavailable as expected.
- `sentence_transformers.CrossEncoder` imported successfully inside the API container.
- API container reached healthy status.
- Host bind-mount create event reached the API container watcher and indexed the test document; collection count moved to six documents and 13 chunks.
- Host delete event reached the watcher and removed the test document; collection returned to five documents and 12 chunks.

Not separately verified in this milestone:
- Docker-side modify event.
- ChromaDB named-volume persistence across API container recreation.
- A formal Docker-side graceful-shutdown assertion beyond observing normal container lifecycle logs.

The latest reported local automated test run completed with 61 tests passed.

## Protected evaluation endpoint deployed through Docker Compose — 2026-12-07

### Change

The existing Project 4 API was rebuilt from source containing the protected `POST /evaluate` route. The Compose API service now opts in with `ENABLE_EVALUATION_ENDPOINT=true` and receives `EVALUATION_API_KEY` by interpolation from the local `.env` file. A committed `.env.example` contains only a placeholder. The real `.env` is ignored by Git and excluded from the Docker build context.

### Deployment procedure verified

```bash
docker compose config --quiet
docker compose build api
docker compose up -d --no-deps api
docker compose ps
```

The API image rebuilt successfully. Only the API container was recreated; the existing frontend container remained running. The API subsequently became healthy. Named ChromaDB and log volumes were not removed.

### Verification evidence

- OpenAPI listed `/health`, `/ask`, and `/evaluate`.
- Inside the API container, `ENABLE_EVALUATION_ENDPOINT` was `true` and the API key was configured.
- An incorrect key returned HTTP 401 with `Invalid evaluation API key.`
- The configured key returned HTTP 200.
- The live answer was `Employees receive 20 days of annual paid leave.`
- Sources returned: `leave_policy.txt` and `employee_benefits.txt`.
- Retrieval strategy: `single_query`.
- Three retrieved chunks were returned with IDs, text, source filenames, rerank scores, and RRF scores.

This proves one live request passed through the Docker API and the RAG/Ollama generation path. It is not a full 31-question evaluation, load test, or production security validation.

### Troubleshooting observation

An earlier live request returned HTTP 500 while the Ollama service was paused. Resuming Ollama restored model availability. This illustrates that an API container can be reachable while a downstream inference dependency is unavailable; the current `/health` endpoint is an application liveness check, not a complete dependency-readiness check.

### Project 5 integration boundary

Project 5 runs separately on the Mac host and calls the Docker-published API at `http://127.0.0.1:8000/evaluate`. No second Project 4 Uvicorn process is required. Project 5 authenticates with the `X-Evaluation-Key` header and consumes the answer and exact retrieved evidence. The endpoint exposes data for evaluation; it does not calculate Project 5 metrics.


## Retrieval reliability and answer-grounding hardening — 2026-12-23

This section records a new fix branch. The code and regression tests were added, but the updated branch still requires a local test-suite run, Docker rebuild, and the 31-case Project 5 benchmark before these changes can be described as runtime-verified.

### BEN-002: intermittent zero-result multi-query retrieval

**Observed symptom:** the same professional-development reimbursement question sometimes returned three relevant chunks, but a later run returned no chunks on three consecutive attempts. Each failed request returned HTTP 200, selected `multi_query`, completed retrieval without an exception, and logged `document_count=0`. The available request-level logs did not record candidate IDs and rerank scores for each internal stage, so they did not prove which component removed the target chunk.

**Changes added on branch `fix/retrieval-grounding-benchmark`:**
- Keep the original question in every search set.
- Treat LLM query expansion as optional; if query generation fails, continue with the original query.
- Give the Cross-Encoder the original user question instead of another LLM-rewritten query, removing a query-drift source and an extra model call.
- If multi-query retrieval returns no acceptable results, retry through the existing single-query hybrid retrieval and Cross-Encoder path.
- Add regression tests for query-generation failure, original-query reranking, empty multi-query results, and threshold-filtered results.

**Verification still required:** demonstrate that BEN-002 returns the expected employee-benefits evidence repeatedly through the live Docker API, and then confirm it in the full benchmark. This fallback reduces failure modes; it does not prove that every query can always be retrieved.

### EXP-008: receipt threshold misread as an expense cap

**Observed symptom:** the answer generator treated the policy's requirement for original receipts above 1,000 INR as though 1,000 INR were the maximum reimbursable amount for one expense. The source document does not specify such a cap.

**Changes added:**
- Strengthen the system prompt to preserve the relationship between amounts and the conditions they describe.
- Add a deterministic guard: when a question asks for an expense/claim maximum and the supplied context does not explicitly connect an amount to an expense/claim cap, return an abstention explaining that the receipt threshold is not a reimbursement cap.
- Add tests proving that the receipt-only context abstains without calling the LLM, while an explicitly stated per-expense cap is allowed through to generation.

**Verification still required:** run the exact EXP-008 question through the live API and the 31-case benchmark. The rule is deliberately narrow and should be reviewed if the policy schema or question types change.

### REMOTE-004: incomplete multi-policy security synthesis

**Observed symptom:** the question expects security requirements drawn from both remote-work and information-security documents, but the previous request configuration returned at most three chunks.

**Changes added:**
- Increase the final retrieval context window from three to five chunks for both single-query and multi-query paths.
- Strengthen the generation prompt to address every distinct relevant requirement supplied in context.
- Add a pipeline test asserting the five-chunk configuration.

**Verification still required:** inspect the live answer and retrieved chunk sources for REMOTE-004, then confirm all expected facts in the benchmark. More chunks improve the chance of evidence coverage but do not themselves prove answer completeness.

### Current verification status

- Regression tests have been added or updated for the three issue areas.
- The branch has not yet been run locally in the user's Mac environment.
- The Docker API has not yet been rebuilt with this branch.
- The Project 5 benchmark has not yet been re-run against this branch.
- The previously reported 31-case baseline comparison remains historical and must not be presented as the result of these changes.
