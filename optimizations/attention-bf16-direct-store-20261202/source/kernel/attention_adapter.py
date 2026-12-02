"""Experimental output-store adapter, with original math and checks preserved."""

import math

import torch

from queued_store import QueuedStore

_KERNELS = {}


def prepare(heads, total_rows, width):
    for start in range(0, total_rows, 128):
        rows = min(128, total_rows - start)
        key = (heads, rows, total_rows, width, start)
        if key not in _KERNELS:
            _KERNELS[key] = QueuedStore(*key)


def store(block, output, start):
    if block.dtype != torch.float32 or output.dtype != torch.bfloat16:
        raise ValueError('Prototype requires FP32 PV and BF16 output')
    heads = math.prod(block.shape[:-2])
    rows, width = block.shape[-2:]
    total_rows = output.shape[-2]
    if width % 16:
        raise ValueError('Prototype requires width divisible by 16')
    key = (heads, rows, total_rows, width, start)
    if key not in _KERNELS:
        raise ValueError('Kernel shape must be prepared outside timed Attention')
    _KERNELS[key].enqueue(block.reshape(heads, rows, width),
                           output.reshape(heads, total_rows, width))


def close():
    for operator in _KERNELS.values():
        operator.close()
    _KERNELS.clear()
