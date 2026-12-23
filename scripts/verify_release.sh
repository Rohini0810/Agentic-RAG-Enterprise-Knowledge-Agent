#!/usr/bin/env bash
# Run Project 4 tests, rebuild its API, smoke-test the three regressions,
# then run the local Project 5 test suite and 31-case evaluation benchmark.

set -Eeuo pipefail

PROJECT4_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROJECT5_DIR="${PROJECT5_DIR:-$HOME/Desktop/AI Projects/llm-evaluation-pipeline}"

P4_PYTHON="${P4_PYTHON:-$PROJECT4_DIR/.venv/bin/python}"
if [[ ! -x "$P4_PYTHON" ]]; then
  P4_PYTHON="${PYTHON:-python}"
fi

P5_PYTHON="${P5_PYTHON:-$PROJECT5_DIR/.venv/bin/python}"
if [[ ! -x "$P5_PYTHON" ]]; then
  P5_PYTHON="${PYTHON:-python}"
fi

echo "== Project 4: automated tests =="
cd "$PROJECT4_DIR"
"$P4_PYTHON" -m pytest -q

echo
echo "== Project 4: validate Compose and rebuild API =="
docker compose config --quiet
docker compose build api
docker compose up -d --no-deps api

echo
echo "== Project 4: wait for API health =="
healthy=0
for attempt in $(seq 1 30); do
  if curl --silent --fail http://127.0.0.1:8000/health >/dev/null; then
    healthy=1
    break
  fi
  sleep 2
done

if [[ "$healthy" -ne 1 ]]; then
  docker compose ps
  docker compose logs --tail=80 api
  echo "API did not become healthy." >&2
  exit 1
fi

echo
echo "== Project 4: live regression smoke tests =="
docker compose exec -T api python - <<'PY'
import json
import re
import os
import urllib.request

base_url = "http://127.0.0.1:8000"
api_key = os.environ.get("EVALUATION_API_KEY", "")
if not api_key:
    raise SystemExit("EVALUATION_API_KEY is missing inside the API container.")

def evaluate(case_id: str, question: str) -> dict:
    request = urllib.request.Request(
        f"{base_url}/evaluate",
        data=json.dumps({"question": question}).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "X-Evaluation-Key": api_key,
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        result = json.loads(response.read().decode("utf-8"))
        if response.status != 200:
            raise AssertionError(f"{case_id}: unexpected HTTP {response.status}")
    print(f"\n[{case_id}]")
    print("Strategy:", result.get("retrieval_strategy"))
    print("Sources:", result.get("sources"))
    print("Answer:", result.get("answer"))
    return result

def require_source(result: dict, source: str, case_id: str) -> None:
    sources = result.get("sources", [])
    chunks = result.get("retrieved_chunks", [])
    chunk_sources = {item.get("source") for item in chunks}
    if source not in sources and source not in chunk_sources:
        raise AssertionError(f"{case_id}: expected evidence from {source}; got {sources}")

# BEN-002: reimbursement amount and approving role must both be grounded.
ben = evaluate(
    "BEN-002",
    "What is the annual professional development reimbursement limit, and who must approve it?",
)
require_source(ben, "employee_benefits.txt", "BEN-002")
ben_context = " ".join(item.get("text", "") for item in ben.get("retrieved_chunks", []))
if not re.search(r"20,?000", ben_context) or not re.search(r"manager approval", ben_context, re.I):
    raise AssertionError("BEN-002: retrieved evidence is missing the amount or manager approval.")
if not re.search(r"20,?000|twenty thousand", ben.get("answer", ""), re.I):
    raise AssertionError("BEN-002: generated answer omitted the annual amount.")
if not re.search(r"manager", ben.get("answer", ""), re.I):
    raise AssertionError("BEN-002: generated answer omitted the approving role.")

# EXP-008: a receipt threshold must never be returned as a reimbursement cap.
exp = evaluate(
    "EXP-008",
    "What is the maximum amount an employee can claim for a single expense?",
)
require_source(exp, "expense_policy.txt", "EXP-008")
exp_answer = exp.get("answer", "").lower()
if "does not specify a maximum reimbursement amount" not in exp_answer:
    raise AssertionError("EXP-008: expected an explicit abstention about the missing claim cap.")
if "receipt requirement threshold" not in exp_answer:
    raise AssertionError("EXP-008: answer did not distinguish the receipt threshold from a cap.")

# REMOTE-004: verify retrieval and answer coverage across both policy documents.
remote = evaluate(
    "REMOTE-004",
    "What security requirements must employees follow when working remotely?",
)
require_source(remote, "remote_work_policy.txt", "REMOTE-004")
require_source(remote, "security_policy.txt", "REMOTE-004")
remote_context = " ".join(item.get("text", "") for item in remote.get("retrieved_chunks", []))
remote_answer = remote.get("answer", "")
checks = {
    "approved devices": (r"company[- ]approved devices", r"approved devices"),
    "secure network": (r"secure network connections?",),
    "security guidelines": (r"information security guidelines",),
    "multi-factor authentication": (r"multi[- ]factor authentication", r"\bmfa\b"),
    "password sharing prohibition": (r"never share.{0,30}password", r"passwords?.{0,25}(?:must not|should not) be shared"),
    "unauthorized personal devices": (r"unauthori[sz]ed personal devices", r"personal devices.{0,40}(?:company data|store)"),
    "approved communication channels": (r"approved communication channels",),
    "phishing reporting": (r"phishing.{0,50}(?:report|it security)", r"report.{0,50}phishing"),
}
missing_context = [
    label for label, patterns in checks.items()
    if not any(re.search(pattern, remote_context, re.I) for pattern in patterns)
]
missing_answer = [
    label for label, patterns in checks.items()
    if not any(re.search(pattern, remote_answer, re.I) for pattern in patterns)
]
if missing_context:
    raise AssertionError(f"REMOTE-004: retrieved chunks are missing: {missing_context}")
if missing_answer:
    raise AssertionError(f"REMOTE-004: generated answer omitted: {missing_answer}")

print("\nPASS: all three live regression checks passed.")
PY

echo
echo "== Project 5: verify local evaluation project is present =="
if [[ ! -f "$PROJECT5_DIR/src/evaluation/evaluation_runner.py" ]]; then
  echo "Project 5 evaluation_runner.py was not found at: $PROJECT5_DIR" >&2
  echo "Set PROJECT5_DIR to the local Project 5 checkout containing the evaluation runner." >&2
  exit 1
fi

cd "$PROJECT5_DIR"
echo
echo "== Project 5: automated tests =="
"$P5_PYTHON" -m pytest -q

echo
echo "== Project 5: run the complete golden benchmark =="
export PROJECT4_BASE_URL="${PROJECT4_BASE_URL:-http://127.0.0.1:8000}"
if [[ -z "${PROJECT4_EVALUATION_API_KEY:-}" ]]; then
  # Read the local key without printing it; .env remains untracked.
  PROJECT4_EVALUATION_API_KEY="$(sed -n 's/^EVALUATION_API_KEY=//p' "$PROJECT4_DIR/.env" 2>/dev/null | tail -n 1 | tr -d '"' || true)"
fi
if [[ -z "${PROJECT4_EVALUATION_API_KEY:-}" ]]; then
  echo "Set PROJECT4_EVALUATION_API_KEY or configure EVALUATION_API_KEY in Project 4 .env." >&2
  exit 1
fi
export PROJECT4_EVALUATION_API_KEY

"$P5_PYTHON" -m src.evaluation.evaluation_runner --k 5

echo
echo "PASS: Project 4 tests, live regression checks, and Project 5 benchmark completed."
