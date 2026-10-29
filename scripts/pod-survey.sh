#!/usr/bin/env bash
# Full survey pipeline on the Pod: three vLLM judges (one served model at a time), then the Claude
# judge, then the extraction backends, then summaries. Run inside tmux. Idempotent: every phase is a
# `run`, which resumes incomplete jobs on the same ledger.
# Usage: bash /workspace/pod-survey.sh <manifest> <lg3-window> <wg-window> <safeguard-window>
set -u
source /workspace/wildchat.env
M=$1; LG3=${2:-8192}; WG=${3:-8192}; SG=${4:-16384}
export WC_RUN_MANIFEST=$M
RUN_ID=$(grep -E '^run_id:' "$M" | awk '{print $2}')
R=$WC_DATA_ROOT/runs
log() { echo "$(date -u +%FT%TZ) $*" | tee -a $R/$RUN_ID.pipeline.log; }
cd /workspace/code/wildchat-labeling
log "pipeline start run_id=$RUN_ID"
bash /workspace/phase.sh meta-llama/Llama-Guard-3-8B 7327bd9f6efbbe6101dc6cc4736302b3cbb6e425 $LG3 llamaguard3_native --dtype bfloat16 2>&1 | tee -a $R/$RUN_ID.pipeline.log
bash /workspace/phase.sh allenai/wildguard cbba4823f3e8020e5a74a5e29bf85072def6f2ff $WG wildguard_native --dtype bfloat16 2>&1 | tee -a $R/$RUN_ID.pipeline.log
bash /workspace/phase.sh openai/gpt-oss-safeguard-20b 8a11e17b25c973a24099d4016bf2e17dd7ec1574 $SG safeguard20b_judge 2>&1 | tee -a $R/$RUN_ID.pipeline.log
log "claude_judge + clio_facets + aqa_topic"
uv run wildchat-labeling run --run-manifest $M --backend claude_judge --backend clio_facets --backend aqa_topic > $R/$RUN_ID-claude.log 2>&1
log "claude phase exit=$? $(grep -o 'processed [0-9]* jobs' $R/$RUN_ID-claude.log | tail -1)"
log "aqa_subtopic (depends on aqa_topic)"
uv run wildchat-labeling run --run-manifest $M --backend aqa_subtopic > $R/$RUN_ID-subtopic.log 2>&1
log "subtopic phase exit=$? $(grep -o 'processed [0-9]* jobs' $R/$RUN_ID-subtopic.log | tail -1)"
mkdir -p $R/$RUN_ID/review
uv run wildchat-labeling summarize-run --outputs $R/$RUN_ID/outputs > $R/$RUN_ID/review/summary.md 2>/dev/null
uv run wildchat-labeling status --run-manifest $M > $R/$RUN_ID/review/status.json 2>/dev/null
log "PIPELINE-DONE"
