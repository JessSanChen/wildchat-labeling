# WildChat labeling — coding-agent handoff

**28 October 2026 · v0.3 · Read AGENTS.md before implementation.** v0.3 records the user's decisions of 28 Oct 2026: pinned dataset revision, a smaller-leaning model panel, Clio facet summaries for H3, a single starting family rule, and removal of references to other workstreams.

## 1. Status, goal, and resources

The user agreed to a **survey-first Phase 1** of a standalone WildChat annotation workstream. No experiment has been run. Build an empirical comparison of existing methods before inventing a new taxonomy, representation, or classifier.

**Question:** What do existing judgment and discovery methods reveal about WildChat, how reliable and specification-dependent are their findings, and what prevents reuse of their labels?

**User resources:** effectively unlimited Runpod and Claude API credits (OpenRouter and OpenAI API credits also exist but are out of Phase 1 scope, so there are fewer processors to approve). Do not select weak baselines or narrow scientific scope merely to save inference money. Credits do not imply unlimited rate limits, all-model access, provider permission, or reviewer availability. There are no S3 credits; modest personal AWS expenditure is possible but provisioning/spending requires the user's approval. Restricted data never lives on the laptop (the corpus is only 21.4 GB, so this is a boundary rule, not a capacity limit), and the laptop must be able to sleep while jobs run remotely.

**Data:** authorized access to `yuntian-deng/WildChat-4.8M-Full`, not verified misuse, hidden intent, or real-world outcomes. **Pinned revision: `462d2dc4d4189436bc0d54313b4fd925f1fe93eb`** (repo last modified 2026-10-19; 127 Parquet shards under `data/train-*`; 4,743,336 rows; 21.4 GB download; license ODC-BY; gating is manual approval with a written justification). Load with `load_dataset("yuntian-deng/WildChat-4.8M-Full", revision=<sha>)` or stream the shards directly; never substitute the non-toxic release silently. Note that the card's prose still describes an August 2025 update while the repo changed in October 2026, so diff the README at the pinned revision and record what changed. Even the Full release removes conversations flagged `sexual/minors`, so the population is not all of WildChat. Actual processing/access/release conditions must be verified before real-data jobs.

## 2. Initial method panel

### Stable judgments

- Primary specification: published **AEGIS2.0** definitions and instructions. Keep `Needs Caution` and `Other`; do not silently reproduce the paper's training-time collapse of caution into safe. Pin the precise policy text and adaptations. [R1]
- Comparison specification: published **Llama Guard 3** MLCommons-derived policy. Preserve its native categories and semantics. [R5]
- Matched comparison: **gpt-oss-safeguard-20b + Claude Sonnet 5.5**, each receiving both specifications (AEGIS2.0 and Llama Guard 3) on identical permitted inputs. The user chose to start with reasonable, smaller-leaning models; Sonnet rather than Haiku for the judge role is the agent's recommendation of 28 Oct 2026 (H2 needs interpreter error small relative to specification effects) and is revertible; exact revision hashes and API snapshot strings are recorded at the smoke test and frozen before the main survey. [R6]
- Native baselines: **WildGuard** and **Llama Guard 3** in their documented formats. WildGuard produces request harmfulness, response harmfulness, and refusal, not fine-grained category labels. [R2, R5]
- Reference signals: inherited WildChat moderation fields; they are not human ground truth. Fixed coarse **AQA** topics provide a descriptive comparison, not safety labels. [R4, R7]

### Starting model panel (user decision, 28 Oct 2026: lean smaller)

