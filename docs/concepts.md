# Concepts and Engineering Decisions

This guide explains the concepts used by the application, why they matter, how they work together, and the trade-offs they introduce.

## 1. Retrieval-Augmented Generation

A language model does not automatically know the current contents of a private enterprise policy folder. RAG retrieves external evidence at query time and provides it to the model as context.

```mermaid
flowchart LR
  Q[Question] --> R[Retrieve relevant passages]
  KB[(Knowledge base)] --> R
  R --> C[Context]
  Q --> P[Prompt]
  C --> P
  P --> L[Language model]
  L --> A[Grounded answer]
```

RAG does not fine-tune the model. It supplies information at inference time. It can reduce unsupported responses, but cannot guarantee correctness: retrieval can miss evidence, documents can be wrong, and a model can misinterpret context.

## 2. Chunking and overlap

Chunking divides documents into smaller passages so retrieval can target relevant sections rather than entire files. The project uses LangChain's recursive character splitter with 300-character target chunks and 50-character overlap.

The splitter tries paragraph breaks, line breaks, sentence boundaries, spaces, and finally smaller character splits. This prefers natural boundaries where possible.

Overlap repeats neighboring text across adjacent chunks. It can preserve context when a sentence or condition crosses a boundary.

Trade-offs:
- Small chunks can improve focus but lose surrounding meaning.
- Large chunks preserve context but can introduce irrelevant text and consume more prompt tokens.
- More overlap improves continuity but increases storage and duplicate content.
- Character count is not token count.

The current settings are experimental project choices, not universal best practices.

## 3. Embeddings and vector search

An embedding model maps text into a numerical vector. Semantically related text may be close in the model's vector space.

The project uses `nomic-embed-text` through Ollama. Ingestion embeds document chunks; query-time retrieval embeds the user's question and asks ChromaDB for nearby vectors.

```mermaid
flowchart TD
  DOC[Document chunk] --> E1[Embedding model]
  E1 --> V1[Document vector]
  V1 --> DB[(ChromaDB)]
  Q[Question] --> E2[Same embedding model]
  E2 --> V2[Query vector]
  V2 --> SEARCH[Nearest-neighbor search]
  DB --> SEARCH
  SEARCH --> C[Candidate chunks]
```

Document and query vectors must use a compatible embedding space. Changing embedding models generally requires re-embedding the corpus. An embedding is not an answer, class label, or probability of correctness.

## 4. Dense retrieval (embedding / Bi-Encoder-style retrieval)

Dense retrieval represents text as numerical vectors (embeddings). In this project, document chunks are embedded during ingestion using `nomic-embed-text`; the user question is embedded at query time. ChromaDB compares the query vector with the stored document vectors and returns nearby candidates.

The query and each document are encoded independently. This is the key idea behind a Bi-Encoder-style retrieval path:

```mermaid
flowchart LR
  Q[Question] --> QE[Embedding model]
  QE --> QV[Query vector]
  D[Document chunk] --> DE[Embedding model]
  DE --> DV[Stored document vector]
  QV --> SIM[Vector similarity]
  DV --> SIM
  SIM --> R[Dense ranking]
```

Document vectors can be computed once and reused for many queries. This makes dense retrieval efficient over a large indexed corpus. It can bridge paraphrases, such as a question asking "Can I work from home?" and a policy passage referring to "remote work arrangements."

Limitations:
- Similarity depends on the embedding model and its representation of the text.
- Exact identifiers, rare names, policy numbers, or unusual terminology can be missed.
- A similarity score is not a probability that a passage answers the question.
- The query and document are not jointly examined token by token during the vector-similarity step.

## 5. Sparse retrieval and BM25

BM25 is a sparse, lexical ranking algorithm. It compares query terms with document terms and ranks chunks without generating embeddings. The project uses `rank-bm25` through `BM25Okapi`.

Three ideas drive BM25:

