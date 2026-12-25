"""Explicit opt-in tail scheduling with metadata fallback and request cleanup."""
import ast
from collections import Counter
import functools
import importlib.abc
import inspect
import json
import math
import os
from pathlib import Path
import sys
import textwrap

import torch
import torch.distributed as dist
from tail_pipeline import CHUNK_ROWS


MODEL = 'vllm_omni.diffusion.models.minimax_h3.minimax_h3_transformer'
LOOP = 'vllm_omni.diffusion.models.minimax_h3.denoise_loop'
_ENGINES = {}
_COUNTS = Counter()
_REQUEST = 0
LAST_REPORT = None


def full_enabled():
    return os.environ.get('H3_PROB_V08') == '1'


def enabled():
    value = os.environ.get('H3_PROB_TAIL_PIPELINE', '0')
    if value not in ('0', '1'):
        raise ValueError('H3_PROB_TAIL_PIPELINE must be 0 or 1')
    if full_enabled() and value == '1':
        raise ValueError('Full transport and chunked pipeline cannot be combined')
    return full_enabled() or value == '1'


def prerequisites():
    import prob_linear
    from prob_layout_io import enabled as setting
    return (prob_linear._CHUNK_ROWS == 512 and prob_linear._REUSE_FP32_INPUT
            and prob_linear._MLP_UP_ENABLED and prob_linear._MLP_DOWN_ENABLED
            and prob_linear._ATTN_OUT_ENABLED and prob_linear._MLP_UP_CHECK
            and prob_linear._MLP_DOWN_CHECK and prob_linear._ATTN_OUT_CHECK
            and all(setting(name) for name in ('LINEAR_EPILOGUE', 'MLP_LAYOUT_CORE', 'LINEAR_INPUT_CORE'))
            and not any(getattr(prob_linear, name, None) for name in (
                '_MLP_UP_DIAGNOSTICS', '_MLP_DOWN_DIAGNOSTICS', '_ATTN_OUT_DIAGNOSTICS',
                '_MLP_UP_REFERENCE', '_MLP_DOWN_REFERENCE', '_ATTN_OUT_REFERENCE')))


def supported(data, conditions, eps):
    import torch_npu
    from runtime_cast.build import MAX_ELEMENTS

    source = data['residual']
    if (source.device.type != 'npu' or source.dtype != torch.bfloat16 or source.ndim != 2
            or source.shape[0] <= (0 if full_enabled() else CHUNK_ROWS) or source.shape[0] % 8 or source.shape[1] <= 0
            or source.shape[1] % 256 or torch.is_grad_enabled()
            or torch.npu.current_device() != source.device.index or torch.npu.get_soc_version() != 103
            or not math.isfinite(eps) or eps <= 0 or len(conditions) != 6):
        return False
    tensors = list(data.values()) + list(conditions)
    if any(not isinstance(value, torch.Tensor) or value.device != source.device
           or value.layout != torch.strided or value.is_conj() or value.is_neg()
           or value.data_ptr() % 32 or value.numel() <= 0 or value.numel() > MAX_ELEMENTS
           or torch_npu.get_npu_format(value) not in (0, 2) for value in tensors):
        return False
    if source.requires_grad or data['attention_input'].requires_grad or any(value.requires_grad for value in conditions):
        return False
    if any(value.dtype != torch.bfloat16 for name, value in data.items() if name != 'indices'):
        return False
    if any(not value.is_contiguous() for value in data.values()):
        return False
    rows, width = source.shape
    attention = data['attention_input']
    attention_weight, up, down = (data[name] for name in ('attention_weight', 'fc1_weight', 'fc2_weight'))
    if (attention.ndim != 2 or attention.shape[0] != rows or attention_weight.ndim != 2
            or up.ndim != 2 or down.ndim != 2
            or attention_weight.shape != (width, attention.shape[1])
            or up.shape[1] != width or up.shape[0] != 2 * down.shape[1] or down.shape[0] != width
            or up.shape[0] % 256 or down.shape[1] % 256 or attention.shape[1] % 16
            or rows * up.shape[0] > MAX_ELEMENTS
            or data['norm2_weight'].shape != (width,)
            or data['indices'].dtype != torch.int64 or data['indices'].shape != (rows,)):
        return False
    first = conditions[0]
    return (first.ndim == 2 and first.shape[0] > 0
            and all(value.dtype == torch.bfloat16 and value.shape == first.shape
                    and value.shape[1] == width and value.stride() == first.stride()
                    and value.stride(1) == 1 and value.stride(0) >= width
                    and value.stride(0) % 16 == 0 for value in conditions))


