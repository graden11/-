"""Isolated DiT-only direct-output integration; retain original math and checks."""
import contextvars
import hashlib
import json
import math
import os
import sys
import time
from pathlib import Path

import torch
import torch.nn.functional as F
import prob_attention as baseline

ROOT = Path(__file__).resolve().parent.parent
RUN = Path(os.environ['H3_RUN_DIR'])
sys.path.insert(0, str(ROOT / 'handoff/experiments/bf16-direct-store-20261130'))
import attention_adapter
from queued_store import extension

DIT_CONTEXT = contextvars.ContextVar('dit_direct_output', default=None)
_PREPARED = set()
_CALLS = 0
_WRITES = 0
_LOCAL_SHAPES = set()


def record(name, values):
    directory = RUN / name
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / f'rank-{torch.npu.current_device()}.jsonl').open('a') as stream:
        stream.write(json.dumps({'time': time.time(), 'pid': os.getpid(),
            'rank': torch.npu.current_device(), **values}) + '\n')


def direct_store(block, output, start):
    global _WRITES
    attention_adapter.store(block, output, start)
    _WRITES += 1


def install():
    global _CALLS
    source = Path(baseline.__file__).read_text()
    expected = 'a233782a2580925ab656f9d40162af8b93452406bcc7590ca8300a4aac1298ad'
    if hashlib.sha256(source.encode()).hexdigest() != expected:
        raise RuntimeError('Main Attention baseline differs; preserve scene before integration')
    original = baseline.scaled_dot_product_attention
    source = source.replace('    outputs = []\n', '    result = None\n')
    old = ('        outputs.append(pv.to(output_dtype) if fp16_compute else pv)\n'
           '    result = torch.cat(outputs, dim=-2)')
    new = ('        if result is None:\n'
           '            shape = list(pv.shape)\n'
           '            shape[-2] = query.shape[-2]\n'
           '            result = torch.empty(shape, dtype=output_dtype, device=pv.device)\n'
           '        _store_direct(pv, result, start)')
    if source.count(old) != 1:
        raise RuntimeError('Expected one original output-store section')
    source = source.replace(old, new)
    source = source.replace('def install():\n', 'def _unused_original_install():\n')
    namespace = {'__name__': 'prob_direct_output_candidate', '_store_direct': direct_store}
    exec(compile(source, str(ROOT / 'candidate_attention.py'), 'exec'), namespace)
    candidate = namespace['scaled_dot_product_attention']

    def attention(query, key, value, *args, **kwargs):
        global _CALLS
        context = DIT_CONTEXT.get()
        supported = (context is not None and query.device.type == 'npu'
            and torch.npu.get_soc_version() == 103 and baseline._FP16_COMPUTE
            and all(x.dtype == torch.bfloat16 for x in [query, key, value])
            and value.shape[-1] % 16 == 0)
        if not supported:
            return original(query, key, value, *args, **kwargs)
        shape = (math.prod(query.shape[:-2]), query.shape[-2], value.shape[-1])
        if shape not in _PREPARED:
            raise RuntimeError('DiT shape was not precompiled before denoising: ' + str(shape))
        before = _WRITES
        started = time.perf_counter()
        result = candidate(query, key, value, *args, **kwargs)
        _CALLS += 1
        record('direct-output', {'event': 'attention_complete', **context,
            'q_shape': list(query.shape), 'k_shape': list(key.shape), 'v_shape': list(value.shape),
            'output_shape': list(result.shape), 'output_dtype': str(result.dtype),
            'kernel_writes': _WRITES - before, 'candidate_call': _CALLS,
            'wall_s_including_original_checks': time.perf_counter() - started,
            'finite_checks': baseline._CHECK_FP16})
        return result

    F.scaled_dot_product_attention = attention
    return source


def prepare(heads, rows, width):
    key = (heads, rows, width)
    if key in _PREPARED:
        return
    started = time.perf_counter()
    extension()
    attention_adapter.prepare(*key)
    _PREPARED.add(key)
    record('direct-output', {'event': 'shape_prepared', 'shape': list(key),
                           'prepare_s': time.perf_counter() - started})
