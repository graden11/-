#!/usr/bin/env bash
# Source after env.sh; prior version launchers remain available.
source "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/enable-v05.sh"
export H3_PROB_NATIVE_ROWMAX=query64_split
export H3_PROB_PRECOMPILED_NORM=1
export H3_PROB_PRECOMPILED_NORM_LAYOUT=1
export H3_PROB_COMPILER_MINIMAL_STARTUP=1
export H3_PROB_RUNTIME_MOVEMENT=1
export H3_PROB_RUNTIME_CAST=1
export H3_PROB_RUNTIME_ROPE=1
