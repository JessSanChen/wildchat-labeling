#!/usr/bin/env bash
# Runs a range of chunks of a chunked Message Batches run in waves of parallel scripts/pod-chunk.sh
# processes. Run inside tmux. Idempotent: chunks that are already collected resubmit nothing.
#
# Usage: bash scripts/pod-waves.sh <template-manifest.yaml> <backend> <first-chunk> <last-chunk> [wave-size]
#
# After every wave: one cumulative summary over all collected chunks (counts only, copied to S3), then
# two brakes, because the batch path has no parse-failure breaker of its own. The run stops when
#   - a chunk script exited non-zero (preflight, submit or collect failed), or
#   - a chunk of the wave has fewer than MIN_OK succeeded jobs per 5,000 (default 4900, i.e. 98 %).
# Stopped or finished, nothing is left in flight: every chunk of the last wave was waited for.
set -u
source /workspace/wildchat.env
TEMPLATE=$1; BACKEND=$2; FIRST=$3; LAST=$4; WAVE=${5:-10}
R=$WC_DATA_ROOT/runs
cd /workspace/code/wildchat-labeling
BASE=$(grep -E '^run_id:' "$TEMPLATE" | awk '{print $2}')
SM=$WC_DATA_ROOT/manifests/$(grep -E '^sample_version:' "$TEMPLATE" | awk '{print $2}')/$(grep -E '^split:' "$TEMPLATE" | awk '{print $2}').parquet
CON=$R/$BASE.console; mkdir -p "$CON"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$R/$BASE.waves.log"; }

log "waves start base=$BASE chunks $FIRST-$LAST wave=$WAVE head=$(git rev-parse --short HEAD)"
for ((S = FIRST; S <= LAST; S += WAVE)); do
  E=$((S + WAVE - 1)); [ "$E" -gt "$LAST" ] && E=$LAST
  PIDS=(); FAIL=0
  for ((I = S; I <= E; I++)); do
    SKIP_CUMULATIVE=1 bash scripts/pod-chunk.sh "$TEMPLATE" "$I" "$BACKEND" > "$CON/chunk-$(printf %04d "$I").log" 2>&1 &
    PIDS+=($!)
    sleep 10  # stagger the submissions
  done
  for P in "${PIDS[@]}"; do wait "$P" || FAIL=1; done
  ARGS=()
  for d in "$R/$BASE"-c[0-9][0-9][0-9][0-9]/outputs; do ARGS+=(--outputs "$d"); done
  if uv run wildchat-labeling summarize-run "${ARGS[@]}" --manifest "$SM" > "$R/$BASE.cumulative-summary.md.tmp"; then
    mv "$R/$BASE.cumulative-summary.md.tmp" "$R/$BASE.cumulative-summary.md"
    [ -n "${WC_S3_BUCKET:-}" ] && aws s3 cp "$R/$BASE.cumulative-summary.md" "s3://$WC_S3_BUCKET/${WC_S3_PREFIX:-wildchat}/runs/" --only-show-errors
  else
    log "cumulative summary failed after wave $S-$E"
  fi
  CHECK=$(uv run python - "$R" "$BASE" "$S" "$E" "${MIN_OK:-4900}" <<'PY'
import json
import sys
from pathlib import Path

runs, base, s, e, min_ok = Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5])
bad, ok, tok_in, tok_out = [], 0, 0, 0
for i in range(s, e + 1):
    f = runs / f"{base}-c{i:04d}" / "review" / "status.json"
    if not f.exists():
        bad.append(f"c{i:04d}:no-status")
        continue
    d = json.loads(f.read_text())
    counts = next(iter(d["counts"].values()), {})
    n, good = sum(counts.values()), counts.get("succeeded", 0)
    ok += good
    tok_in += d.get("input_tokens") or 0
    tok_out += d.get("output_tokens") or 0
    if n == 0 or good * 5000 < min_ok * n:
        bad.append(f"c{i:04d}:{good}/{n}")
print(json.dumps({"succeeded": ok, "input_tokens": tok_in, "output_tokens": tok_out, "bad": bad}))
sys.exit(1 if bad else 0)
PY
  ) || FAIL=1
  log "wave $S-$E finished: $CHECK script_failure=$FAIL"
  if [ "$FAIL" != 0 ]; then
    log "WAVES-STOPPED after wave $S-$E; see $CON and the per-chunk logs"
    exit 1
  fi
done
log "WAVES-DONE chunks $FIRST-$LAST"
