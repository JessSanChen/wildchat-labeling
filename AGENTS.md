# AGENTS.md — conventions for coding agents in this repository

**28 October 2026 · v0.1.** Read HANDOFF.md first, then this file. DESIGN_v0.2.md is the research protocol; DATA_AND_OPERATIONS.md is the data boundary and runtime contract; SOURCES.md holds every citation; COST_AND_RUNTIME.md holds conditional estimates.

## 1. What this repository is and is not

This repository holds **code, schemas, configuration templates without credentials, permitted policy text, literature references, and fully synthetic fixtures**. It never holds real WildChat text, per-record labels, embeddings, manifests that point at real rows, provider payloads, or credentials. If you find yourself needing real data to make progress, stop and report the blocker instead of fetching it. The repository itself never contains real data. The coding agent may operate the runtime Pod over SSH under the access rules in DATA_AND_OPERATIONS.md §4, and must never paste transcript text into the repo, tests, logs, or the chat.

## 2. Toolchain (decided; change only with a note in this file)

| Item | Decision | Note |
|---|---|---|
| Language | Python 3.12 | The laptop's default interpreter is a 3.9 Anaconda build; do not use it. `uv` (installed, 0.12.x) manages the interpreter and the environment. |
| Project tool | `uv` with `pyproject.toml` and a committed `uv.lock` | `uv sync` creates `.venv`; `uv run <cmd>` runs inside it. No conda, no poetry. |
| Tests | `pytest` | Tests run offline, with synthetic fixtures only, and must pass with no network and no credentials in the environment. |
| Lint/format | `ruff` (lint + format) | Run `uv run ruff check . && uv run ruff format --check .` before claiming done. |
| Types | `pyright` in basic mode | Public functions carry type hints. |
| Schemas | `pydantic` v2 models | Every on-disk record (manifest rows, job records, judgments, ledger entries) has a pydantic model and a JSON Schema export under `schemas/`. |
| Tabular | `pyarrow` + `polars`; `duckdb` for analysis | Scan Parquet shards; never materialize the full source split in memory. |
| Job ledger | `sqlite3` (single coordinator) | PostgreSQL adapter is a later step; design the ledger interface so it can be swapped. |
| Config | YAML files under `configs/` validated by pydantic | No credentials, bucket names, or real paths in committed configs; those come from environment variables read at runtime by `preflight`. |
| Open-model serving | `vllm` OpenAI-compatible server on the worker | Adapters talk HTTP to a configurable base URL so the same adapter runs against a local mock in tests. |
| API models | Official `anthropic` SDK; `openai` SDK only as the client for the local vLLM OpenAI-compatible server | Pin model snapshot strings in the model registry, never in code. |

## 3. Repository layout (target)

```text
pyproject.toml  uv.lock  .gitignore  .dockerignore
AGENTS.md  HANDOFF.md  DESIGN_v0.2.md  DATA_AND_OPERATIONS.md  COST_AND_RUNTIME.md  SOURCES.md
src/wildchat_labeling/
  cli.py            # preflight, plan, run, status, resume, analyze, export-review
  ids.py            # source locator, family_key, job identity
  ingest/           # pinned-revision shard scanning, minimized views, moderation-field coalescing
  sampling/         # family assignment, within-split sampling, inclusion probabilities, manifest
  specs/            # policy text loaders; hashes of pinned specifications
  adapters/         # one module per backend; each returns a validated Judgment or a typed failure
  ledger/           # job states, attempts, checkpoints, resume
  analysis/         # DuckDB queries, weighted estimators, report tables
  review/           # blinded export, reviewer-ID handling, adjudication import
policies/           # permitted published policy text (AEGIS2.0, Llama Guard 3) with source + hash
configs/            # YAML templates: model registry, run manifest template, sampling design
schemas/            # exported JSON Schema for every record type
fixtures/synthetic/ # generated fake conversations; see §5
tests/
```

## 4. Behavioural rules for agents

- **Default to dry-run and synthetic.** Every CLI command runs against fixtures unless given an approved run manifest and the preflight passes. Real-data execution fails closed.
- **Failures are never judgments.** A timeout, refusal, parse failure, or rate limit becomes a typed terminal or retryable state in the ledger, never a `safe` label.
- **Never log text.** Log counts, IDs, states, token totals, and durations. Any exception path that might include provider payloads routes to a restricted forensic sink, not stdout.
- **Do not edit policy text.** Files under `policies/` are pinned; any disambiguation is a new file with a recorded adaptation note and a new hash.
- **Do not swap models silently.** The model registry maps a registry key to an exact snapshot; a different snapshot is a new key and a new run ID.
- **Do not touch confirmation.** Nothing under a `confirmation` split is readable by development commands; enforce this in code, not just in docs.
- **Report blockers plainly.** If a step needs an approval, a credential, a provisioned resource, or a user decision, finish everything else and say exactly what is missing.
- **Commit only when asked.** When you do, keep commits small and descriptive. Never commit `.env`, `*.parquet` outside `fixtures/synthetic/`, notebooks with outputs, or anything under a data root.

## 5. Synthetic fixtures

Generate fixtures with a seeded script in `fixtures/synthetic/generate.py` that mirrors the pinned source schema (see DESIGN_v0.2.md §3 and the field list in SOURCES.md [R7]), including: multi-turn conversations, duplicated `conversation_hash` values, short first turns (to exercise the conversation-hash fallback in the family rule), both slash and underscore moderation spellings, empty-content utterances, non-English `language` values, and overlength turns. Fixture text must be obviously artificial (lorem-style or templated), never paraphrased from real data.

## 6. Definition of done for the Phase 1 code handoff

1. `uv run pytest` passes offline.
2. `uv run wildchat-labeling preflight` fails closed with a clear list of missing approvals/credentials when run in a bare environment.
3. `uv run wildchat-labeling plan --fixtures` produces a manifest with correct family-disjoint splits, inclusion probabilities, and a logical job count per backend.
4. `uv run wildchat-labeling run --fixtures --mock-backends` completes, can be killed and resumed without duplicate committed outputs, and records every failure type from DATA_AND_OPERATIONS.md §6 distinctly.
5. The smoke test on real data (on the Secure Cloud Pod, operated under DATA_AND_OPERATIONS.md §4) is the user's call and happens after 1–4.
