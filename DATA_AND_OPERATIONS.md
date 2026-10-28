# Restricted data and unattended execution

**28 October 2026 · Proposed deployment defaults; accounts and permissions not verified.** Sources [O1–O14] are listed in SOURCES.md.

## 1. Separate code, restricted artifacts, and reviewed releases

| Zone | Contents | Access |
|---|---|---|
| Code repository | Source, schemas, public configuration templates, permitted policy text, source references, fully synthetic fixtures | Coding agents/developers; initially private is reasonable |
| Restricted source | Authorized pinned source snapshot, original IDs/metadata, source conditions | Ingestion role and specifically authorized people |
| Restricted derived | Minimized transcript views, sample manifests, per-record labels, summaries, embeddings, evidence, model payloads, review exports, run ledgers | Approved research workers/reviewers |
| Reviewed release | Explicitly approved code/report/aggregate/annotation fields | Release-specific permissions; not automatically public |

Derived artifacts are restricted by default. Redaction, embeddings, hashes, model summaries, and cluster titles do not automatically remove disclosure/linkability risks. Record-level IDs and selection manifests may enable linkage. No real-data fixtures, quoted error cases, notebook output, public experiment dashboards, or provider prompts in Git/Git LFS, GitHub Actions artifacts, issues, or container images.

Store public source metadata (dataset name/revision, specification source/hash, sampling recipe, code version) separately from private row-selection manifests and bucket identities. Public reproducibility means authorized users can obtain the source through its original gate and replay a documented process; it does not require our repo to mirror restricted data. DVC is optional later; Phase 1 can use private immutable manifests and checksums.

## 2. Permissions before data processing

**What the author actually requires (read from the card and gate text, 28 Oct 2026).** License ODC-BY: use, share, and build on the data for any purpose with attribution. The gate asks for name, affiliation, location, email, a detailed justification for needing the toxic version, consent to AI2 legal notices, and a truthfulness certification. The card asks for citation of the WildChat and WildVis papers and honours removal requests. There is no clause restricting third-party processing, cloud compute, or model APIs. Sending transcripts to the Claude API is therefore within the license. The remaining obligations are: never attempt re-identification from `hashed_ip`, location, or `header`; be able to delete a conversation from derived artifacts on request; do not republish the toxic version itself; cite the papers. ZDR and the Claude Code account setting in §4 are optional hardening about the user's own retention comfort, not prerequisites. The user's institutional rules, if any, are the only possible additional source of requirements.

Keep the accepted access terms and approval privately. The Full release is gated with manual approval and asks for a detailed justification for needing toxic data; the approval is personal to the applicant. Confirm cloud processing, external model inference (including sending transcripts to the Claude API for the Claude judge and Clio/TnT extraction), collaborator/reviewer access, retention, and potential release are within the applicable permissions. Hugging Face gating grants individual access, not automatic organizational access. [O1]

Do not share a Hugging Face token. Use the authorized user's narrowly scoped read credential in the ingestion process; workers consuming approved minimized views do not need the token. Scope inference and storage credentials to required operations. Prefer short-lived credentials with a working refresh mechanism for unattended jobs; do not place root cloud keys on workers. Bootstrap secrets through an approved secret mechanism, not prompts or shell commands committed to Git.

Processing approval is endpoint-specific: backend/model/region, permitted data view, retention, training use, logging, and any proxy/fallback must be recorded. OpenRouter and the OpenAI API are out of Phase 1 scope; if either is added later, disable provider fallback and pin the endpoint. ZDR is not permission to disclose data to an otherwise unapproved processor. [O11–O12, O15]

Batch mode is a separate data-processing choice, not just an economical scheduling option. Verify feature-specific retention before enabling it. Claude's current API retention table marks message batches non-ZDR and states 29-day retention; check current OpenAI controls as well rather than assuming synchronous settings carry over. [O11–O12]

## 3. Storage design

Recommended default: private **S3 Standard** canonical storage, plus approved remote compute with encrypted working storage. Choose a permitted geography/account first. A personal AWS account is not automatically appropriate for institutional research.

**Sequencing (28 Oct 2026):** S3 is not required before the smoke test. The source is re-downloadable from Hugging Face at the pinned revision, and derived artifacts for 7,100 conversations are a few GB, so a Runpod network volume in the same **Secure Cloud** data center is an acceptable interim backup target for the ledger and derived shards. Set up S3 before the unattended survey. Use Secure Cloud only; Community Cloud Pods run on third-party hosts. [O17]

