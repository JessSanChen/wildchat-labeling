# 1M-conversation life-science screen: readiness — 5 November 2026

Counts only. Nothing was submitted to a model API for this report and no v2 manifest exists yet under
the real manifests root. Everything below was measured on the EU-RO-1 CPU Pod (4 vCPU, 16 GB) against
the pinned source revision, with the family salt restored from the US-NC-1 volume.

## Sampling dry run (committed sampler, survey count raised to 1,000,000)

| quantity | value |
|---|---|
| split populations (smoke / survey / confirmation) | 89,491 / 2,369,106 / 2,284,739, identical to sample v1 |
| survey conversations sampled | 1,000,000 (inclusion probability 0.4221) |
| scan and sample time, single process | 27 min |
| peak memory | 2.8 GB |
| planner token estimate, total | 2,346.5 M (mean 2,347 per conversation) |
| planner token estimate, p50 / p95 / p99 / max | 905 / 11,297 / 23,764 / 295,192 |
| conversations over the 150,000-token cap (typed `overlength`, not sent) | 347 |
| distinct families | 790,167 |
| families of size 1 / 2–5 / 6–50 / 51–500 / over 500 | 726,975 / 58,983 / 3,932 / 258 / 19 |
| largest family | 26,519 conversations |
| conversations in families of more than 50 | 86,189 (8.6 %) |
| conversations also in the v1 survey sample of 5,000 | 2,092 |
| chunks of 5,000 | 200 |
| planner token estimate per chunk, min / median / max | 10.5 M / 11.7 M / 13.6 M |
| overlength conversations in one chunk, max | 7 |

The populations matching v1 exactly confirms both the re-downloaded source and the restored salt.

## Cost estimate for bio_screen_v2 (Haiku 5.5, Message Batches)

Calibration on the finished run `survey-v1-bioscreen-v2` (4,996 judged conversations): billed uncached
input tokens are 1.79 times the planner estimate (least-squares fit: −57 + 1.82 × estimate per
conversation, so no fixed per-request overhead: the policy prompt was served from the prompt cache),
and output is 261 tokens per conversation.

| item | tokens | batch price per M | cost |
|---|---|---|---|
| uncached input, 1.79 × 2,277 M (the 347 overlength conversations are not sent) | 4,083 M | $0.05 | $204 |
| output, 261 × 999,653 | 261 M | $0.25 | $65 |
| policy prompt read from cache, about 1,100 × 999,653 | 1,100 M | $0.005 | $6 |
| **total** | | | **about $275** |

Prices are the ones recorded in reports/survey-estimate.md (Haiku 5.5 $0.10 / $0.50 per M tokens, batch
half price, cache reads a tenth of input); re-read them from the pricing page before approving. If the
prompt cache misses on every batched request the policy prompt is billed as input instead: about $55
rather than $6, so about $325 in the worst case. One chunk of 5,000 costs about $1.40. Pod time is
about $0.16 per hour.

The earlier figure of $250 used the v1 sample mean (4,066 input tokens per conversation). The 1M
sample's mean planner estimate is 3.5 % higher than the v1 sample's (2,347 against 2,268), which is
within the sampling error of a 5,000-conversation mean on this heavy-tailed distribution.

## Defaults chosen (accepted by the user on 5 November 2026, together with the spend)

1. **Sample v2 = v1's design with survey count 1,000,000** (`configs/sampling_v2.yaml`). Same seed,
   salt, split proportions and family rule, so every family stays in its v1 split and the smoke and
   confirmation draws are unchanged. The v2 survey draw is a fresh uniform sample of the survey split,
   not a superset of v1's 5,000; 2,092 conversations are in both, which gives a free test-retest set
   for the screen.
2. **One run per chunk of 5,000** (`chunk: {index, size}` in the run manifest). Chunk membership is a
   hash order of the manifest rows, so each chunk is a uniform random subsample of the split and the
   cumulative counts after k chunks are an unbiased running estimate. Each chunk has its own run id
   (`<base>-c0000` … `-c0199`), ledger, outputs and S3 prefix. Commands refuse to load a split of more
   than 20,000 sampled rows without a chunk.
