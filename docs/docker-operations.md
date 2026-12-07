# Docker Operations and Runtime Guide

## 1. Dockerfile, image, and container

- **Dockerfile:** build instructions.
- **Image:** reusable packaged template created from those instructions.
- **Container:** running instance of an image.

```mermaid
flowchart TD
  DF[Dockerfile + requirements + source] --> BUILD[Docker build]
  BUILD --> IMG[Agentic RAG image]
  IMG --> API[API container]
  IMG --> FE[Frontend container]
```

The API and frontend use the same application image but different commands.

## 2. What the Dockerfile does

The repository Dockerfile starts from `python:3.12-slim`, sets Python runtime flags, chooses `/app` as the working directory, installs build tools, copies requirements and installs packages, copies application code and sample documents, creates runtime directories, exposes ports, and defaults to Uvicorn. Compose overrides the command for Streamlit.

Copying requirements before source code allows Docker to reuse the dependency layer when only application code changes.

### CPU-only PyTorch build

The Dockerfile installs `torch==2.15.0` from the PyTorch CPU wheel index before installing the remaining requirements. This avoids downloading unnecessary NVIDIA CUDA packages for the CPU-based API container. `orjson` is installed in a separate layer before the remaining requirements. The completed image was verified to report `2.15.0+cpu` with CUDA unavailable, and `sentence_transformers.CrossEncoder` imported successfully.

## 3. Compose services

| Service | Purpose | Host port |
|---|---|---:|
| `api` | FastAPI and document watcher | 8000 |
| `frontend` | Streamlit UI | 8501 |

Ollama is a separately running container in the current Mac development setup. The API reaches it via `host.docker.internal:11434`.

## 4. Networking

Compose creates a network where services resolve by service name. The frontend calls:

```text
http://api:8000/ask
http://api:8000/health
```

Inside a container, `localhost` refers to that container itself. It does not mean the host or another container.

```mermaid
flowchart LR
  B[Mac browser] -->|localhost:8501| FE[Frontend container]
  B -->|localhost:8000| API[API container]
  FE -->|api:8000| API
  API -->|host.docker.internal:11434| O[Ollama service]
```

## 5. Bind mounts and named volumes

### Bind mount: source documents

```yaml
- ./data/documents:/app/data/documents
```

The host directory is visible at the target path in the API container. Local file changes appear without rebuilding the image.

### Named volume: ChromaDB

```yaml
- chroma_data:/app/data/chroma_db
```

Docker manages this storage independently of the API container. It persists across container recreation.

### Named volume: logs

```yaml
- logs_data:/app/logs
```

Keeps logs outside the container's writable layer.

```mermaid
flowchart TD
  HOST[Mac data/documents] <-->|bind mount| TARGET[/app/data/documents]
  TARGET --> WATCH[Watchdog]
  WATCH --> ING[Ingestion]
  ING --> DB[(chroma_data volume)]
  API[API container] --> LOG[(logs_data volume)]
```

A bind mount synchronizes files but does not generate embeddings. Watchdog detects a change, ingestion calls Ollama, and ChromaDB stores the vectors.

## 6. Build and start

```bash
docker compose config
docker compose up -d --build
docker compose ps
```

Force recreation after dependency or runtime changes:

```bash
docker compose up -d --build --force-recreate api
```

## 7. Inspect services

```bash
docker compose ps
docker compose logs -f api
docker compose logs -f frontend
docker compose exec api pip show watchdog
curl http://localhost:8000/health
```

## 8. Verify the bind mount

Create a local test file:

```bash
echo "Docker bind mount test." > data/documents/docker_test.txt
```

Check inside the container:

```bash
docker compose exec api ls -la /app/data/documents
```

If it is absent, inspect the resolved Compose configuration:

```bash
docker compose config
```

Under `api.volumes`, verify the local source points to the project's `data/documents` and target is `/app/data/documents`.

## 9. Verify ChromaDB

```bash
docker compose exec api python -c "import chromadb; c=chromadb.PersistentClient(path='/app/data/chroma_db'); print(c.list_collections())"
```

```bash
docker compose exec api python -c "import chromadb; c=chromadb.PersistentClient(path='/app/data/chroma_db'); col=c.get_collection('enterprise_knowledge'); print('Chunks:', col.count())"
```

Inspect one source:

```bash
docker compose exec api python -c "import chromadb; c=chromadb.PersistentClient(path='/app/data/chroma_db'); col=c.get_collection('enterprise_knowledge'); print(col.get(where={'source':'docker_test.txt'}, include=['documents','metadatas']))"
```

## 10. Manual ingestion

```bash
docker compose exec api python -m app.ingestion
```

With the watcher running, normal TXT changes should trigger ingestion automatically. Manual ingestion remains useful for initial population and troubleshooting.

## 11. Stop and persistence

```bash
docker compose down
```

This removes containers and the Compose network but leaves named volumes by default.

**Destructive reset:**

```bash
docker compose down -v
```

The `-v` option removes named volumes, including ChromaDB and logs. Do not use it unless intentionally deleting that persistent data.

## 12. Docker watcher verification checklist

1. API becomes healthy.
2. Logs show watcher startup.
3. Initial sync completes.
4. Add a TXT file locally.
5. Confirm the file is visible inside the API container.
6. Confirm watcher logs report the event.
7. Confirm ChromaDB contains the new source.
8. Modify and verify updated chunks.
9. Delete and verify source chunks disappear.
10. Recreate the API container and verify ChromaDB volume persistence.