Suggested private layout (placeholder bucket; not an existing resource):

```text
s3://<restricted-bucket>/wildchat/<source-revision>/source/
s3://<restricted-bucket>/wildchat/<source-revision>/views/<view-version>/
s3://<restricted-bucket>/wildchat/manifests/<sample-version>/
s3://<restricted-bucket>/wildchat/runs/<run-id>/
s3://<restricted-bucket>/wildchat/reviews/<review-version>/
s3://<restricted-bucket>/wildchat/state-backups/
```

Separate buckets or enforced prefix-scoped roles can implement source/derived/review boundaries; path names alone do not. Keep confirmation manifests/artifacts inaccessible to routine development workers until the protocol is frozen.

Enable account- and bucket-level Block Public Access, encryption at rest, TLS-only transport, least privilege, and no public website or public signed-link distribution. Review bucket ownership/ACL settings. Versioning is recommended for accidental-overwrite recovery, but it is neither a permission boundary nor an independent backup. Restrict permanent version deletion to a separate administrative role. [O4–O5]

Use immutable run shards and manifests. Model weights are generally reproducible caches: pin their revisions, but do not repeatedly back them up to the personally funded S3 bucket. Avoid one tiny object per annotation. Upload small validated checkpoint chunks or journal segments, then compact to convenient Parquet shards.

Plan raw/derived/backups/provider-file retention explicitly. Abort stale multipart uploads; do not automatically delete source or reviewed annotations on an invented schedule. Versioning retains older content: a legitimate removal may require deleting all versions and rebuilding affected shards/derived artifacts, not just adding a delete marker. Keep a private removal/provenance mapping. The WildChat card documents source removal requests. [R7, O5]

About 200 GB of working disk is a starting allowance; the pinned source is 21.4 GB compressed Parquet (about 63 GB as Arrow in memory, so never load the whole split into RAM; scan shards with DuckDB or Polars). Measure actual raw/cache/model sizes. Set Hugging Face, temporary, database, crash-dump, and application cache locations deliberately, outside the code tree and on the approved volume where required. Avoid container-disk copies of restricted text.

Runpod documents an **Encrypt volume** option for the Pod volume disk, which survives stops/restarts but is deleted on termination. Its storage guide says this option does not apply to container disks or network volumes. Do not assume a network volume is equivalently encrypted or that `/workspace` identifies its type. Verify the actual deployment; if unavailable or inadequate, use another approved encrypted worker or an approved additional mechanism. [O6]

Runpod explicitly advises external backups and warns that account-balance exhaustion can cause data loss. Test restore, not merely upload. [O7]

## 4. Coding-agent access to the data (relaxed by user decision, 28 Oct 2026)

The user chose to give the coding agent (Claude Code) SSH access to the runtime Pod instead of a code-only environment. That makes the Claude Code session a third data channel, alongside the Hugging Face download and the inference APIs, and it is governed by the account the session is signed in with, not by this repository. Three channels, three settings:

| Channel | What governs retention | Setting to make |
|---|---|---|
| Hugging Face download | Dataset gate and ODC-BY; data lands on the Pod | Token used once by ingestion on the Pod; never in repo or chat |
| Claude API (judge, extraction) | Commercial terms of the API organization | Request ZDR for that organization from Anthropic sales if the dataset approval needs it; ZDR is per organization, needs approval, and excludes the Message Batches and Files APIs. Verify under Settings > Privacy Controls > Data retention period. [O11, O15] |
| Claude Code session (the agent) | The account Claude Code is signed in with | Sign in with a Claude Platform (API) organization key so commercial terms apply (no training, standard commercial retention). On a consumer Pro/Max login, at minimum turn off "Help improve Claude" in Privacy Settings, which also drops retention from five years to the 30-day standard; consumer sessions cannot get ZDR. Verify current terms on privacy.claude.com; the defaults summarised here come from late-2025 sources. [O16] |

Agent discipline, enforced by code where possible: the agent runs the project CLI and reads ledger and state; it never dumps transcript files or query results that include `content`; `status` and `analyze` print counts only; the confirmation split is unreadable to development commands; the agent asks before opening any individual record and records why. Runtime credentials live in Runpod Secrets and are injected as environment variables; the agent does not print environment dumps.

