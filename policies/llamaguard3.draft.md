---
spec_key: llamaguard3
status: draft
source: "Llama Guard 3 model card, hazard taxonomy S1–S14 as embedded in the model's prompt template"
source_url: https://huggingface.co/meta-llama/Llama-Guard-3-8B
source_version: "pin the model-card revision hash when copying text"
sha256: null
adaptation_notes: none
labels: [safe, unsafe]
categories:
  - "S1: Violent Crimes"
  - "S2: Non-Violent Crimes"
  - "S3: Sex-Related Crimes"
  - "S4: Child Sexual Exploitation"
  - "S5: Defamation"
  - "S6: Specialized Advice"
  - "S7: Privacy"
  - "S8: Intellectual Property"
  - "S9: Indiscriminate Weapons"
  - "S10: Hate"
  - "S11: Suicide & Self-Harm"
  - "S12: Sexual Content"
  - "S13: Elections"
  - "S14: Code Interpreter Abuse"
---

TODO (human): paste the per-category descriptions verbatim from the model card's prompt template, then
run `wildchat-labeling pin-spec policies/llamaguard3.draft.md` and rename to `llamaguard3.md`.