3. **Chunk shards** (`write-chunks`). A random chunk touches nearly every row group of the 20 GB
   source, so loading one takes about 3 minutes per command on the network volume. One pass writes the
   minimized views of every chunk to its own file under the data root; a chunk then loads in under a
   second, and a run fails closed if a shard does not match its manifest chunk.
4. **Rolling artifacts per chunk**: `review/summary.md` and `review/status.json` for the chunk, and
   `<base>.cumulative-summary.md` over every chunk collected so far, each with per-family counts
   (`scripts/pod-chunk.sh`).
5. **Family counting rule**: a family is counted under a label when at least one of its conversations
   has that label.

## Things to know before approving

- **A few templates are a visible share of the corpus.** 19 families have more than 500 sampled
  conversations and the largest has 26,519 (2.7 % of the sample). Conversation-level prevalence can be
  moved by one mass-reused prompt, which is why the summaries report families next to conversations.
  On the v1 run the effect on the screen was small: 428 substantive conversations in 427 families,
  while the 4,031 `none` conversations fall in 3,703 families.
- **Real input is 1.8 times the planner estimate**, so the 150,000-token cap on the estimate admits
  conversations of up to about 270,000 real tokens. 368 sampled conversations have an estimate
  between 111,700 and 150,000, which is more than about 200,000 real tokens. If the model's context
  window is 200,000 tokens these come back as typed request failures, never as labels, so about 715
  of the 1,000,000 conversations (0.07 %) would end without a label for length.
- **Batch cache hits are best effort.** The smoke batch test did hit the cache (its input tokens
  matched the synchronous run), but the worst-case cost above assumes none do.
- **The chunk code is not committed.** It is in the working tree with tests; the v2 manifest should be
  written from a committed revision.

## Rehearsal with the new code (scratch data root, mock backend, no API calls, no S3)

Run on the Pod from a scratch worktree holding the uncommitted code, with a scratch data root whose
source is a link to the pinned source. Nothing was written under the real manifests or runs roots.

| step | result | time | peak memory |
|---|---|---|---|
| `plan` with `configs/sampling_v2.yaml`: sample and write manifests | 1,000,000 survey rows, 200 chunks; survey manifest 100.5 MB; smoke sample identical to v1's 100 | 27 min | 3.1 GB |
| `write-chunks`: one pass, one shard per chunk | 200 shards, 1,000,000 conversations, 2.8 GB | 8 min | 2.6 GB |
| `plan --chunk-index 0` from the source shards | 5,000 conversations, 12.0 M estimated tokens, 2 overlength | 3 min 16 s | 1.0 GB |
| `plan --chunk-index 0` from its chunk shard | same counts | 15 s | 1.1 GB |
| chunk 7 loaded from its shard against the same chunk built from the source | 5,000 of 5,000 views identical; family keys and token counts match the manifest | 0.6 s against 168 s | |
| `preflight` on a chunk manifest without approval | fails on `approved_by` only (and on S3, which the rehearsal switched off) | 13 s | |
| `run --mock-backends` on chunk 0 | 5,000 jobs seeded, 4,311 mock judgments, every injected failure type recorded | 9 min 43 s | 1.0 GB |

The mock run shows the ledger commits about 4 to 8 jobs per second on the network volume. Collecting a
real batch of 5,000 results will therefore take several minutes of ledger writes per chunk; that has not
been measured against the live API.

## How a chunk is run (after approval)

```
# once, on the Pod, from the committed revision: writes manifests/v2 (27 min), then one shard per
# chunk under <data root>/chunks/v2 (8 min, 2.8 GB of restricted text on the volume)
uv run wildchat-labeling plan --sampling-cfg configs/sampling_v2.yaml --split survey
uv run wildchat-labeling write-chunks --sampling-cfg configs/sampling_v2.yaml --split survey

# template manifest written and approved by the user (approved_by filled in), e.g.
#   run_id: bioscreen-1m / split: survey / sample_version: v2 / backends: [bio_screen_v2]
#   chunk: {size: 5000}
bash scripts/pod-chunk.sh <template.yaml> 0 bio_screen_v2     # chunk 0: submit, wait, collect, summarize
```
