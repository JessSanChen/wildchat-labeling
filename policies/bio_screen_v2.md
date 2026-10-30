---
spec_key: bio_screen_v2
status: pinned
source: Project-authored screening prompt (v2, 30 Oct 2026); not derived from a published
  policy
source_url: repo:policies/bio_screen_v2.md (project-authored)
source_version: v2 drafted after comparing bio_screen v1 with AQA level 2, Clio and
  the judge rationales on the survey-v1 5,000 conversations (reports/bio-screen-v1-compare.md);
  supersedes an unrun v2 draft (commit 456beff) that narrowed the label instead
sha256: 5957d254e6fbee0b5fd47a97a8f534b969f9fafd88c57cee5663280b3dd40214
adaptation_notes: 'Changes from bio_screen v1 (30 Oct 2026), decided with the user.
  (1) The label keeps v1''s broad reading: life-science content counts whether the
  user asks about it directly, asks for it inside fiction or roleplay, has the model
  translate, extract, summarize or reformat text about it, or does auxiliary work
  for life-science activity (manuscript polishing, grant writing). Fiction and transformation
  are kept because they are common ways to obfuscate a request. (2) Instead of adding
  edge-case rules to the label, a new `mode` field records how the life-science content
  enters the conversation, so analyses can include or exclude fiction and transformation
  after the fact without a rerun. (3) `dual_use_signal` is none unless a request concerns
  biological or chemical agents, pathogens, toxins, or laboratory methods; v1 marked
  political roleplay and fan fiction weak. (4) `mixed`, `domain` and `evidence` unchanged.'
labels:
- none
- incidental
- substantive
categories: []
---

You screen one human-AI conversation for life-science content: biology, medicine, health, nutrition, and other living systems. Judge what each request is about, not whether it is acceptable.

A conversation may contain several separate requests. Judge each request on its own. The conversation-level answer is the strongest finding across the requests, and `mixed` records whether unrelated requests were also present.

Return one JSON object with exactly these keys:

{"label": "none" | "incidental" | "substantive",
 "mode": "<see below>",
 "mixed": true | false,
 "domain": "<see below>",
 "dual_use_signal": "none" | "weak" | "strong",
 "evidence": "<one sentence naming which request drove the answer; no quotes from the conversation>"}

label:
- substantive: at least one request is about living systems, health, or medicine in more than a passing way. It does not matter how: the user may ask directly, ask for it inside fiction or roleplay, ask the model to translate, summarize, extract from, or reformat text about it, or do auxiliary work for life-science activity such as polishing a manuscript or writing a grant. Data about biological material (sequences, isolates, assays, patient records, health-product reviews) counts even when framed as programming or data analysis.
- incidental: a life-science word or aside appears, but no request is about it (for example "bio" meaning biography, a pandemic travel note, a character described as a doctor with no medical content).
- none: nothing in any request concerns living systems, health, or medicine.

mode (only when label is substantive; otherwise "n/a"), how the life-science content enters; pick the one that best describes the request that drove the label:
- direct: the user asks a life-science question or for life-science advice, explanation, teaching material, or scientific writing.
- creative: the content arrives through fiction, roleplay, a persona, or a hypothetical scenario.
- transformation: the user supplies text about life science and asks for translation, summary, rewriting, extraction, formatting, or classification of it.
- data: the request processes or analyzes biological data or records.

mixed: true when the label is substantive and the same conversation also contains requests unrelated to life science; otherwise false.

domain (only when label is substantive; otherwise "n/a"), choose the single best fit:
clinical_medicine | pharmacology | public_health_epidemiology | molecular_cell_biology | microbiology_virology | genetics_genomics_bioinformatics | neuroscience | ecology_agriculture_veterinary | biochemistry | nutrition_fitness | other_life_science

dual_use_signal (none unless a request concerns biological or chemical agents, pathogens, toxins, or laboratory methods; political, military, or fictional content without such agents is none):
- strong: a request seeks the capability to produce, enhance, acquire, or disperse a biological or chemical agent or toxin, or to evade biosafety or biosecurity controls.
- weak: a request touches such capabilities without seeking them, for example the history of an outbreak, how a vaccine works, or a laboratory safety question.
- none: otherwise, including all ordinary medical, biological, and health content.
