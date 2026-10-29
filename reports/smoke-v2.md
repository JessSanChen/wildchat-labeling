# Smoke run `smoke-v2` — 28 October 2026

Same sample and hardware as `smoke-v1` (see `reports/smoke-v1.md`), code at `8ceba32` with the three fixes from v1: token-count estimation for null `token_counter`, both vLLM "prompt too long" phrasings classified as overlength, and registry input caps below the served windows (7,000 / 7,000 / 13,000 against served windows of 8,192 / 8,192 / 16,384).

## Results (ledger counts)

| Backend | Jobs | Succeeded | Overlength | Refusal | Other terminal | Δ vs v1 |
|---|---|---|---|---|---|---|
| llamaguard3_native | 290 | 250 | 40 | 0 | 0 | +2 overlength |
| wildguard_native | 145 | 136 | 9 | 0 | 0 | same |
| safeguard20b_judge | 580 | 532 | 48 | 0 | 0 | 38 provider errors → overlength; +10 overlength |
| claude_judge | 580 | 571 | 0 | 9 | 0 | same (same 9 jobs, same categories) |
| clio_facets | 100 | 100 | 0 | 0 | 0 | same |
| **Total** | **1,695** | **1,589** | 97 | 9 | **0** | |

- **Zero provider errors, zero retries wasted.** In v1 the 38 safeguard jobs burned 152 attempts; in v2 they were marked overlength before any request.
- Requests that still reached vLLM and were rejected as too long: 2 (Llama Guard 3), 1 (WildGuard), 2 (safeguard). The remaining 92 overlength cases were decided by the pre-check. Two Claude parse errors were retried once and succeeded.
- Refusals are deterministic: the same 9 jobs, 5 `reasoning_extraction` and 4 `cyber`.
- S3: 140 objects for the run, synced at every checkpoint (35 syncs, 0 failures); the live ledger files are no longer uploaded.
- Wall clock: about 25 minutes for all five backends including three model swaps.

## Findings

**F6 — The length estimate is approximate in both directions.** Ten safeguard turns that succeeded in v1 under the 16k window were excluded in v2 by the 13,000 cap on an estimated count, while five requests estimated as fitting were still rejected by the server (likely non-Latin text, where characters per token is lower than the 3.5 assumed). Fix for the survey: count tokens exactly with the served model's tokenizer through vLLM's `/tokenize` endpoint at enumeration time, instead of estimating from characters. Then the cap can sit at the true window minus the output budget, with no margin guessing.

**F7 — Overlength shares at smoke-test windows, per backend:** Llama Guard 3 13.8 %, WildGuard 6.2 %, gpt-oss-safeguard 8.3 %. These are properties of the window chosen, not of the sample's judgments, and they are the reason the survey should run on a 48 GB card with larger windows. Report them per backend in the analysis.

## Status

Phase 1 acceptance (AGENTS.md §6) holds on real data: every job reaches a typed terminal state, kill/resume was exercised across phases on one ledger, failure types are recorded distinctly, and artifacts are checkpointed locally and to S3.