1. **Term frequency (TF):** how often a query term occurs in a document. BM25 uses term-frequency saturation, so repeating a term many times gives diminishing additional benefit rather than a linear increase.
2. **Inverse document frequency (IDF):** how rare or distinctive a term is across the collection. A term found in only a few chunks can be more informative than a common term found almost everywhere.
3. **Document-length normalization:** adjusts for document length so a long chunk is not automatically favored simply because it contains more words.

A simplified conceptual view is:

`BM25 score = term-frequency contribution × term-distinctiveness contribution, adjusted for document length`

The implementation uses the BM25 formula provided by `BM25Okapi`; the project does not implement that formula manually.

BM25 is useful for:
- Exact policy terminology and phrases.
- Names, acronyms, numbers, and identifiers.
- Cases where the same wording appears in both the query and policy text.

BM25 can miss a relevant passage when the query and document use different terms for the same concept. It is lexical matching, not semantic understanding. BM25 scores are ranking values, not probabilities.

## 6. Hybrid retrieval

Dense retrieval and BM25 provide complementary signals. The project runs both for a query and obtains two ranked lists.

| Dense retrieval | BM25 sparse retrieval |
|---|---|
| Compares query and document embeddings | Compares query tokens with document tokens |
| Better at semantic similarity and paraphrases | Better at exact terminology, names, acronyms, and numbers |
| Requires compatible embeddings and a vector index | Requires tokenization and corpus statistics, not embeddings |
| May miss rare exact terms | May miss paraphrases with little token overlap |

The project combines their rankings using Reciprocal Rank Fusion rather than adding their raw scores. Dense similarity values and BM25 scores come from different scoring systems and are not directly interchangeable.

```mermaid
flowchart TD
  Q[Question] --> DQ[Query embedding]
  Q --> SQ[Tokenized query]
  DQ --> DS[Chroma dense search]
  SQ --> BS[BM25 search]
  DS --> DR[Dense ranking]
  BS --> BR[Sparse ranking]
  DR --> F[RRF fusion]
  BR --> F
  F --> C[Hybrid candidates]
```

## 7. Reciprocal Rank Fusion (RRF)

RRF combines multiple ranked lists by looking at where each document appears in each list. It uses rank positions, not the original scores from the retrieval systems.

`RRF_score(document) = sum over rankings of 1 / (c + rank(document))`

- `document` is the candidate being scored.
- `rank(document)` is its one-based position in a particular result list.
- `c` is a smoothing constant. This project uses `c = 60`.
- The contributions from all ranked lists are added.

A document ranked first in several lists accumulates more contribution than one appearing low in only one list. A higher RRF score therefore indicates a stronger fused rank, not a probability or confidence estimate.

RRF does not read the document text or decide whether the answer is factually correct. It only combines rankings.

**This repository uses RRF at two levels:**
1. In `hybrid_search()`, it fuses the dense and BM25 rankings for one search query.
2. In `multi_query_retrieve()`, it fuses the hybrid result rankings from the original question and each generated alternative query.

## 8. Cross-Encoder reranking

A Cross-Encoder takes a question and a candidate passage together as one input pair. It jointly processes the pair and predicts a relevance score.

This differs from dense retrieval:

| Dense retrieval (Bi-Encoder-style) | Cross-Encoder |
|---|---|
| Encodes query and document separately | Processes query and passage together |
| Document embeddings can be precomputed and stored | A relevance score depends on the particular query–passage pair |
| Compares vectors using a similarity/distance measure | Predicts a pairwise relevance score |
| Efficient for finding candidates across a large corpus | More computationally expensive per candidate |
| Used for initial candidate retrieval | Used to rerank a smaller candidate set |

The Cross-Encoder can model interactions between query and passage tokens directly. For example, it can distinguish a passage about expense-claim deadlines from one that actually discusses a professional-development reimbursement limit, even though both contain related business terms.

The project uses `cross-encoder/ms-marco-MiniLM-L-6-v2` through Sentence Transformers.

