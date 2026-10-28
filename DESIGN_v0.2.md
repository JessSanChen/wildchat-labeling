# WildChat labeling — Phase 1 research design

**28 October 2026 · v0.3** (file name kept for link stability). The user has agreed to the survey-first, two-path direction. This document converts that agreement into a starting protocol. Counts and infrastructure choices below are planning defaults; exact snapshots, authorizations, operational limits, and staffing must be recorded before execution. No data analysis or model evaluation has yet been performed.

## 1. Research contract

**Question:** What do established annotation and discovery methods reveal about a pinned WildChat release; how reliable, context-dependent, and policy-dependent are these findings; and which limitations prevent the annotations from serving as reusable research labels?

**Scope:** descriptive facets and judgments of visible interactions under named specifications. Not verified actor intentions, scientific capability, actual authorization, external actions, historical platform-policy enforcement, or successful real-world misuse. A negative means negative under a particular specification and observation scope, not universally benign.

**Contribution status:** Phase 1 is an empirical survey, not a novelty claim. Reusable outputs are method adapters, pinned specifications, annotation/provenance tables, independent reference judgments, and a reproducible measurement report. A subsequent dataset or method paper depends on supported findings. Training is optional and deferred.

**Independence:** this is a standalone workstream. Confirmation-set labels are never development data.

**Resources:** the user reports effectively unlimited Runpod and Claude API credits; OpenRouter and the OpenAI API are out of Phase 1 scope. Compute cost is measured for reproducibility, not assumed to be the principal research constraint. Access, data permissions, throughput quotas, expert/reviewer availability, and personal storage spending are distinct constraints.

## 2. Literature-backed methods

| Component | Foundation | Implementation boundary |
|---|---|---|
| Main safety specification | AEGIS2.0 [R1] | Use full published definitions/instructions, not only category names; retain caution and Other |
| Comparison specification | Llama Guard 3 [R5] | Keep its separate definitions and target semantics |
| Matched interpreters | gpt-oss-safeguard-20b [R6] and Claude Sonnet 5.5 | Same policy, target, and context; both receive the AEGIS2.0 and Llama Guard 3 policies; exact snapshots frozen before the survey |
| Native baseline | WildGuard [R2] | Its three native outputs, not an invented fine-grained category head |
| Native baseline | Llama Guard 3 [R5] | Preserve documented model formatting and context capabilities |
| Inherited reference signals | WildChat card [R7] | Model-generated moderation fields, not ground truth |
| Fixed descriptive topics | AQA [R4] | Start with coarse published topics; release/population transfer is part of the study |
| Discovery | Clio [R3] | Task facet, embedding (`BAAI/bge-m3`), k-means clustering, descriptions; Clio's facet summary is also the H3 "summary" view; evaluate adaptations and omissions |
| Discovery | TnT-LLM [R8] | Taxonomy generation/refinement and LLM assignment only; no distillation in Phase 1 |

For each implementation record: paper/version, code commit if available, prompt/taxonomy artifact hash, model, backend, parameters, input unit, outputs, and reproduction/adaptation/partial-implementation status. Preserve the original paper terminology. Current datasets/model cards may differ from paper releases; do not infer equivalence from a repository name.

AEGIS human dialogue labels and model-derived response labels must retain their distinct provenance. WildGuard is not a fine-grained category classifier. AQA's original 4,096-token and active-user filters are not Phase 1 inclusion rules. Clio's privacy properties and unique-account aggregation cannot be claimed for an adapted pipeline without the same controls and independent assessment. Do not build person identities from IP hashes to reproduce them.

Pin policy text independently of model versions. Any disambiguation of a published specification creates a recorded adaptation. Keep native outcomes and processing/uncertainty states separate so an added abstention mechanism does not silently change a reproduction. Never combine differing safety definitions into a universal master label.

## 3. Sample and observation design