def close_engines():
    for engine in _ENGINES.values():
        engine.close()
    _ENGINES.clear()


def dispatch(module, block, residual, attention, conditions, indices):
    from vllm.distributed import get_tp_group

    group = get_tp_group()
    data = {'residual': residual, 'attention_input': attention,
            'attention_weight': block.attn.out_proj.weight, 'fc1_weight': block.mlp.fc1.weight,
            'fc2_weight': block.mlp.fc2.weight, 'norm2_weight': block.norm2.weight, 'indices': indices}
    local = supported(data, conditions, block.norm2.variance_epsilon)
    vote = torch.tensor(int(local), dtype=torch.int32, device='cpu')
    dist.all_reduce(vote, op=dist.ReduceOp.MIN, group=group.cpu_group)
    if not bool(vote.item()):
        _COUNTS['metadata_fallback'] += 1
        projected, _ = block.attn.out_proj(attention)
        updated, hidden = module.indexed_gate_rms_norm_scale_shift(residual, conditions[2], projected,
            block.norm2.weight, conditions[3], conditions[4], indices, block.norm2.variance_epsilon)
        return module.indexed_gate(updated, conditions[5], block.mlp(hidden), indices)
    if full_enabled():
        from tail_pipeline.full import FullTail
        key = (os.getpid(), residual.device.index, id(group.device_group))
        if key not in _ENGINES:
            _ENGINES[key] = FullTail(group.device_group, _COUNTS)
        prefix = block.attn._prefix.rsplit('.attn', 1)[0]
        result = _ENGINES[key].execute(data, conditions, block.norm2.variance_epsilon, prefix)
        _COUNTS['full_calls'] += 1
        return result
    from tail_pipeline.engine import Engine

    key = (os.getpid(), residual.device.index)
    if key not in _ENGINES:
        _ENGINES[key] = Engine(group.device_group)
    result = _ENGINES[key].execute(data, conditions, block.norm2.variance_epsilon)
    _COUNTS['pipeline_calls'] += 1
    _COUNTS['rows_' + str(residual.shape[0])] += 1
    return result


def transform(function, attention=False):
    tree = ast.parse(textwrap.dedent(inspect.getsource(function)))
    tree.body[0].decorator_list = []
    statements = tree.body[0].body
    if attention:
        positions = [position for position, node in enumerate(statements)
                     if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)
                     and ast.unparse(node.value.func) == 'self.out_proj']
        if len(positions) != 1:
            raise RuntimeError('Unsupported H3 Attention source contract')
        del statements[positions[0]]
    else:
        positions = [position for position, node in enumerate(statements)
                     if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)
                     and ast.unparse(node.value.func) == 'indexed_gate_rms_norm_scale_shift']
        calls = [node for node in statements if isinstance(node, ast.Assign)
                 and isinstance(node.value, ast.Call) and ast.unparse(node.value.func) == 'self.attn']
        if len(positions) != 1 or len(calls) != 1:
            raise RuntimeError('Unsupported H3 block source contract')
        calls[0].value.func = ast.Attribute(value=calls[0].value.func, attr='_prob_tail_preprojection', ctx=ast.Load())
        statements[positions[0]:] = ast.parse(
            'return _prob_tail_dispatch(self, residual, h, '
            '(shift_msa, scale_msa, gate_msa, shift_mlp, scale_mlp, gate_mlp), combined_indices)').body
    ast.fix_missing_locations(tree)
    namespace = dict(function.__globals__)
    namespace['_prob_tail_dispatch'] = _dispatch
    exec(compile(tree, '<prob-tail-compatible-forward>', 'exec'), namespace)
    return namespace[function.__name__]


def _dispatch(block, residual, attention, conditions, indices):
    return dispatch(sys.modules[MODEL], block, residual, attention, conditions, indices)