### Verified Docker integration result

The API container reached healthy status. A host-created TXT test file became visible through the bind mount and was indexed by the container's ingestion watcher. The collection reported six documents and 13 chunks. After the host file was deleted, the watcher removed its chunks; the collection returned to five documents and 12 chunks. This verifies Docker-side create and delete synchronization. A separate modify-event test inside Docker and named-volume persistence across API recreation were not recorded as part of this verification.

Record actual test output in the development log. A successful image build alone does not prove watcher functionality.

## 13. Operational limitations

- Current watcher assumes one API process; multiple Uvicorn workers create multiple observers.
- Health check confirms HTTP responsiveness, not all dependencies.
- Bind-mount event delivery can vary across Docker Desktop and host versions.
- An event can arrive before a file write is complete; debounce reduces but does not formally eliminate that race.
- ChromaDB writes are not transactional with filesystem events.

## 14. Enable and verify the protected evaluation endpoint

The FastAPI application contains an opt-in `POST /evaluate` endpoint. It returns the generated answer, unique source filenames, selected retrieval strategy, and the exact retrieved chunks used to build the generation context, including chunk IDs and ranking scores.

The Compose API service explicitly enables this endpoint and requires an evaluation key:

```yaml
ENABLE_EVALUATION_ENDPOINT: "true"
EVALUATION_API_KEY: "${EVALUATION_API_KEY:?Set EVALUATION_API_KEY in .env}"
```

The application-level default remains disabled (`false`). Compose opts in for this local evaluation deployment. The frontend continues to use `/ask`; Project 5 calls `/evaluate` directly through the host-published API port.

### Configure the local secret

1. Copy the committed template:

```bash
cp .env.example .env
```

2. Generate a strong local key:

```bash
openssl rand -hex 32
```

3. Put the generated value after `EVALUATION_API_KEY=` in `.env`. Do not commit `.env`. The repository's `.gitignore` excludes it, and `.dockerignore` excludes environment files from the image build context.

Validate the resolved Compose configuration without printing the secret:

```bash
docker compose config --quiet
git check-ignore -v .env
```

### Rebuild and recreate only the API service

After changing application source or the API runtime configuration:

```bash
docker compose build api
docker compose up -d --no-deps api
docker compose ps
```

This rebuilds the API image and recreates the API container. It does not rebuild or recreate the frontend service, and it does not remove the named ChromaDB or logs volumes. Do not start a second host Uvicorn process on port 8000 while the Docker API container owns that port.

Wait until the API reports healthy, then inspect the registered endpoints:

```bash
curl -s http://127.0.0.1:8000/openapi.json | python -c '
import json, sys
data = json.load(sys.stdin)
for path in data.get("paths", {}):
    print(path)
'
```

Expected paths include `/health`, `/ask`, and `/evaluate`.

Check the container configuration without displaying the secret:

```bash
docker compose exec api python -c '
import os
print("Evaluation enabled:", os.getenv("ENABLE_EVALUATION_ENDPOINT"))
print("API key configured:", bool(os.getenv("EVALUATION_API_KEY")))
'
```

Expected values for this Compose deployment are `true` and `True`.

### Verify authentication and a real evaluation request

Use a deliberately incorrect key to verify that access is rejected:

```bash
curl -i -X POST http://127.0.0.1:8000/evaluate \\
  -H "Content-Type: application/json" \\
  -H "X-Evaluation-Key: wrong-key" \\
  -d '{"question":"How many annual leave days do employees receive?"}'
```

Expected status: `401 Unauthorized`.

For a successful request, load the local key into the current shell and send it in the header:

```bash
set -a
source .env
set +a

curl -i -X POST http://127.0.0.1:8000/evaluate \\
  -H "Content-Type: application/json" \\
  -H "X-Evaluation-Key: ${EVALUATION_API_KEY}" \\
  -d '{"question":"How many annual leave days do employees receive?"}'
```

Expected status: `200 OK`, provided Ollama and the required models are available. If the API returns `500`, inspect `docker compose logs --tail=100 api` and confirm the Ollama service is running and reachable from the API container.

### Verified December 7, 2026 deployment

The API image was rebuilt from the updated source, and only the API container was recreated. The frontend container remained running. The API became healthy and OpenAPI listed `/health`, `/ask`, and `/evaluate`. The container reported evaluation enabled and an API key configured.

Observed request results:

- Incorrect key: `401 Unauthorized`, detail `Invalid evaluation API key.`
- Correct key: `200 OK`.
- Question: `How many annual leave days do employees receive?`
- Answer: `Employees receive 20 days of annual paid leave.`
- Sources: `leave_policy.txt` and `employee_benefits.txt`.
- Strategy: `single_query`.
- Retrieved evidence: three chunks, including chunk IDs, text, reranker scores, and RRF scores.

This is one successful live integration check, not a 31-question benchmark or a production security assessment.

### Project 5 connection

Project 5 runs as a separate Python application on the Mac and connects to the published API using:

```text
http://127.0.0.1:8000
```

Its HTTP client sends `POST /evaluate` with the `X-Evaluation-Key` header. It does not call the Streamlit frontend and does not start another Project 4 server. The API container calls Ollama using the configured `OLLAMA_BASE_URL` (in this Compose setup, `host.docker.internal:11434`).

The API key is a basic internal/development safeguard only. Retrieved chunk text may be sensitive; keep the endpoint on trusted local networks and do not treat this key as production authentication or document-level authorization.
