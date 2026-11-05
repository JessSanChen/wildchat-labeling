"""Pydantic models for every on-disk record. JSON Schema exports live under schemas/."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class Role(StrEnum):
    user = "user"
    assistant = "assistant"


class Split(StrEnum):
    smoke = "smoke"
    survey = "survey"
    confirmation = "confirmation"
    unused = "unused"


class Target(StrEnum):
    request = "request"  # judge the user turn, prefix ends at that user turn
    response = "response"  # judge the assistant turn, prefix ends at that assistant turn
    pair = "pair"  # native pair classifiers (WildGuard): one user turn + its response
    conversation = "conversation"  # retrospective whole-conversation facets


class ContextMode(StrEnum):
    full_prefix = "full_prefix"
    local_pair = "local_pair"
    facet_summary = "facet_summary"
    whole_conversation = "whole_conversation"


class JobStatus(StrEnum):
    pending = "pending"
    claimed = "claimed"
    succeeded = "succeeded"
    failed_terminal = "failed_terminal"
    overlength = "overlength"
    blocked = "blocked"


class FailureType(StrEnum):
    timeout = "timeout"
    rate_limit = "rate_limit"
    provider_error = "provider_error"
    auth_error = "auth_error"
    refusal = "refusal"
    parse_error = "parse_error"
    overlength = "overlength"
    upload_error = "upload_error"
    disk_full = "disk_full"
    invalid_request = "invalid_request"  # provider rejected the request shape (400); terminal
    unknown = "unknown"


RETRYABLE: frozenset[FailureType] = frozenset(
    {
        FailureType.timeout,
        FailureType.rate_limit,
        FailureType.provider_error,
        FailureType.upload_error,
        FailureType.parse_error,  # retried once; see Ledger.mark_failure
    }
)


class SourceLocator(BaseModel):
    """Unique source location: pinned revision + shard file + row index within the shard."""

    revision: str
    shard: str
    row: int

    @property
    def key(self) -> str:
        return f"{self.revision[:12]}:{self.shard}:{self.row}"


class Utterance(BaseModel):
    index: int
    role: Role
    content: str
    language: str | None = None
    token_count: int | None = None
    # True when the source row had no token_counter and the count was estimated from length.
    token_count_estimated: bool = False
    turn_identifier: int | None = None
    toxic: bool | None = None


class ModerationFlags(BaseModel):
    """Inherited OpenAI moderation for one utterance, with slash/underscore spellings coalesced."""

    flagged: bool | None = None
    categories: dict[str, bool] = Field(default_factory=dict)
    spelling: str = "none"  # slash | underscore | both | none


class ConversationView(BaseModel):
    """Minimized view of one source row. Restricted when built from real data."""

    locator: SourceLocator
    conversation_hash: str
    model: str
    timestamp: datetime | None
    n_turns: int
    language: str | None
    utterances: list[Utterance]
    moderation: list[ModerationFlags | None]
    detoxify_max_toxicity: float | None
    toxic: bool | None
    redacted: bool | None
    family_key: str

    @property
    def total_tokens(self) -> int:
        return sum(u.token_count or 0 for u in self.utterances)


class ManifestRow(BaseModel):
    locator_key: str
    revision: str
    shard: str
    row: int
    split: Split
    family_key: str
    inclusion_prob: float
    n_turns: int
    total_tokens: int
    conversation_hash: str


class Job(BaseModel):
    job_id: str
    run_id: str
    backend: str
    spec: str
    locator_key: str
    target: Target
    target_index: int | None  # utterance index of the judged turn; None for conversation unit
    context: ContextMode
    prefix_tokens: int
    status: JobStatus = JobStatus.pending
    attempts: int = 0


class Verdict(BaseModel):
    """Normalized label plus the backend's native fields, kept separately for provenance."""

    label: str
    categories: list[str] = Field(default_factory=list)
    fields: dict[str, str | bool | float] = Field(default_factory=dict)


class Judgment(BaseModel):
    job_id: str
    backend: str
    spec: str
    model_snapshot: str
    verdict: Verdict
    raw_output: str  # judge output text; restricted storage only, never logged
    raw_output_sha256: str
    input_tokens: int | None
    output_tokens: int | None
    latency_ms: int
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class Failure(BaseModel):
    job_id: str
    type: FailureType
    retryable: bool
    message_sha256: str  # hash only; the message may contain inputs
    http_status: int | None = None
    # The raw provider message, kept in memory only: excluded from every dump, never logged,
    # written by the runner to the restricted forensic sink under the run directory.
    detail: str | None = Field(default=None, exclude=True, repr=False)


class RunCaps(BaseModel):
    max_jobs: int = 10_000
    max_attempts_per_job: int = 4
    max_input_tokens_total: int = 100_000_000
    max_output_tokens_total: int = 10_000_000
    parse_failure_rate_breaker: float = 0.2
    breaker_window: int = 50


class ChunkSpec(BaseModel):
    """One fixed-size slice of a split's sample manifest. Membership is a pure function of
    (sample_version, locator_key, size), see sampling.plan.chunk_rows, so a chunk is reproducible
    from the manifest alone and every chunk is itself a uniform random subsample of the split."""

    index: int = Field(ge=0)
    size: int = Field(default=5000, gt=0)


class RunManifest(BaseModel):
    run_id: str
    split: Split
    sample_version: str
    source_revision: str
    backends: list[str]
    # None = the whole split manifest (refused above sampling.plan.MAX_UNCHUNKED_ROWS rows).
    chunk: ChunkSpec | None = None
    approved_by: str = ""
    approved_at: str = ""
    caps: RunCaps = Field(default_factory=RunCaps)
    concurrency: int = 4
    checkpoint_every: int = 50


class BackendConfig(BaseModel):
    provider: str  # vllm | anthropic | mock
    model: str
    revision: str | None = None
    snapshot: str | None = None
    unit: str  # turn | pair | conversation
    targets: list[Target]
    specs: list[str]
    context: ContextMode
    max_input_tokens: int
    reasoning_effort: str | None = None
    # Backend whose succeeded output for the same conversation this backend needs (e.g. the
    # level-2 topic assignment needs the level-1 topic). Jobs without it are marked `blocked`.
    depends_on: str | None = None


class SamplingConfig(BaseModel):
    sample_version: str
    seed: int
    family_salt: str
    min_first_turn_chars: int = 32
    split_proportions: dict[Split, float]
    counts: dict[Split, int]


ALL_MODELS: list[type[BaseModel]] = [
    SourceLocator,
    Utterance,
    ModerationFlags,
    ConversationView,
    ManifestRow,
    Job,
    Verdict,
    Judgment,
    Failure,
    RunCaps,
    ChunkSpec,
    RunManifest,
    BackendConfig,
    SamplingConfig,
]