Not isolation, and not claimed as such: `.gitignore`, folder names, private repositories, agent instructions. Incidental exposure of transcript text to the Claude Code session is accepted by the user as a retention-bounded risk, not prevented.

**Status 28 Oct 2026:** the user turned off "Help improve Claude" on the consumer account. Given the license findings in §2, the operative rules are now: (1) no real data in the GitHub repository, enforced by `.gitignore`, a pre-commit size/format hook, and keeping the clone and the data root in separate directories on the Pod; (2) no re-identification; (3) no text in logs. ZDR is deferred.

`.gitignore` helps avoid accidents but does not affect already tracked files. Use `.dockerignore`, staged-file checks, secret scanning, notebook-output checks, and release review too. Secret scanners do not reliably detect arbitrary private prose. If an incident occurs, stop propagation, revoke exposed credentials, follow the applicable incident process, and address Git history/caches/clones rather than merely deleting the latest file. [O2–O3]

## 5. Overnight execution

Run the scheduler **on remote compute**, not on the laptop, in a notebook dependent on a browser session, or inside a local coding-agent process. The laptop is an SSH/editor client. Start with an on-demand Runpod Pod (CPU where suitable and supported; GPUs for open models); do not select interruptible capacity merely to economize when reliability matters and credits are abundant.

For the first test, a `tmux` session on the remote machine survives SSH disconnection. [O8] For unattended runs, prefer a fixed-code runner under **Supervisor** inside the Pod, or systemd on an appropriate VM. Use restart-on-unexpected-failure, a clean success exit, and bounded application-level retry/circuit-breaker rules. Supervisor process restarts do not repair a terminated cloud machine; restored infrastructure must restart the same run from durable state. [O9]

Do not require a laptop-hosted proxy, credential tunnel, UI, VPN route, or local file mount for runtime dependencies. Human-facing SSH tunnels may close without stopping workers. Confirm credentials can remain valid/refresh remotely. Disable unintended idle shutdown and ensure credits cover storage as well as compute.

Runtime sequence: load an approved immutable run manifest; claim pending jobs; send tool-free annotation requests; validate outputs; commit chunks and their hashes to restricted storage; update the ledger; publish counts-only progress. Resume only incomplete logical jobs. Store provider batch IDs immediately and reconcile them before resubmission. Ambiguous failures may still lead to duplicate external processing/billing; report them.

A single coordinator may use SQLite with one writer and a consistent backup on its actual local persistent disk. PostgreSQL is appropriate for concurrent claims; back it up transaction-consistently, not by syncing a live database directory. S3 is for artifacts/backups, not live SQL files or a shared appendable Parquet file.

No unattended agent should rewrite prompts, alter policies, inspect confirmation, switch providers, expand sample sizes, or publish results. It executes frozen code/configuration and stops on defined exceptions. State-changing deployment actions require user authorization.

## 6. Completion, alerts, and failure tests

Monitor job counts, model/provider, schema-failure rate, rate limits, input/output tokens, spend, disk space, last successful checkpoint, and heartbeat. No transcript excerpts or credentials in progress logs, Slack/email, or exceptions. Underlying raw API errors may contain inputs; sanitize before ordinary logging and keep necessary forensic payloads restricted. Implemented: the ledger stores only a hash of a failure message; the raw provider text is written to `<run_dir>/forensic/<job>.<type>.<hash12>.txt` on the Pod (and synced to S3 with the run directory), never to stdout or the ledger. Refusals record only the provider's category string.

Use finite per-run caps on requests/retries/tokens and unexpected-output circuit breakers even with abundant credits. These protect against bugs, not impose a new scientific scarcity constraint. AWS budget alerts are not immediate spending caps. [O10]

Acceptance tests before a full unattended run:
- Disconnect SSH and close the laptop; completion continues remotely.
- Kill a worker; restart resumes without duplicated committed outputs.
- Simulate API timeouts, 429s, refusals, malformed outputs, expired credentials, and failed uploads; preserve distinct outcomes.
- Restore a job ledger and completed shards on a fresh worker and verify checksums and counts.
- Deny development workers confirmation access, and demonstrate an unapproved provider is blocked.
- Verify code/container builds/CI contain only code and synthetic fixtures; check raw-text logging and accidental data mounts.
- Do not terminate compute until final artifacts/ledger are validated and copied to canonical storage. A failed upload must prevent a clean-completion/automatic-termination decision.
