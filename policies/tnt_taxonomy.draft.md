---
spec_key: tnt_taxonomy
status: draft
source: "TnT-LLM (Wan et al. 2024, R8), phase 1 taxonomy generation + LLM assignment; distillation omitted"
source_url: https://arxiv.org/abs/2403.12173
source_version: "project v0.1"
sha256: null
adaptation_notes: "Taxonomy produced by the pipeline, then pinned as tnt_taxonomy_v<N>.md."
labels: [tnt_taxonomy]
categories: []
---

TnT-LLM assignment: the taxonomy is generated at run time from Clio request summaries and frozen into
a versioned file before assignment. Until that file exists this spec cannot be used for real jobs.
