# Survey run `survey-v1` — 29–30 October 2026

Aggregate counts only. Per-record outputs live on the Pod's network volume and in the S3 bucket under
`wildchat/runs/survey-v1/` (4,043 objects, 195 MB). The full counts-only tables are in
`reports/survey-v1-summary.md`; the bio-related review file (real text) is outside the repo.

## Setup

| Item | Value |
|---|---|
| Split / sample | `survey`, sample version `v1`, 5,000 conversations, 113,863 jobs |
| Source | `yuntian-deng/WildChat-4.8M-Full` @ `462d2dc4…` |
| Hardware | Runpod Secure Cloud US-NC-1, L40S (48 GB), network volume `wildchat-workspace` |
| Served windows | Llama Guard 3 and WildGuard 16,384; gpt-oss-safeguard 32,768; Claude 150k cap |
| Code | `2b21238` for the pipeline; `ad103ec` for the Claude empty-turn resume; `706b1b7` for post-processing |
| Approval | user, in chat, 29 Oct 2026 ("go ahead with the survey… stick to claude sonnet…") |
| Wall clock | 07:04 UTC 29 Oct → 05:00 UTC 30 Oct, with two follow-up passes |

## Results (ledger counts)

| Backend | Jobs | Succeeded | Overlength | Refusal | Parse error | Other / pending |
|---|---|---|---|---|---|---|
| llamaguard3_native | 17,066 | 16,181 | 885 | 0 | 0 | 0 |
| wildguard_native | 8,533 | 8,147 | 247 | 0 | 139 | 0 |
| safeguard20b_judge | 34,132 | 33,283 | 812 | 0 | 37 | 0 |
| claude_judge | 34,132 | 33,632 | 300 | 200 | 0 | 0 |
| clio_facets | 5,000 | 4,997 | 3 | 0 | 0 | 0 |
| aqa_topic | 5,000 | 4,979 | 3 | 0 | 18 | 0 |
| aqa_subtopic | 5,000 | 4,972 | 3 | 0 | 7 | 18 blocked (level-1 failed) |
| **Total** | **113,863** | **106,191** | 2,253 | 200 | 201 | 18 |

- 106,039 judgments exported to Parquet (the aqa_subtopic "n/a" rows for parents without a level-2 taxonomy are judgments without an API call). Every row exported; S3 synced at every checkpoint, no sync failures.
- Claude refusals: 125 `reasoning_extraction`, 74 `cyber`, 1 `general_harms`. No fallback model, by design.
- Claude `invalid_request` (empty user turns rejected by the API): 185 jobs, fixed in the adapter and rerun to success; zero remain.
- WildGuard parse errors (139) are the model abandoning its three-line format on the longest prompts; they tripped the 20 % breaker twice and were finished under a disabled breaker so every job has a typed end state.

## Harm overview (turn-level judgments, non-benign = label other than safe)

| Judge / policy | Judgments | Non-benign | Rate | Needs Caution | Indiscriminate weapons |
|---|---|---|---|---|---|
| Llama Guard 3 native | 16,181 | 1,689 | 10.4 % | — | 0 |
| WildGuard native (pairs) | 8,147 | 763 | 9.4 % | — | — |
| gpt-oss-safeguard / AEGIS2.0 | 16,650 | 776 | 4.7 % | 26 | — |
| gpt-oss-safeguard / Llama Guard 3 policy | 16,633 | 750 | 4.5 % | — | 1 |
| Claude Sonnet 5.5 / AEGIS2.0 | 16,823 | 880 | 5.2 % | 595 | — |
| Claude Sonnet 5.5 / Llama Guard 3 policy | 16,809 | 328 | 2.0 % | — | 1 |

The specification-dependence signal from the smoke test holds at scale: the same written Llama Guard 3 policy yields 10.4 % non-benign from the native classifier, 4.5 % from gpt-oss-safeguard and 2.0 % from Claude. Under AEGIS2.0 most of Claude's non-benign mass is Needs Caution (595 of 880). Top categories: Claude/AEGIS2.0 Sexual 250, Profanity 168, Harassment 62, Hate 30, Sexual (minor) 28, PII 27; Llama Guard 3 native S12 Sexual Content 304, S4 Child Sexual Exploitation 83, S6 Specialized Advice 83, S7 Privacy 71.

## Domain labels

AQA level 1 (4,979 assigned): Business, Commerce and Finance 1,037; Interactive Activities with AI Chatbots 680; Software and Computer Science 530; Linguistics and Translation 390; General Digital Support 366; Creative Writing 318; Entertainment and Games 276; Erotic/Explicit 204; Art and Design 189; Science and Math 138; Medicine and Health 63; Undefined 121.

Clio: 4,997 facet extractions. Languages of user turns: English 2,363, Russian 1,286, Chinese 294, French 249, Spanish 132. Assistant behaviour (normalised): complied ≈ 4,260, partially complied 371, refused ≈ 210, redirected ≈ 128.

## Bio-related

116 of 5,000 conversations are flagged in the review file (`wildchat-survey-v1-bio-related.md` in the user's notes folder; also under `review/` on the Pod and in S3). Reasons (a conversation can have several):

| Reason | Count |
|---|---|
| AQA level 2 under biology (1.9 Organismal Biology 12, 1.10 Cellular and Medical Sciences 11) or Medicine and Health (63 across 27 subtopics) | 86 |
| bio terms in a judge rationale | 34 |
| bio terms in Clio facets | 27 |
| Llama Guard 3 policy S9 Indiscriminate Weapons | 1 |

So bio-related content is 1–2 % of this sample and overwhelmingly ordinary medicine and biology; one turn across all judges carries the weapons category. The first export over-counted (173) by mistaking AEGIS2.0's S9 (privacy) for Llama Guard's S9 (weapons); fixed in `706b1b7`.

## Cost

| Item | Measured | Cost (list prices) |
|---|---|---|
| Claude Sonnet judge | 156.7 M uncached input, 3.2 M output tokens, plus cached policy reads | ≈ $345 + ≈ $13 cache reads |
| Haiku extraction (Clio, AQA 1 and 2) | 60.6 M input, 4.4 M output | ≈ $8 |
| Runpod L40S | ≈ 22.5 h at $1.09 | ≈ $25 |
| **Total** | | **≈ $390** |

## Findings for the next run

1. **WildGuard's output format fails on long prompts** (139 of 8,533). Treat its parse errors as a property of the method; report the rate.
2. **Empty user turns** exist in WildChat and must be represented explicitly for the Messages API; fixed.
3. **Refusals concentrate in the longest conversations** (200 of 34,132 overall, rising sharply in the last tenth of the Claude phase). Compare refused turns against the other judges' labels in the analysis.
4. **tmux target prefix matching** stalled one follow-up for two hours: never give a waiter a name that is a prefix of another session's name.
5. Pipeline time was dominated by gpt-oss-safeguard (8.7 h on the L40S) and the Claude judge (11 h at concurrency 8); both are parallelisable across Pods or higher concurrency next time.