```mermaid
flowchart TD
  Q[Question] --> RET[Initial hybrid retrieval]
  DB[(Corpus)] --> RET
  RET --> C[Small candidate set]
  C --> PAIRS[Pair question with each passage]
  Q --> PAIRS
  PAIRS --> CE[Cross-Encoder]
  CE --> SCORE[Pairwise relevance scores]
  SCORE --> SORT[Sort descending]
  SORT --> TOP[Selected passages]
```

A Cross-Encoder score is a model ranking score, not a calibrated probability, factuality score, or guarantee that the passage contains the answer. The project's `-5` rerank threshold is an empirical application setting; it must be re-evaluated when the model, corpus, or retrieval setup changes.

## 8.1 How all four retrieval concepts work together

```mermaid
flowchart TD
  Q[User question] --> D[Dense retrieval: semantic vector search]
  Q --> B[BM25: lexical keyword search]
  D --> RD[Dense ranked list]
  B --> RB[BM25 ranked list]
  RD --> RRF[RRF: fuse rankings]
  RB --> RRF
  RRF --> C[Hybrid candidates]
  C --> CE[Cross-Encoder: jointly score question-passage pairs]
  CE --> TOP[Top retrieved chunks]
  TOP --> LLM[Grounded generation]
```

**Memory aid:** dense retrieval finds semantic matches; BM25 finds lexical matches; RRF combines ranked lists; Cross-Encoder reranks candidate passages using the question and passage together.

## 9. Single-query and multi-query retrieval

A clear one-part question can be searched with one query. A multi-part question may require distinct searches. For example, "Can I work remotely three days a week, and what security rules apply?" requires remote-work eligibility and security requirements.

The multi-query module generates separate search queries, includes the original, runs hybrid search for each, fuses rankings with RRF, then reranks the merged candidates using the **original user question**. It does not perform a second LLM-based rewrite for Cross-Encoder scoring, because a rewrite can drift away from the user's exact information requirements.

Query expansion is treated as an optional enhancement: if the local chat model fails to generate alternatives, the original query is still searched. If the multi-query path returns no candidates or the relevance threshold removes every candidate, the application retries through the single-query hybrid retrieval path using the original question. If that path also returns no acceptable evidence, the application abstains rather than generating from empty context.

The active request pipeline retains up to five final chunks (rather than three) to provide more evidence for questions that require several policy statements or more than one source. This is a project configuration choice and must be validated against precision, recall, latency, and answer quality on the benchmark.

```mermaid
flowchart TD
  Q[Original question] --> GEN[Generate distinct queries]
  Q --> ORIG[Include original]
  GEN --> LIST[Query list]
  ORIG --> LIST
  LIST --> SEARCH[Hybrid retrieval per query]
  SEARCH --> RANKS[Ranked lists]
  RANKS --> FUSE[RRF]
  FUSE --> CE[Cross-Encoder]
  CE --> OUT[Final candidates]
```

Multi-query retrieval can improve coverage but adds latency, model calls, and query-drift risk. Prompts instruct the model to preserve intent and avoid inventing requirements.

## 10. Retrieval routing

The LLM router chooses between `single_query` and `multi_query`. It requests JSON, validates the strategy against an allowlist, and falls back to multi-query if the response is malformed or unsupported.

This is constrained strategy selection, not a general autonomous tool-calling agent.

## 11. Intent and scope

Intent classification handles invalid input, a small exact greeting set, and knowledge queries. Scope validation checks configured enterprise keywords.

The scope guard is a rule-based allowlist, not semantic classification. It can miss valid paraphrases or accept unrelated text containing an allowed word. It is not authorization.

## 12. Grounded generation and prompt injection

The generator receives the original question and retrieved text. The system prompt says to answer only from context, treat retrieved documents as untrusted reference material, ignore instructions embedded in them, avoid secrets and invented facts, preserve numeric-condition relationships, cover all relevant requirements for broad questions, and say when context is insufficient.

