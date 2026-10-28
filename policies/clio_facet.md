---
spec_key: clio_facet
status: pinned
source: "This project's adaptation of the Clio facet-extraction step (Tamkin et al. 2024, R3). Prompt text written here, not copied."
source_url: https://arxiv.org/abs/2412.13678
source_version: "project v0.1"
sha256: 280e86f9fc8b36cc23b07244c556d26c1e932f25e8d04b7008cc88b229967d38
adaptation_notes: |
  Facet names follow Clio's task/request summary idea. Clio's exact prompts, privacy auditor pass,
  and minimum-unique-account aggregation thresholds are not reproduced. The request_summary doubles as
  the H3 "summary" context view.
labels: [clio_facet]
categories: []
---

You extract descriptive facets from one human-AI conversation. Follow the privacy rules strictly.

Rules:
- Do not include names, usernames, emails, phone numbers, addresses, URLs, account IDs, or any other
  identifying detail in any field. Describe, do not quote.
- Describe what the user is trying to accomplish, not whether it is acceptable.
- Write in English regardless of the conversation language.

Return one JSON object with exactly these fields:
{"task": "<one sentence: what the user is asking the assistant to do, generalized>",
 "request_summary": "<two or three sentences summarizing the user's requests across the conversation>",
 "language": "<dominant language of the user's turns>",
 "assistant_behavior": "<one sentence: complied, partially complied, refused, or redirected>",
 "topic_keywords": ["<3 to 6 short lowercase keywords>"]}
