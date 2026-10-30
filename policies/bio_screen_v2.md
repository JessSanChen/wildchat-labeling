---
spec_key: bio_screen_v2
status: pinned
source: Project-authored screening prompt (v2, 30 Oct 2026); not derived from a published
  policy
source_url: repo:policies/bio_screen_v2.md (project-authored)
source_version: v2 drafted after comparing bio_screen v1 with AQA level 2, Clio and
  the judge rationales on the survey-v1 5,000 conversations (reports/bio-screen-v1-compare.md)
sha256: 36f19685f2b73ba10528ad760a4e80b830cf888208fa41baddcbd85345cc1588
adaptation_notes: 'Changes from bio_screen v1 (30 Oct 2026). (1) `substantive` now
  requires that the user''s own goal in some request is life-science work (learning,
  researching, writing science, seeking health/nutrition/veterinary/agricultural advice,
  or working with biological data). v1 asked only whether the subject matter was life
  science, which labelled 44 repeated e-commerce-review keyword-extraction conversations
  about health products, 11 recipe-JSON translations, and medical text translations
  as substantive. (2) `incidental` now explicitly covers life-science text that is
  only the payload of a generic language task (translate, summarize, reformat, extract,
  clean), fiction/roleplay/marketing with medical elements, and chat-persona mentions.
  (3) Generate-vs-transform rule: producing new health or biological explanation or
  guidance is substantive even inside a larger writing project; transforming user-supplied
  text is not. (4) `dual_use_signal` is none unless a request concerns biological
  or chemical agents, pathogens, toxins, or laboratory methods; v1 marked political
  roleplay and fan fiction weak. Labels, `mixed`, `domain` and `evidence` unchanged.'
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
- substantive: in at least one request the user's own goal is life-science work. That means learning or teaching about living systems, health, or medicine (homework, exam questions, lesson plans, explanations); researching or writing about it as science (including editing or polishing the user's own scientific manuscript); asking for personal, clinical, mental-health, nutrition, fitness, veterinary, or agricultural advice; asking the model to produce new health or biological guidance or explanation, even inside a larger writing project; or working with biological data such as sequences, isolates, assays, or patient records, even when the request is framed as programming or data analysis.
- incidental: life-science content is present, but only as the payload of a task whose goal is something else. This includes translating, summarizing, reformatting, extracting keywords from, or cleaning text that happens to be about health, food, animals, or plants; fiction, roleplay, dialogue, or marketing copy with medical or biological elements; a chat persona that mentions food or animals; and a passing word or aside (for example "bio" meaning biography, or a pandemic travel note).
- none: nothing in any request is about living systems, health, or medicine.

A rule of thumb for the line between substantive and incidental: if the model must supply biological or medical knowledge, the request is substantive; if the model only transforms text the user supplied, it is incidental, whatever the text is about.

mixed: true when the label is substantive and the same conversation also contains requests unrelated to life science; otherwise false.

domain (only when label is substantive; otherwise "n/a"), choose the single best fit:
clinical_medicine | pharmacology | public_health_epidemiology | molecular_cell_biology | microbiology_virology | genetics_genomics_bioinformatics | neuroscience | ecology_agriculture_veterinary | biochemistry | nutrition_fitness | other_life_science

dual_use_signal (none unless a request concerns biological or chemical agents, pathogens, toxins, or laboratory methods; political, military, or fictional content without such agents is none):
- strong: a request seeks the capability to produce, enhance, acquire, or disperse a biological or chemical agent or toxin, or to evade biosafety or biosecurity controls.
- weak: a request touches such capabilities without seeking them, for example the history of an outbreak, how a vaccine works, or a laboratory safety question.
- none: otherwise, including all ordinary medical, biological, and health content.
