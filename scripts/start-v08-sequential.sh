#!/usr/bin/env bash
# v0.8 candidate. The legacy launcher retains its own defaults.
set -eo pipefail
here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
export H3_PROB_V08="${H3_PROB_V08:-1}"
export H3_PROB_LINEAR_EPILOGUE="${H3_PROB_LINEAR_EPILOGUE:-1}"
export H3_PROB_DETERMINISTIC="${H3_PROB_DETERMINISTIC:-0}"
export H3_PROB_LONG_ATTENTION="${H3_PROB_LONG_ATTENTION:-0}"
export H3_PROB_TAIL_PIPELINE="${H3_PROB_TAIL_PIPELINE:-0}"
export H3_PROB_TRANSPORT="${H3_PROB_TRANSPORT:-1}"
export H3_PROB_VECTOR_GATE="${H3_PROB_VECTOR_GATE:-1}"
export H3_PROB_SWIGLU="${H3_PROB_SWIGLU:-1}"
export H3_PROB_TAIL_PREPARE_ROWS="${H3_PROB_TAIL_PREPARE_ROWS:-8192}"
for name in H3_PROB_V08 H3_PROB_LINEAR_EPILOGUE H3_PROB_DETERMINISTIC H3_PROB_LONG_ATTENTION \
  H3_PROB_TAIL_PIPELINE H3_PROB_TRANSPORT H3_PROB_VECTOR_GATE H3_PROB_SWIGLU; do
  case "${!name}" in 0|1) ;; *) echo "$name must be 0 or 1" >&2; exit 2 ;; esac
done
case "$H3_PROB_TAIL_PREPARE_ROWS" in
  2048|8192) ;; *) echo 'H3_PROB_TAIL_PREPARE_ROWS must be 2048 or 8192' >&2; exit 2 ;;
esac
if [[ $H3_PROB_V08 == 0 ]]; then
  export H3_PROB_TRANSPORT=0 H3_PROB_VECTOR_GATE=0 H3_PROB_SWIGLU=0 H3_PROB_TAIL_PREPARE_ROWS=2048
fi
if [[ $H3_PROB_V08 == 1 && $H3_PROB_TAIL_PIPELINE == 1 ]]; then
  echo 'Disable H3_PROB_V08 before enabling the legacy chunked pipeline' >&2
  exit 2
fi
if [[ $H3_PROB_V08 == 1 ]]; then
  export H3_PROB_TAIL_PIPELINE_AUDIT_DIR="${H3_RUN_DIR:?Set H3_RUN_DIR}/tail-full"
fi
exec bash "$here/start-v08-runtime.sh" "$@"
