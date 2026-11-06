#!/usr/bin/env bash
# One chunk of a chunked Message Batches run on the Pod: submit, wait, collect, summarize.
# Run inside tmux. Idempotent: re-running the same chunk resubmits nothing that is already
# submitted or collected (submit-batch claims only pending jobs; collect-batches skips collected
# batches).
#
# Usage: bash scripts/pod-chunk.sh <template-manifest.yaml> <chunk-index> <backend>
#
# The template is a run manifest approved by the user (non-empty approved_by) with a `chunk:` entry
# giving the chunk size and a run_id WITHOUT the chunk suffix, e.g. run_id: bioscreen-1m. This
# script writes the per-chunk manifest <runs>/<run_id>-cNNNN.manifest.yaml (run_id and chunk.index
# set, everything else copied), so every chunk is its own run with its own ledger and outputs.
#
# Artifacts per chunk (counts only, with per-family counts): <runs>/<run_id>-cNNNN/review/summary.md
# and status.json.
# Cumulative over all chunks collected so far: <runs>/<run_id>.cumulative-summary.md.
# Several chunks:  for i in 0 1 2 3; do bash scripts/pod-chunk.sh tmpl.yaml $i bio_screen_v2 || break; done
set -euo pipefail
source /workspace/wildchat.env
TEMPLATE=$1; INDEX=$2; BACKEND=$3
R=$WC_DATA_ROOT/runs
cd /workspace/code/wildchat-labeling

M=$(uv run python - "$TEMPLATE" "$INDEX" "$R" <<'PY'
import sys
from pathlib import Path

import yaml

template, index, runs = Path(sys.argv[1]), int(sys.argv[2]), Path(sys.argv[3])
body = yaml.safe_load(template.read_text())
if not isinstance(body.get("chunk"), dict) or "size" not in body["chunk"]:
    sys.exit("template needs chunk: {size: N}")
base = body["run_id"]
body["run_id"] = f"{base}-c{index:04d}"
body["chunk"] = {"index": index, "size": int(body["chunk"]["size"])}
out = runs / f"{body['run_id']}.manifest.yaml"
text = f"# Generated from {template.name} by scripts/pod-chunk.sh; do not edit.\n" + yaml.safe_dump(
    body, sort_keys=False
)
if out.exists() and out.read_text() != text:
    sys.exit(f"{out} exists and differs from the template; refusing to overwrite a run manifest")
out.write_text(text)
print(out)
PY
)
RUN_ID=$(grep -E '^run_id:' "$M" | awk '{print $2}')
BASE=${RUN_ID%-c[0-9][0-9][0-9][0-9]}
# Sample manifest of the split, for the per-family counts in the summaries.
SM=$WC_DATA_ROOT/manifests/$(grep -E '^sample_version:' "$M" | awk '{print $2}')/$(grep -E '^split:' "$M" | awk '{print $2}').parquet
L=$R/$RUN_ID.log
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$R/$BASE.chunks.log"; }

log "chunk $INDEX start run_id=$RUN_ID backend=$BACKEND"
uv run wildchat-labeling preflight --run-manifest "$M" >> "$L" 2>&1 || { log "chunk $INDEX preflight FAILED; see $L"; exit 1; }
# Retryable failures (e.g. a parse error) return their jobs to pending at collection, so submit and
# collect repeat until nothing is pending, at most MAX_ROUNDS times (default 3).
pending() {
  uv run wildchat-labeling status --run-manifest "$M" \
    | uv run python -c 'import json,sys; print(sum(v.get("pending", 0) for v in json.load(sys.stdin)["counts"].values()))'
}
for ROUND in $(seq 1 "${MAX_ROUNDS:-3}"); do
  uv run wildchat-labeling submit-batch --run-manifest "$M" --backend "$BACKEND" >> "$L" 2>&1 || { log "chunk $INDEX submit FAILED (round $ROUND); see $L"; exit 1; }
  log "chunk $INDEX round $ROUND submitted; waiting for the provider"
  uv run wildchat-labeling collect-batches --run-manifest "$M" --wait >> "$L" 2>&1 || { log "chunk $INDEX collect FAILED (round $ROUND); see $L"; exit 1; }
  LEFT=$(pending)
  [ "$LEFT" = 0 ] && break
  log "chunk $INDEX round $ROUND left $LEFT jobs pending"
done
mkdir -p "$R/$RUN_ID/review"
uv run wildchat-labeling summarize-run --outputs "$R/$RUN_ID/outputs" --manifest "$SM" > "$R/$RUN_ID/review/summary.md"
uv run wildchat-labeling status --run-manifest "$M" > "$R/$RUN_ID/review/status.json"
# The cumulative summary reads every collected chunk. scripts/pod-waves.sh runs chunks in parallel
# and sets SKIP_CUMULATIVE=1 so that it is written once per wave instead of once per chunk.
if [ -z "${SKIP_CUMULATIVE:-}" ]; then
  ARGS=()
  for d in "$R/$BASE"-c[0-9][0-9][0-9][0-9]/outputs; do ARGS+=(--outputs "$d"); done
  uv run wildchat-labeling summarize-run "${ARGS[@]}" --manifest "$SM" > "$R/$BASE.cumulative-summary.md"
fi
# The run directory is synced at every checkpoint; the files written after the last checkpoint and
# next to the run directory (summaries, manifest, logs) are copied here so S3 holds them too.
if [ -n "${WC_S3_BUCKET:-}" ]; then
  S3=s3://$WC_S3_BUCKET/${WC_S3_PREFIX:-wildchat}/runs
  aws s3 sync "$R/$RUN_ID/review" "$S3/$RUN_ID/review/" --only-show-errors || log "chunk $INDEX: S3 copy of review/ failed"
  FILES=("$M" "$L")
  [ -z "${SKIP_CUMULATIVE:-}" ] && FILES+=("$R/$BASE.cumulative-summary.md")
  for f in "${FILES[@]}"; do
    aws s3 cp "$f" "$S3/" --only-show-errors || log "chunk $INDEX: S3 copy of $(basename "$f") failed"
  done
fi
log "chunk $INDEX done: $(tr -d '\n ' < "$R/$RUN_ID/review/status.json" | cut -c1-400)"
