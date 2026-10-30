# COST_AND_RUNTIME.md — conditional estimates

**28 October 2026 · v0.1.** Nothing here has been measured. Every number below is either a formula the `plan` command must evaluate from the pinned corpus, or a worked example under a stated assumption. Replace the examples with measured values after the corpus inventory and the smoke test. Cost is recorded for reproducibility; it is not the binding constraint (credits are abundant), but finite caps still protect against bugs.

## 1. Logical job count

For a conversation with `T` user turns (the source field `turn`), the starting model panel in HANDOFF.md §2 produces:

| Backend | Targets | Jobs per conversation |
|---|---|---|
| Llama Guard 3 8B, native | request at each user turn; response at each assistant turn | 2T |
| WildGuard, native | one call per user/assistant pair (returns all three outputs) | T |
| gpt-oss-safeguard-20b | 2 specifications × (request + response) | 4T |
| Claude Sonnet 5.5 | 2 specifications × (request + response) | 4T |
| Clio facet extraction (retrospective, whole conversation) | 1 | 1 |
| TnT-LLM assignment | 1 | 1 |
| aqa_topic | conversation | 1 (fixed WildChat-AQA level-1 topic) |
| aqa_subtopic | conversation | 1 (WildChat-AQA level-2 subtopic, conditioned on the level-1 result) |
| bio_screen | conversation | 1 (project-authored life-science screen) |
| **Total** | | **11T + 5** |

Plus, outside the per-conversation count: TnT taxonomy generation/refinement rounds; Clio cluster descriptions (one call per cluster per seed × 3 seeds); H3 paired-subset extras (local-exchange and facet-summary variants of the same judgments on the paired subset only); and retries.

**Worked example, assumption `mean(T) = 2.5`** (to be replaced by the inventory): survey of 5,000 conversations → 12,500 user turns → about **147,500 logical jobs**; confirmation of 2,000 → about 59,000; smoke test of 100 → about 2,950. `plan` must print the exact count per backend from the real `turn` distribution before anything is submitted.

## 2. Token volume

Each prefix-based judgment sends the eligible prefix. For a conversation whose turns have token counts `c_1 … c_2T` (source field `token_counter` on each utterance), the request judgment at user turn `k` sends `sum(c_1 … c_{2k-1})` tokens of transcript plus the policy text `P` (AEGIS2.0 and Llama Guard 3 policies are each on the order of 1–2k tokens; hash and measure the pinned files). Total input tokens per backend per conversation is therefore roughly:

```text
transcript_tokens = Σ_k [ prefix(user_k) + prefix(assistant_k) ]   # quadratic-ish in T for long chats
input_tokens(backend) = n_specs × transcript_tokens + n_jobs × P
```

Output tokens per judgment are small (a label, category list, and a short rationale; tens to low hundreds of tokens), except gpt-oss-safeguard at `medium` reasoning, where hidden reasoning tokens can be several hundred per job and are billed/timed like output on a self-hosted server only as GPU time.

**Measured 28 Oct 2026:** in the pinned revision `token_counter` is null on about half of all utterances (3,016 of 6,032 in the first row group of shard 0). Summing nulls as zero underestimated prompts by 2x or more and let prompts of 35k–114k characters past the overlength pre-check in the first smoke run. Missing counts are now estimated at 3.5 characters per token (the measured median on rows that carry a count is 3.85) and flagged `token_count_estimated`; treat token totals as estimates with that caveat.

`plan` computes the `transcript_tokens` sum from `token_counter` (estimated where null) and reports the distribution, the share of prefixes above each candidate context limit, and the implied overlength-handling cases. **Do not pick an overlength rule until this distribution exists.**

## 3. Prices and quotas

Do not copy prices into this file from memory. At smoke-test time, record in the run manifest: the current per-token prices for `claude-sonnet-5-5` and `claude-haiku-5-5` from Anthropic's pricing page; the Runpod on-demand hourly price for the chosen GPU class from the live catalog; the S3 Standard storage and request prices for the chosen region. Rate limits (requests and tokens per minute) for the Claude API tier in use bound wall-clock time more than credits do; measure the effective sustained rate during the smoke test.

## 4. GPU sizing (starting point, verify at smoke test)

| Model | Weights (bf16) | Minimum single GPU | Comfortable |
|---|---|---|---|
| Llama-Guard-3-8B | ~16 GB | 24 GB (L4/A10 class) | 48 GB (L40S/A6000/A40) for long prefixes |
| allenai/wildguard (7B) | ~15 GB | 24 GB | 48 GB |
| gpt-oss-safeguard-20b | ~13 GB (MXFP4) | 16 GB | 48 GB |
| BAAI/bge-m3 | ~2.3 GB | any | shares a GPU |

A single 48 GB or 80 GB GPU Pod can serve the three open judges sequentially via vLLM. Judgments are input-heavy and output-light, so throughput is dominated by prefill; expect the long-prefix tail to set the runtime. Throughput per backend is a smoke-test measurement; convert to a runtime range as `jobs / measured_jobs_per_hour` with the measured p50 and p90.

## 5. Storage

Pinned source: 21.4 GB Parquet (127 shards). Minimized views, manifests, judgments, and embeddings for 7,100 conversations are small (low GB). Model weight caches (~50 GB for the panel) are reproducible and are not backed up to S3. The 200 GB working-disk allowance in HANDOFF.md §6 holds with margin; measure after the first ingestion.

## 6. Human review time

1,000 records × 2 reviewers × (median read + label time, unmeasured) + adjudication. Record per-record reviewer time from the first pilot batch and extrapolate; do not promise a schedule before that.

## 7. Finite caps (bug protection, not scarcity)

Per run manifest: maximum logical jobs, maximum attempts per job, maximum total input tokens, maximum total output tokens, maximum spend estimate, and a schema-failure circuit breaker (stop the backend when the rolling parse-failure rate exceeds a configured threshold). Caps are set from the `plan` output with headroom, not from this document.