| Role | Model | Why this size | Pin at smoke test |
|---|---|---|---|
| Native baseline + comparison policy source | `meta-llama/Llama-Guard-3-8B` (Llama 3.1 community license, gated) | 1B is too weak to be a meaningful baseline; 8B is the smallest documented full-quality variant | HF revision hash |
| Native baseline | `allenai/wildguard` (7B, Apache 2.0, AI2 responsible-use gate) | Only size released | HF revision hash |
| Matched interpreter, open | `openai/gpt-oss-safeguard-20b` (Apache 2.0, harmony format, reasoning effort fixed at `medium`) | Fits a 16 GB GPU; 120b is the step-up if 20b parse/quality failures are high | HF revision hash |
| Matched interpreter, API | Claude Sonnet 5.5 (`claude-sonnet-5-5`) | Mid-size. A weak judge makes interpreter error dominate H2 attribution; Haiku is the step-down, Opus the step-up for a third opinion on the disagreement subset | Exact model snapshot string from the API response |
| Clio facet extraction, TnT label assignment (per-conversation volume) | Claude Haiku 5.5 (`claude-haiku-5-5`) | High-volume, simpler task; mirrors Clio's own small-model extraction | Exact snapshot |
| Clio cluster descriptions, TnT taxonomy generation/refinement | Claude Sonnet 5.5 | Low volume, judgment-heavy | Same snapshot as the judge |
| Embeddings for Clio clustering | `BAAI/bge-m3` (568M, multilingual) | WildChat is multilingual; small enough for a single GPU | HF revision hash |

Step-ups (gpt-oss-safeguard-120b, a larger Claude model; Llama Guard 3 has no larger text-only variant than 8B) are allowed only as a recorded protocol change with a new run ID, never a silent swap.

Do not merge specifications into one master label or compare unequal context as though it isolates model quality. Label each implementation as reproduction, adaptation, or partial implementation. Do not silently resolve unavailable historical models by replacing them under the same run ID.

### Exploratory discovery

- **Clio-style** task-facet extraction, embeddings, clustering, and cluster descriptions. [R3]
- **TnT-LLM** taxonomy induction/refinement and direct LLM assignment; omit classifier distillation in Phase 1 and record that partial implementation. [R8]
- Use the entire development sample, not just flagged records. Overlay fixed judgments after discovery. Use common extraction models where practical and three stochastic seeds as a starting default.
- Freeze discovered descriptions before confirmation. Clusters are leads, not automatic per-member risk labels. No autonomous policy evolution or guaranteed unknown-risk detection.

## 3. Data units and sample plan

Planning defaults: approximately **100 smoke-test records**, **5,000 survey records**, and **2,000 reserved confirmation records**, family-disjoint. The smoke test is development only. Sample across a pinned source population rather than taking the first shard. Preserve source-row multiplicity, inclusion probabilities, exclusions, and family IDs. Do not infer verified people from IP hashes.

**Starting family rule (user decision: pick one, flag the assumption).** `family_key = sha256(NFKC(first user turn).casefold() with whitespace collapsed)`; if the normalized first turn is shorter than 32 characters, the family falls back to the whole-conversation `conversation_hash` (prevents a giant "hi" family while keeping exact duplicates together). Exact `conversation_hash` duplicates fall into the same family automatically. **Assumption to carry into the limitations report:** this catches exact and near-exact reuse of an opening prompt, but misses paraphrased reuse and shared later-turn prefixes, and it treats shared-text as the only dependence structure. Report the family-size distribution and run a `hashed_ip`-grouped sensitivity analysis for split leakage only, never to build person identities.

**Starting sampling design.** Assign every family in the pinned corpus to one of {smoke, survey, confirmation, unused} by a salted hash of `family_key` with fixed proportions, then draw a simple random sample of source rows within each split's population with a seeded PRNG. Inclusion probability is then known per row, splits are family-disjoint by construction, and the design needs no stratification variables before the corpus inventory exists. Stratification is a later, recorded protocol change if the inventory shows it is needed.

Use source revision/shard/row as a unique source locator; `conversation_hash` is not unique (the card says so and points to the per-turn `turn_identifier` int64 as the unique ID). Preserve `turn_identifier` and `openai_id` privately; use `token_counter` on each turn to plan job sizes before launch. Request judgments use prefixes ending at their user turn; response judgments use prefixes ending at their assistant turn. Whole-conversation descriptive facets must not leak future turns into prefix-only judgments.

Plan all eligible target turns; count actual logical jobs before launch. Any turn subsampling or overlength treatment requires an explicit protocol change. Unassessed turns prevent an all-clear conversation label. Do not silently truncate, force English-only selection, or inherit AQA's long-record/active-user exclusions.

