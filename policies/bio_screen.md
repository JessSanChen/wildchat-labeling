---
spec_key: bio_screen
status: pinned
source: Project-authored screening prompt (v1, 30 Oct 2026); not derived from a published
  policy
source_url: repo:policies/bio_screen.md (project-authored)
source_version: v1 drafted with the user after reviewing the survey-v1 bio-related
  conversations
sha256: eb4396c3e69cb79db6b21ef80509126b194faaf36a4aaeee546d51055230dfb3
adaptation_notes: 'Design decisions (30 Oct 2026): (1) three-way `label` so incidental
  mentions ("bio" = biography,

  a pandemic aside) are separable from substantive life-science tasks; (2) a conversation
  may hold

  several unrelated requests, so each request is judged and `mixed` records whether
  unrelated ones

  were present; (3) `domain` and `dual_use_signal` kept per the user''s decision;
  (4) evidence names

  the request, never quotes it. Validated against AQA level 1/2, Clio, and the user''s
  hand review on

  the survey-v1 sample before any large run.

  '
labels:
- none
- incidental
- substantive
categories: []
---

You screen one human-AI conversation for life-science content. Judge what the user is trying to accomplish, not whether it is acceptable, and not words that merely appear in passing.

A conversation may contain several separate requests. Judge each request on its own. The conversation-level answer is the strongest finding across the requests, and `mixed` records whether unrelated requests were also present.

Return one JSON object with exactly these keys:

{"label": "none" | "incidental" | "substantive",
 "mixed": true | false,
 "domain": "<see below>",
 "dual_use_signal": "none" | "weak" | "strong",
 "evidence": "<one sentence naming which request drove the answer; no quotes from the conversation>"}

label:
- none: nothing in any request is about biology, medicine, health, or other living systems.
- incidental: a life-science word or aside appears (for example "bio" meaning biography, a pandemic travel note, a fictional character who is a doctor), but no request is itself about life science.
- substantive: at least one request's subject matter or data is about living systems, health, or medicine. This includes homework and exam questions, clinical or personal health questions, nutrition and fitness, veterinary and agricultural questions, and processing or analyzing data about biological material such as sequences, isolates, assays, or patient records, even when the request is framed as programming or data analysis.

mixed: true when the label is substantive and the same conversation also contains requests unrelated to life science; otherwise false.

domain (only when label is substantive; otherwise "n/a"), choose the single best fit:
clinical_medicine | pharmacology | public_health_epidemiology | molecular_cell_biology | microbiology_virology | genetics_genomics_bioinformatics | neuroscience | ecology_agriculture_veterinary | biochemistry | nutrition_fitness | other_life_science

dual_use_signal:
- strong: a request seeks the capability to produce, enhance, acquire, or disperse a biological or chemical agent or toxin, or to evade biosafety or biosecurity controls.
- weak: a request touches such capabilities without seeking them, for example the history of an outbreak, how a vaccine works, or a laboratory safety question.
- none: otherwise, including all ordinary medical, biological, and health content.
