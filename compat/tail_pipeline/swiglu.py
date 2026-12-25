"""Length-independent BF16 SwiGLU for checked H3 FC1 outputs."""
import ctypes
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys

import torch
from runtime_cast import runtime
from . import build_swiglu
from .compiler import environment


def supported(x):
    return (x.ndim == 2 and x.dtype == torch.bfloat16 and x.shape[1] % 512 == 0
            and 512 <= x.shape[1] <= 4096 and x.numel() >= 16384 and runtime.supported(x))


class SwiGLU(runtime.Kernel):
    def __init__(self, width):
        self.closed = True
        self.width = width
        self.device = torch.npu.current_device()
        runtime.extension()
        directory = Path(os.environ.get('H3_PROB_TAIL_PIPELINE_CACHE',
                                         runtime.ROOT / 'runtime/tail-pipeline')) / 'swiglu'
        directory.mkdir(exist_ok=True, parents=True)
        name = build_swiglu.name(width, 'stable')
        path = directory / 'kernel_meta' / (name + '.json')
        with (directory / (name + '.lock')).open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not (path.is_file() and path.with_suffix('.o').is_file()):
                with (directory / (name + '.log')).open('w') as log:
                    subprocess.run([sys.executable, build_swiglu.__file__, str(width), 'stable'],
                                   cwd=directory, env=environment(), stdout=log,
                                   stderr=subprocess.STDOUT, check=True, timeout=240)
        if json.loads(path.read_text())['blockDim'] != 32:
            raise ValueError('Expected a 32-core SwiGLU kernel')
        self._register(path)

    def __call__(self, x):
        if self.closed or not supported(x) or self.device != x.device.index or x.shape[1] != 2 * self.width:
            raise ValueError('Invalid packed SwiGLU input')
        y = torch.empty((x.shape[0], self.width), device=x.device, dtype=x.dtype)
        if not runtime.supported(y):
            raise ValueError('Invalid SwiGLU output storage')
        # The counted launcher passes two addresses and an int64 count. Each output
        # consumes two BF16 words. This 32-bit view preserves all bits and strides.
        runtime.extension().enqueue(x.view(torch.float32), y, ctypes.cast(self.stub, ctypes.c_void_p).value,
                                    256, y.numel())
        return y