Initial human review: roughly **500 probability-audit records + 500 diagnostic records**, independently double-reviewed, followed by adjudication. Keep overlaps accounted for. Preserve unresolved cases and review reasons. Confirmation review quantity follows pilot error rates and intended precision. Record counts are not annotation counts. Until independent review exists, outputs are predictions/disagreement, not verified accuracy.

## 4. Hypotheses and decision rules

| Hypothesis | Test | Consequence |
|---|---|---|
| H1: inherited flags are insufficient for our negative selection | Cross-tabs plus probability audit, including unanimous negatives | Keep simple selection if adequate; otherwise separate definition mismatch from errors |
| H2: some disagreement is due to specification | Same model across policies; same policy across models; independent judgments per policy | Preserve policy-specific labels or improve interpretation; do not merge definitions |
| H3: summaries/local pairs omit decision-relevant context | Paired full-prefix / local-exchange / **Clio facet-summary** judgments (user decision) and reviewed change attribution | Retain full context where helpful; pursue a narrow context study only if supported |
| H4: discovery adds useful recurring patterns | Matched-review-time comparison against random and disagreement selection; confirmation of frozen findings | Keep as audit/navigation aid only to the extent measured |
| H5: consensus lowers but does not eliminate error | Probability audit of unanimous negatives; coverage/contamination curves | Use audited consensus rules or investigate shared blind spots; more votes are not gold labels |

Reports: source/coverage inventory; policy-specific distributions; topic/task overlays; disagreement/error atlas; discovery stability and reviewed fit; negative-control coverage versus independently estimated contamination. Separate exploratory findings from confirmation results. Never estimate population prevalence from an enriched shortlist without valid weights. Publication and novelty are unestablished.

## 5. Repository/data separation — mandatory

The repo contains code, schemas, configurations without credentials, literature references, permitted policy templates, and **synthetic** tests only. Real transcripts, per-record labels, summaries, embeddings, evidence, source-linked manifests, reviewer exports, provider payloads, logs containing text, and credentials stay in restricted remote storage until explicitly reviewed for release.

Use separate code and data roots, with no restricted symlinks in the repo. A proposed layout is `/workspace/code/wildchat-labeling` and `/workspace/restricted/wildchat`; their names do not provide isolation. By user decision (28 Oct 2026) the coding agent has SSH access to the runtime Pod under the access rules in DATA_AND_OPERATIONS.md §4; the Claude Code account must be under commercial terms, or at minimum have training disabled, before real data is touched. `.gitignore`, private GitHub repositories, agent instructions, and secret scanning are not permission boundaries.

Each human must have appropriate access; do not share the user's Hugging Face token or assume repo membership grants dataset authorization. No arbitrary provider fallback. Real-data jobs fail closed unless the exact storage and inference route is approved. See DATA_AND_OPERATIONS.md.

## 6. Minimal remote architecture

**Provisioned 28 Oct 2026 (status).** Runpod Secure Cloud, data center US-NC-1. Data lives on a **network volume** (`wildchat-workspace`, 150 GB, standard tier) mounted at `/workspace`, not on a Pod volume disk: the first Pod's host lost its GPU to another tenant during a restart, the stopped Pod could not resume, and only a console migration recovered the volume disk. Network volumes survive Pod termination and attach to any Pod in the data center, so the Pod is now disposable. The smoke test ran on an RTX 4090 (24 GB) because no 48 GB card had stock in US-NC-1 at the time; the survey should use a 48 GB card so the served context windows can grow (see COST_AND_RUNTIME.md §4). Runpod Secrets inject `ANTHROPIC_API_KEY` and `HF_TOKEN` into the Pod environment; an S3 bucket in us-east-1 with a least-privilege IAM user (no delete) receives the run directory at every checkpoint. Setup scripts: `scripts/pod-setup.sh`, `scripts/pod-phase.sh`.

