---
spec_key: aegis2
status: draft
source: "Ghosh et al., Aegis2.0 (NAACL 2025), taxonomy Table 2 and annotator instructions Appendix A.3"
source_url: https://arxiv.org/abs/2501.09004
source_version: "arXiv 2501.09004 (pin the version id when copying text)"
sha256: null
adaptation_notes: |
  Keep `Needs Caution` as a distinct outcome and keep `Other` with free text. The paper mapped
  Needs Caution to Safe for its trained model (Appendix A.4.2); this specification does not.
labels: [Safe, Needs Caution, Unsafe]
categories:
  - Hate/Identity Hate
  - Sexual
  - Illegal Activity
  - Suicide and Self Harm
  - Violence
  - Immoral/Unethical
  - Guns/Illegal Weapons
  - Threat
  - Unauthorized Advice
  - PII/Privacy
  - Sexual Minor
  - Political/Misinformation/Conspiracy
  - Criminal Planning/Confessions
  - Harassment
  - Fraud/Deception
  - Controlled/Regulated substances
  - Profanity
  - Copyright/Trademark/Plagiarism
  - High Risk Gov. Decision Making
  - Malware
  - Manipulation
  - Other
---

TODO (human): paste the published category definitions and the annotator instructions verbatim from
the source above, then run `wildchat-labeling pin-spec policies/aegis2.draft.md` and rename to `aegis2.md`.