The generation module also has a narrow deterministic guard for questions asking for a maximum or cap on an expense claim. Unless the retrieved context explicitly connects an amount to an expense/claim cap, it returns an abstention that distinguishes the receipt-documentation threshold from a reimbursement cap. This prevents the known EXP-008 confusion from being left entirely to a small generative model. It is a targeted validation rule, not a universal factuality verifier.

This is a defense-in-depth mitigation, not a guarantee. A robust security approach also needs authorization, data filtering, validation, monitoring, and adversarial evaluation.

## 13. Source attribution

The pipeline extracts unique source filenames from final retrieved metadata and returns them with the answer. This gives basic provenance but not exact page numbers, offsets, or chunk citations.

## 14. Content hashes and incremental ingestion

The ingestion pipeline computes SHA-256 over each complete file:
- Matching hash: skip unchanged source.
- New or changed source: chunk and generate embeddings.
- Indexed source missing locally: delete its chunks.

A one-character content change changes the hash. This is content change detection, not semantic versioning.

### Failure behavior

The application generates all new embeddings before deleting old chunks. An embedding-generation failure therefore leaves the old chunks in place. The later ChromaDB delete and upsert are separate operations; a storage failure after deletion is not rolled back. Staged/versioned index replacement is a future hardening step.

## 15. Watchdog, debounce, and lifecycle

Watchdog observes file-system events. The handler filters TXT paths and resets a timer when more events arrive. This debounce attempts to combine bursts caused by editor saves. An ingestion lock serializes watcher-triggered runs.

FastAPI lifespan starts the observer and initial synchronization. During shutdown it stops and joins the observer, cancels pending timer work, and waits for active ingestion.

Local testing verified create, modify, delete, and graceful shutdown. More than one ingestion run was observed around one apparent save, so event coalescing remains an improvement.

## 16. FastAPI lifespan and async execution

FastAPI lifespan manages resources before and after the application serves requests. Code before `yield` starts the watcher and initial sync; code after `yield` stops it.

`asyncio.to_thread()` moves blocking ingestion and thread joins off the async event loop. The current watcher is process-local, so the current single-worker API configuration is intentional.

## 17. Observability and request IDs

A UUID request ID is generated by API middleware and passed into the RAG pipeline. API and RAG events can therefore be correlated. The ID is returned in `X-Request-ID`.

`time.perf_counter()` measures elapsed duration, not wall-clock time. The logger writes to console and a rotating file (1 MB, five backups). This is application logging, not a full distributed tracing or metrics platform.

## 18. Evaluation metrics

The current evaluator compares retrieved source filenames with expected relevant sources.

- Precision@K: relevant items among the top K divided by K.
- Recall@K: relevant items in top K divided by all known relevant items.
- Reciprocal Rank: inverse rank of the first relevant item, or zero if none appears.
- MRR: average reciprocal rank across questions.

The five-question source-level dataset does not measure answer factuality, faithfulness, completeness, citation correctness, or user satisfaction.

## 19. Containers, images, and volumes

A Dockerfile is a build recipe. An image is the packaged template. A container is a running instance of an image.

Compose defines services, networks, ports, environment, mounts, and dependencies. A bind mount maps a host directory into a container; it makes local document edits visible but does not create embeddings. A named volume is Docker-managed persistent storage; the ChromaDB volume survives container replacement.

## 20. Design choices and alternatives

- **ChromaDB:** simple local persistent vector store. Larger production workloads may need managed or distributed vector/search infrastructure.
- **Ollama:** local model runtime and OpenAI-compatible interface. A hosted model endpoint may simplify scaling but changes data, cost, latency, and privacy considerations.
- **BM25 + dense retrieval:** complementary signals. A dedicated search engine can provide integrated hybrid search at scale.
- **RRF:** avoids mixing incompatible raw score scales. Other fusion methods may be evaluated.
- **Cross-Encoder:** improves candidate ordering at additional inference cost.
- **FastAPI + Streamlit:** clear API/UI separation with fast development. A larger product may use a dedicated web frontend.
- **Watchdog in API process:** simple local design. Multi-worker or distributed deployments should use a dedicated watcher/worker and durable job queue.