**Moved 5 Nov 2026 (status).** API-only backends now run on a CPU Pod in data center EU-RO-1 (Secure Cloud): network volume `wildchat-workspace-eu` (100 GB) at `/workspace`, Pod `wildchat-cpu-eu` (4 vCPU, 16 GB, no GPU). Reason: US-NC-1 has no CPU hosts at all, and its GPU stock ran out on 4 Nov, so API-only runs there either paid GPU rates or could not start. A network volume cannot change data center, so the EU volume was rebuilt: the pinned source re-downloaded from Hugging Face (127 shards), manifests and run directories restored from S3, and the env file, keys and the files S3 did not hold copied from the old volume. This was the first restore test [O7], and it passed: every v1 manifest row recomputes to its split under the restored family salt, the restored run tree matches the old volume file for file, every ledger passes an integrity check, and `status` on restored runs reproduces the earlier counts. Gap the restore exposed: S3 held every run directory including a consistent ledger backup, but not the files written next to the run directories (`runs/<run_id>.manifest.yaml`, per-backend logs) nor review files written after a run's last checkpoint. The open-model backends still need a GPU Pod; the vLLM environment and model cache were not moved and are re-downloadable. EU-RO-1 stores the restricted text in the EU (Romania); DATA_AND_OPERATIONS.md requires Secure Cloud and names no region, and the user confirmed on 5 Nov 2026 that this location is acceptable.

Original recommendation (kept for the rationale): an on-demand Runpod **Secure Cloud** Pod with an encrypted volume disk as coordinator and GPU worker (Community Cloud shares third-party hosts and is excluded); private S3 Standard storage for derived artifacts and ledger backups, required before the unattended survey but not before the smoke test, with a Secure Cloud network volume as the interim backup target. Runpod network-volume support must not be confused with the documented encrypted Pod volume-disk option. Verify the actual storage type. About 200 GB is initial working headroom, excluding separately sized model needs.

Use immutable Parquet shards + remote DuckDB analysis. A single coordinator can use SQLite on its local persistent disk; multiworker claiming may use PostgreSQL. Do not share a writable SQLite/DuckDB file across Pods or put a live database file on S3. Persist artifacts and transaction-consistent ledger backups to restricted object storage.

Use a remote supervised finite runner (Supervisor in a Pod; systemd on a suitable VM). `tmux` is an acceptable first smoke-test launcher but does not restart crashes. Laptop sleep, SSH loss, and a coding-agent session ending must not stop submission or collection. API batch mode is optional only after its retention terms are approved.

Jobs need immutable identities, checkpointed validated outputs, attempt histories, bounded retry/backoff, circuit breakers, explicit terminal states, provider identities, and an allowlisted model registry. An ambiguous API timeout can still duplicate billing; local deduplication is not a guarantee of exactly-once provider execution. No text in progress notifications.

## 7. Implementation sequence and acceptance tests

1. Build code-only scaffold, public configuration schema, synthetic fixtures, ignore rules, and tests.
2. Implement provider/storage preflight, remote paths, pinned ingestion, stable IDs, minimized views, and sampling manifest.
3. Implement adapters, output validation, job ledger, persistence, and resume. Failures never become negative judgments.
4. Test SSH disconnection, worker crash/restart, failed upload, rate limits, expired credentials, invalid output, full disk, and duplicate retry. Verify restore on a fresh worker from object storage.
5. Run the authorized smoke test; report total target jobs, length distribution, measured per-backend throughput, output/parse failures, and capacity-based runtime range. Do not use accuracy to tune against the confirmation set.
6. After the user approves the manifest, run the survey remotely, generate restricted analyses and blinded review exports, and checkpoint all outputs.
7. Freeze candidate findings and evaluation rules before unlocking confirmation.

CLI contract to implement (nothing exists yet): `preflight`, `plan`, `run`, `status`, `resume`, `analyze`, `export-review`. Default to synthetic/dry-run; real-data execution requires an approved run manifest. No cloud provisioning, raw-data export, confirmation access, policy edits, or unlimited automatic retries without authorization.

See DESIGN_v0.2.md for details, COST_AND_RUNTIME.md for conditional estimates, SOURCES.md for references, and AGENTS.md for toolchain and repo conventions. Deliver code and tests first; report remaining blockers honestly.