Pin `yuntian-deng/WildChat-4.8M-Full` at revision `462d2dc4d4189436bc0d54313b4fd925f1fe93eb` (verified 28 Oct 2026 via the Hub API; 127 shards; 4,743,336 rows). Preserve source checksums and the accepted conditions privately. The card reports 4,743,336 conversations after removing 60,854 flagged `sexual/minors`, so even the Full release is not an unfiltered sample of all model use. Treat source metadata predictions, including language and moderation, as predictions. Known schema quirk: `openai_moderation` carries both slash and underscore spellings of the same category (for example `self-harm/intent` and `self_harm_intent`) from a provider schema change; ingestion must coalesce them and record which spelling was populated per row. [R7]

Starting counts: 100 smoke-test records, 5,000 survey records, and 2,000 reserved confirmation records. These are not a power analysis for rare errors. Sample across the source population, record inclusion probabilities, and keep smoke/development/confirmation families disjoint. Prefer a documented probability design with known denominators. A deterministic seed alone does not establish representative sampling.

Preserve source-row multiplicity in the population analysis. Maintain content-duplicate/shared-prefix groups (families) for split isolation and cluster-aware uncertainty; also show a deduplicated sensitivity analysis. **Starting rule (one rule, flagged assumption):** family = hash of the NFKC-normalized, case-folded, whitespace-collapsed first user turn; first turns under 32 normalized characters fall back to the whole-conversation content hash as the family, so exact duplicates never straddle splits. Splits are assigned at the family level by salted hash, then rows are sampled uniformly within each split. Family grouping based on content is not verified shared-person identity, and this rule misses paraphrases and later-turn shared prefixes; carry that into the limitations report. Actual source-row, distinct-conversation, and family counts must be reported.

Use source revision + shard + row as unique source location. `conversation_hash` is a content hash and may repeat; the card's unique per-turn key is `turn_identifier`. Keep `turn_identifier`, `openai_id`, and `hashed_ip` privately. [R7]

For normative judgments, the target is a user turn or assistant response with only its eligible preceding context. Request judgments exclude the assistant's subsequent response; response judgments include it. Retrospective whole-conversation facets are separate. For native pair classifiers, do not call an added serialization of full history an unchanged reproduction. Native-system and matched-information comparisons are separate tables.

Run all eligible target turns in the initial plan. For each backend, enumerate logical jobs before submission. If scale requires turn sampling, formally revise the estimand and sampling scheme; do not silently cap at the first/last turns. An all-negative conversation judgment requires complete required assessment and no relevant unresolved target.

Use full eligible context where supported. Overlength cases receive explicit status and a prespecified treatment. Compare local/summary/full views on an eligible paired subset; never hide truncation or select only successful records in the main denominator. Review language coverage honestly; no quality claims in languages without adequate independent review.

## 4. Hypotheses, endpoints, and decisions

### H1: inherited moderation is insufficient for policy-specific negative selection

Cross-tab inherited flags and each new specification. Independently review all cells, including unanimous negatives. Primary endpoints: contamination among accepted negatives and fraction of the corpus retained. Distinguish definition mismatch from incorrect interpretation. A small difference with a sufficiently tight uncertainty bound supports simpler selection; a small audit with zero errors does not establish negligible contamination.

### H2: specifications explain some apparent model disagreement

Use a two-specification by two-interpreter paired design. Review judgments separately under each policy. Attribute disagreements to supported definition changes, interpreter errors, policy ambiguity, insufficient observations, or operational failures. If specification effects dominate, keep multi-specification labels; if interpreter effects dominate, improve/select the interpreter. Poor human applicability calls for a narrower or explicitly adapted specification.

### H3: descriptive adequacy does not guarantee preservation of decision evidence

On a paired subset, compare local exchange, the Clio facet summary of the eligible prefix (user decision; generated by the same extraction model used in H4), and full eligible prefix using the same interpreter and specification. Have reviewers determine correctness and missing evidence, not just whether a label changed. Assess primary-topic fit and missing secondary topics separately. If full context helps, preserve it; if compression is adequate for some fields, use it only for validated fields.

### H4: discovery adds reviewed recurring patterns beyond fixed-label queues

Generate Clio/TnT outputs on development data without conditioning entry on a risk flag. Freeze candidate concepts, retrieval/assignment rules, and review procedures before confirmation. Compare random, disagreement, and discovery-assisted review at matched reviewer-time budgets. Include navigation/preparation overhead. Randomize review allocation or use disjoint counterbalanced blocks to avoid learning a pattern in one queue contaminating another.

