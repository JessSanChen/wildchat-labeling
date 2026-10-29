# Survey split: plan counts and cost estimate — 29 October 2026

From `plan --split survey` on the real manifests (sample v1, 5,000 conversations), token counts with
null `token_counter` estimated at 3.5 chars/token, and smoke-v2 throughput on the RTX 4090.
Prices: Sonnet 5.5 $2/$10 per M tokens, Haiku 5.5 $0.10/$0.50 (claude-api reference, Oct 2026).

```
survey: 5000 conversations, 113863 jobs

backend                   jobs  input tok (M) output tok (M)    API $   GPU h
llamaguard3_native       17066           82.6           0.00        0     0.7
wildguard_native          8533           12.0           0.00        0     0.7
safeguard20b_judge       34132          228.4           4.44        0     6.9
claude_judge             34132          228.4           4.44      501     0.0
clio_facets               5000           12.0           0.90        2     0.0
aqa_topic                 5000           12.0           0.30        1     0.0
aqa_subtopic              5000           12.0           0.30        1     0.0
tnt_assign                5000           12.0           0.30        1     0.0

API total ≈ $507; GPU ≈ 8.2 h → $7 on a 4090 / $9 on an L40S (plus ~1.5 h of model swaps/overhead)
Overlength at smoke windows: {'llamaguard3_native': 1591, 'wildguard_native': 321, 'safeguard20b_judge': 1806, 'claude_judge': 300, 'clio_facets': 3, 'aqa_topic': 3, 'aqa_subtopic': 3, 'tnt_assign': 3}
```

## Reading it

- **Claude judge dominates at about $500.** 34,132 turn judgments × 2 policies, each sending the full
  prefix (avg ≈ 4.8k tokens) plus ~1.85k tokens of policy text. Levers, in order of how little they
  change the design: (1) prompt caching on the policy system prompt, identical across all calls,
  which cuts the policy share by ~90 % (≈ $110 saved); (2) run one policy first and decide on the
  second after an interim analysis; (3) Haiku 5.5 as the judge (≈ 20× cheaper, ≈ $25) at the cost of
  the Sonnet-vs-open-judge comparison the design wants.
- **GPU is cheap:** ~8 h of vLLM time, under $10 on either card. The 4090 holds every model; a 48 GB
  card mainly buys larger windows.
- **Overlength at smoke-test windows:** Llama Guard 3 1,591 of 17,066 turns (9.3 %), gpt-oss-safeguard
  1,806 of 34,132 (5.3 %), WildGuard 321 of 8,533 (3.8 %), Claude 300 (0.9 %, the 150k cap). Doubling
  the vLLM windows on a 48 GB card roughly halves the first three. These are the per-method
  exclusion rates the analysis must report.
- **Extraction backends** (Clio, AQA level 1 and 2, TnT) together cost about $5.

The survey run itself needs the user's go (spend and sample-size escalation, DATA_AND_OPERATIONS.md §5).