def patch_model(module):
    cls = module.MiniMaxH3DiTBlock
    if getattr(cls, '_prob_tail_pipeline', False):
        return
    original = cls.forward
    candidate = transform(original)
    preprojection = transform(module.MiniMaxH3Attention.forward, attention=True)
    signature = inspect.signature(original)

    @functools.wraps(original)
    def forward(block, value, *arguments, **keywords):
        from vllm.distributed import get_tp_group
        from vllm_omni.diffusion.distributed.parallel_state import (
            get_sequence_parallel_world_size, get_pipeline_parallel_world_size,
            get_classifier_free_guidance_world_size)

        bound = signature.bind(block, value, *arguments, **keywords)
        eligible = (enabled() and prerequisites() and not torch.is_grad_enabled()
                    and not torch.compiler.is_compiling() and value.device.type == 'npu'
                    and type(block) is cls and type(block.attn) is module.MiniMaxH3Attention
                    and value.ndim == 2 and value.shape[0] > (0 if full_enabled() else CHUNK_ROWS)
                    and bound.arguments.get('num_requests', 1) == 1 and block.attn.vdn is None
                    and get_tp_group().world_size == 8 and get_sequence_parallel_world_size() == 1
                    and get_pipeline_parallel_world_size() == 1 and get_classifier_free_guidance_world_size() == 1
                    and all(layer.bias is None and type(layer.quant_method).__name__ == 'UnquantizedLinearMethod'
                            for layer in (block.attn.out_proj, block.mlp.fc1, block.mlp.fc2)))
        if not eligible:
            reason = 'single_chunk_fallback' if not full_enabled() and value.ndim == 2 and value.shape[0] <= CHUNK_ROWS else 'execution_fallback'
            _COUNTS[reason] += 1
            return original(block, value, *arguments, **keywords)
        return candidate(block, value, *arguments, **keywords)

    module.MiniMaxH3Attention._prob_tail_preprojection = preprojection
    cls.forward = forward
    cls._prob_tail_pipeline = True


def patch_loop(module):
    original = module.minimax_h3_denoise_loop
    if getattr(original, '_prob_tail_pipeline', False):
        return

    @functools.wraps(original)
    def loop(*arguments, **keywords):
        global _REQUEST, LAST_REPORT
        _REQUEST += 1
        _COUNTS.clear()
        complete = False
        try:
            result = original(*arguments, **keywords)
            complete = True
            return result
        finally:
            close_engines()
            LAST_REPORT = {'request': _REQUEST, 'complete': complete, 'counts': dict(_COUNTS),
                           'engines_released': not _ENGINES, 'chunk_rows': None if full_enabled() else CHUNK_ROWS,
                           'deterministic': torch.are_deterministic_algorithms_enabled()}
            directory = os.environ.get('H3_PROB_TAIL_PIPELINE_AUDIT_DIR')
            if directory:
                path = Path(directory)
                path.mkdir(parents=True, exist_ok=True)
                rank = dist.get_rank() if dist.is_initialized() else 0
                (path / ('request-' + str(_REQUEST) + '-rank-' + str(rank) + '.json')).write_text(
                    json.dumps(LAST_REPORT, indent=2) + '\n')

    loop._prob_tail_pipeline = True
    module.minimax_h3_denoise_loop = loop
    for loaded in list(sys.modules.values()):
        if loaded is not None and getattr(loaded, '__name__', '').startswith('vllm_omni.'):
            if getattr(loaded, 'minimax_h3_denoise_loop', None) is original:
                loaded.minimax_h3_denoise_loop = loop


class Loader(importlib.abc.Loader):
    def __init__(self, original, patch):
        self.original, self.patch = original, patch

    def create_module(self, spec):
        return self.original.create_module(spec)

    def exec_module(self, module):
        self.original.exec_module(module)
        self.patch(module)


class Finder(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        patch = {MODEL: patch_model, LOOP: patch_loop}.get(fullname)
        if patch is None:
            return None
        for finder in sys.meta_path[sys.meta_path.index(self) + 1:]:
            method = getattr(finder, 'find_spec', None)
            spec = method(fullname, path, target) if method is not None else None
            if spec is not None:
                if spec.loader is not None:
                    spec.loader = Loader(spec.loader, patch)
                return spec
        return None


def install():
    if not enabled():
        return
    for name, patch in ((MODEL, patch_model), (LOOP, patch_loop)):
        if name in sys.modules:
            patch(sys.modules[name])
    if not any(isinstance(finder, Finder) for finder in sys.meta_path):
        sys.meta_path.insert(0, Finder())