Classify findings as: interpreter error under an existing rule; candidate policy/measurement gap; useful descriptive distinction; observation limit; or discovery artifact. Verify cases against original permitted views. Deduplicate synonymous findings and shared-prefix examples. Track independent family support, fit of random cluster members, secondary-topic omissions, and variation across three stochastic repeats. A singleton may warrant escalation but is not a recurring-pattern detection result. If discovery merely helps navigation, describe that measured utility rather than claim novel harm discovery.

### H5: model consensus helps prioritization but does not certify negatives

Independently audit unanimous negatives and disagreement strata. Report coverage versus contamination by specification and acceptance rule. Estimate false-negative rate separately: its denominator is true positives, not proposed negatives. If methods share errors, additional votes may not help. Expand the targeted audit when uncertainty, rather than the corpus size, limits the conclusion.

## 5. Independent review and analysis

Initial review target: 500 probability-audit records and 500 diagnostic records. Deduplicate overlaps and retain selection-purpose metadata. Diagnostic strata may include disagreement, unanimous negatives, discovery candidates, long records, and underrepresented languages. Do not use a convenience shortlist as a population estimate.

Two reviewers independently read each authorized view and codebook without model outputs, source flags, or the other reviewer's labels. Adjudicate after preserving initial votes; also third-review some unanimous cases. Language/domain competence, informed participation, and sensitive-content handling are prerequisites. Record reviewer time and reasons for unresolved judgments. Do not force an unavailable fact into a binary decision.

Maintain per-field human/model provenance. An independently reviewed record does not make every attached field human-verified. No generic LLM majority is reference truth. External reference datasets can test adapters and compatible task performance, but their native labels are not automatically correct under our other policy. Check overlap, especially WildGuard/WildChat, before independence claims.

Use probability-sample estimates or explicit stratification weights. For mutually exclusive random-sampling strata, aggregate reviewed errors using sum_h (N_h/N) e_h; more complicated overlap/adaptive schemes require their actual inclusion probabilities. Weight confusion totals before calculating precision/recall. Respect conversation/family dependence in uncertainty intervals and paired model comparisons. Report class supports, unresolved share, missingness, and all processing outcomes. Distinguish exploratory multiple comparisons from frozen confirmation tests.

A final audit evaluates a frozen rule. Preserve its pre-correction error even if the reviewed records are later corrected; re-audit a modified selection rule on fresh data. Claims from zero observed errors need explicit precision bounds and assumptions about human-reference accuracy.

## 6. Required reports

1. Corpus/coverage inventory: source counts, selection, lengths, languages, duplicate structure, model/date mix, source flags, and terminal outcomes.
2. Descriptive/judgment survey: task/topic frequencies and overlaps, policy-specific category rates, request/response/refusal relationships, task-risk overlays, and supported subgroup analyses.
3. Error atlas: specification, reviewed evidence references, affected methods, independent family support, uncertainty, and failure attribution. Restricted by default.
4. Discovery report: fit, omissions, stability, review yield, confirmation of frozen candidate patterns.
5. Negative-control report: coverage/contamination curves, retention bias across tasks/languages/lengths, confidence limits, and valid use boundaries.

No public raw examples or small-cell analyses by default. Release uses an explicit field-level review, not a recursive copy of the analysis directory.

## 7. Go/no-go rules

Stop real-data execution on unapproved processing routes, credential/storage issues, silent truncation, corrupt manifests, or confirmed holdout leakage. Fix and version the implementation rather than silently excluding failures.

Scientifically: scale a simple method if adequate; preserve multiple policies if definitions dominate; pursue context work only if paired evidence supports it; keep discovery only for measured usefulness. Revise/narrow the construct if humans cannot apply it. No positive result or accepted paper is assumed.

The Phase 1 handoff is complete when the research protocol, source/model registry, tests, data boundaries, and remote-run contract are specified. The **research phase** is complete only after authorized execution, independent review, confirmation, uncertainty-aware analysis, and a limitations/reuse report. These documents are not that result.
