#!/usr/bin/env bash
# Usage: phase.sh <hf-model> <revision> <max-model-len> <backend> [extra vllm args...]
# Serves one model with vLLM, waits for readiness, runs one backend of the smoke manifest, stops vLLM.
set -u
source /workspace/wildchat.env
MODEL=$1; REV=$2; MAXLEN=$3; BACKEND=$4; shift 4
# Manifest from $WC_RUN_MANIFEST (default: the smoke-v1 manifest); logs are named by run id.
M=${WC_RUN_MANIFEST:-$WC_DATA_ROOT/runs/smoke-v1.manifest.yaml}
RUN_ID=$(grep -E '^run_id:' "$M" | awk '{print $2}')
L=$WC_DATA_ROOT/runs/$RUN_ID-$BACKEND.log
VL=/workspace/vllm-$BACKEND.log
tmux kill-session -t vllm 2>/dev/null; sleep 3
tmux new -d -s vllm "source /workspace/wildchat.env; /workspace/vllm-venv/bin/vllm serve $MODEL --revision $REV --served-model-name $MODEL --port 8000 --max-model-len $MAXLEN --gpu-memory-utilization 0.90 --disable-log-requests $* 2>&1 | tee $VL"
S=$(date +%s)
until curl -sf http://127.0.0.1:8000/v1/models >/dev/null 2>&1; do
  sleep 10
  tmux has-session -t vllm 2>/dev/null || { echo "[$BACKEND] vLLM died during startup; see $VL"; exit 2; }
  [ $(( $(date +%s) - S )) -gt 900 ] && { echo "[$BACKEND] vLLM startup timeout"; exit 3; }
done
echo "[$BACKEND] vLLM ready in $(( $(date +%s) - S ))s"
cd /workspace/code/wildchat-labeling
S=$(date +%s)
uv run wildchat-labeling run --run-manifest $M --backend $BACKEND > $L 2>&1
echo "[$BACKEND] run exit=$? in $(( $(date +%s) - S ))s"
grep "^\[FAIL\]" $L
sed -n "/^{/,/^}/p" $L
tmux kill-session -t vllm 2>/dev/null
