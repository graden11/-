#!/usr/bin/env bash
set -eo pipefail
PROJECT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
: "${H3_RUN_DIR:?Set H3_RUN_DIR to a new absolute output directory}"
case "$H3_RUN_DIR" in
  /*) ;;
  *) echo 'H3_RUN_DIR must be an absolute path' >&2; exit 2 ;;
esac
mkdir -p -- "$(dirname -- "$H3_RUN_DIR")"
mkdir -- "$H3_RUN_DIR"
source "$PROJECT/env.sh"
source "$PROJECT/scripts/enable-v06.sh"
export H3_PROB_T2VA_IDLE_CPU=1
# Read once by the worker adapter; no per-request policy files.
export H3_PROB_STAGE_POLICY="${H3_PROB_STAGE_POLICY:-text}"
case "$H3_PROB_STAGE_POLICY" in
  text|full) ;;
  *) echo 'H3_PROB_STAGE_POLICY must be text or full' >&2; exit 2 ;;
esac
unset H3_PROB_STAGE_POLICY_FILE H3_PROB_RESTORE_RELEASED_WEIGHTS
export H3_PROB_PRECOMPILED_NORM_DIR="$H3_RUN_DIR/text-norm"
export H3_PROB_RUNTIME_MOVEMENT_DIR="$H3_RUN_DIR/runtime-movement"
export H3_PROB_RUNTIME_CAST_DIR="$H3_RUN_DIR/runtime-cast"
export H3_PROB_RUNTIME_ROPE_DIR="$H3_RUN_DIR/runtime-rope"
export H3_PROB_COMPILER_STARTUP_DIR="$H3_RUN_DIR/compiler-helper"
export H3_PROB_ROWMAX_CACHE="${H3_PROB_V06_CACHE:-$PROJECT/runtime/query64-attention}"
export H3_PROB_CANN_CACHE_DIR="${H3_PROB_CANN_CACHE_DIR:-$PROJECT/runtime/cann-cache}"
export ASCEND_CACHE_PATH="${ASCEND_CACHE_PATH:-$PROJECT/runtime/ascend-cache}"
export ASCEND_GLOBAL_LOG_LEVEL=3
mkdir -p -- "$H3_PROB_CANN_CACHE_DIR" "$ASCEND_CACHE_PATH"
export H3_PROB_STAGE_RELEASE_DIR="$H3_RUN_DIR/stage-release"
export H3_PROB_NATIVE_DIAGNOSTICS_DIR="$H3_RUN_DIR/native-attention"
export H3_PROB_ROWMAX_EVIDENCE_DIR="$H3_RUN_DIR/attention-kernels"
for setting in H3_PROB_DENOISE_TIMING_DIR H3_PROB_ATTN_FUSION_AB_DIR H3_PROB_NATIVE_VALIDATE \
  H3_PROB_ATTN_DIAGNOSTICS_DIR H3_PROB_QKV_DIAGNOSTICS_DIR \
  H3_PROB_MLP_UP_DIAGNOSTICS_DIR H3_PROB_MLP_DOWN_DIAGNOSTICS_DIR H3_PROB_ATTN_OUT_DIAGNOSTICS_DIR \
  H3_PROB_MLP_UP_REFERENCE_DIR H3_PROB_MLP_DOWN_REFERENCE_DIR H3_PROB_ATTN_OUT_REFERENCE_DIR; do
  unset "$setting"
done
exec bash "$PROJECT/optimizations-768p/start-residency.sh" "$@"
