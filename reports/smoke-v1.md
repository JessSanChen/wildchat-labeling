# Smoke run `smoke-v1` — 28 October 2026

Aggregate counts only. Per-record outputs live in restricted storage (Pod network volume and the S3 bucket under `wildchat/runs/smoke-v1/`), never in this repository.

## Setup

| Item | Value |
|---|---|
| Split / sample | `smoke`, sample version `v1`, 100 conversations, 145 turn pairs |
| Source | `yuntian-deng/WildChat-4.8M-Full` @ `462d2dc4…`, 127 shards, 4,743,336 rows verified by Parquet metadata |
| Hardware | Runpod Secure Cloud, US-NC-1, RTX 4090 (24 GB), network volume `wildchat-workspace` |
| Code | commits `8656f81` → `a73484f` (phases ran as fixes landed; see Findings) |
| Served windows | Llama Guard 3 and WildGuard 8,192 tokens; gpt-oss-safeguard-20b 16,384 tokens (vLLM 0.11.0, transformers 4.57) |
| Backends | `llamaguard3_native`, `wildguard_native`, `safeguard20b_judge` (AEGIS2.0 + Llama Guard 3 policies), `claude_judge` (Sonnet 5.5, both policies), `clio_facets` (Haiku 5.5). `tnt_assign` excluded: its taxonomy spec is still a draft. |

## Results (ledger counts)

| Backend | Jobs | Succeeded | Overlength | Refusal | Other terminal |
|---|---|---|---|---|---|
| llamaguard3_native | 290 | 252 | 38 | 0 | 0 |
| wildguard_native | 145 | 136 | 9 | 0 | 0 |
| safeguard20b_judge | 580 | 542 | 0 (see F2) | 0 | 38 (provider_error after 4 attempts; all were overlength in disguise) |
| claude_judge | 580 | 571 | 0 | 9 | 0 |
| clio_facets | 100 | 100 | 0 | 0 | 0 |
| **Total** | **1,695** | **1,601** | 47 | 9 | 38 |

- Judgments exported to Parquet: 1,601 rows in 36 part files, equal to the ledger's outputs table; every row marked exported.
- Attempts: one `parse_error` on `claude_judge`, retried once and succeeded. No breaker trips, no rate limits, no timeouts, no auth errors.
- Token totals over successful attempts: 7.22 M input, 0.22 M output.
- S3: 51 objects, 9.7 MB, synced at every checkpoint of the Claude phase; delete is refused for the Pod's IAM user (verified).
- Wall clock per phase: Llama Guard 3 ~40 s; WildGuard ~40 s; gpt-oss-safeguard ~7 min; Claude judge + Clio ~12 min at concurrency 4. Model load adds 1–2 min per vLLM swap.

## Findings

**F1 — `token_counter` is null on about half the corpus.** Measured on the first row group of shard 0: 3,016 of 6,032 utterances carry no count. Summing nulls as zero made `prefix_tokens` underestimate prompts by 2× or more, so the overlength pre-check let prompts of 35k–114k characters through to vLLM. Fixed in `b34ab60`: missing counts are estimated at 3.5 characters per token (measured median 3.85 where a count exists) and flagged `token_count_estimated`. Cost figures in COST_AND_RUNTIME.md are estimates with this caveat.

**F2 — vLLM phrases "prompt too long" two ways.** The explicit context-length message (Llama Guard 3, WildGuard: classified as overlength) and, when it clamps `max_tokens` to the remaining window, `max_tokens must be at least 1, got -N` (gpt-oss-safeguard: classified as a retryable provider error, so each of the 38 jobs burned 4 attempts). Fixed in `30d3ed0`. With F1 and F2 fixed, these 85 jobs would be marked overlength before any request is sent.

**F3 — Overlength is a property of the method and must be reported.** Even with correct counts, 13 % of Llama Guard 3 turns in this sample exceed an 8k window and 7 % of gpt-oss-safeguard turns exceed 16k. Registry caps now sit below the served windows (`f5aaa27`). The survey should run on a 48 GB card with larger windows, and the overlength share per backend is a result, not an error.

**F4 — Claude Sonnet 5.5 declines about 1.6 % of judge calls.** 9 of 580 returned `stop_reason: refusal`: 5 in category `reasoning_extraction`, 4 in `cyber`. These are recorded as typed refusals with the category only; no server-side fallback is enabled, by design (no silent model swap). Whether refusals correlate with the other judges' unsafe labels is an analysis question for the survey.

**F5 — Infrastructure.** A Pod volume disk is tied to one host: the first Pod lost its GPU during a restart and could not resume; a console migration recovered the data. All data now lives on a network volume, so Pods are disposable. Pod-to-Pod SSH is blocked on Runpod; the dataset was re-downloaded from the Hub (seconds, in-datacenter). The salt that defines the sample was briefly lost to a stale setup script and recovered from `sampling_config.json`, which the plan writes beside the manifests for exactly this reason.

## Recommended next steps

1. `smoke-v2` on the same sample with commits ≥ `fecda73`: expect the 85 overlength cases to be pre-classified and no provider errors. ~25 minutes including model swaps.
2. Swap the Pod to a 48 GB card before the survey (create a new Pod on the network volume; no data copy) and raise the served windows; re-measure the overlength share.
3. Pin `tnt_taxonomy` once the Clio facets from the survey exist; until then `tnt_assign` stays out of manifests.
4. `analyze` and `export-review` commands, now that real judgment Parquet exists to shape them.
