"""Selected-layer trace and post-scheduler first-step gate; no precision changes."""
import functools
import importlib.abc
import importlib.machinery
import json
import os
import sys
import time
from pathlib import Path

import torch
import prob_direct_output as direct

RUN = Path(os.environ['H3_RUN_DIR'])
PHASE = os.environ['H3_PHASE']
TARGET = 'vllm_omni.diffusion.models.minimax_h3.pipeline_minimax_h3'


def write(name, value):
    path = RUN / name
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, indent=2) + '\n')
    temporary.replace(path)


def patch(module):
    from prob_t2va_idle_cpu import patch as patch_idle
    from prob_stage_release import patch as patch_release
    patch_idle(module)
    patch_release(module)
    cls = module.MiniMaxH3Pipeline
    original_init = cls.__init__

    @functools.wraps(original_init)
    def initialize(pipeline, *args, **kwargs):
        original_init(pipeline, *args, **kwargs)
        model = pipeline.transformer
        for index, block in enumerate(model.blocks):
            original_forward = block.forward

            def make_forward(original, number):
                calls = 0

                @functools.wraps(original)
                def forward(*args, **kwargs):
                    nonlocal calls
                    calls += 1
                    token = direct.DIT_CONTEXT.set({'block': number, 'step_1based': calls})
                    try:
                        if PHASE == 'trace' and number == 1 and calls == 1 and torch.npu.current_device() == 0:
                            import torch_npu
                            torch.npu.synchronize()
                            write('trace/selection.json', {'rank': 0, 'block_0based': number,
                                'layer_1based': number + 1, 'step_1based': calls, 'started': time.time()})
                            with torch_npu.profiler.profile(
                                activities=[torch_npu.profiler.ProfilerActivity.CPU,
                                            torch_npu.profiler.ProfilerActivity.NPU],
                                record_shapes=True, profile_memory=True,
                                on_trace_ready=torch_npu.profiler.tensorboard_trace_handler(str(RUN / 'trace')),
                                experimental_config=torch_npu.profiler._ExperimentalConfig(
                                    profiler_level=torch_npu.profiler.ProfilerLevel.Level1,
                                    aic_metrics=torch_npu.profiler.AiCMetrics.AiCoreNone)):
                                with torch.profiler.record_function('h3_step1_layer2_blocks1_direct_store'):
                                    result = original(*args, **kwargs)
                                    torch.npu.synchronize()
                            write('trace/completed.json', {'rank': 0, 'block_0based': number,
                                'step_1based': calls, 'finished': time.time()})
                            return result
                        return original(*args, **kwargs)
                    finally:
                        direct.DIT_CONTEXT.reset(token)
                return forward
            block.forward = make_forward(original_forward, index)

    cls.__init__ = initialize
    original_loop = module.minimax_h3_denoise_loop

    @functools.wraps(original_loop)
    def denoise_loop(*args, **kwargs):
        # Exact 768P TP8 shape, compiled/registered before the timed loop.
        direct.prepare(7, 37760, 128)
        callback = kwargs.get('on_step')
        started = time.perf_counter()

        def on_step(step, video, audio):
            torch.npu.synchronize()
            if callback is not None:
                callback(step, video, audio)
            rank = torch.npu.current_device()
            write(f'steps/rank-{rank}-step-{step + 1}.json', {
                'rank': rank, 'step_1based': step + 1, 'finished_at': time.time(),
                'elapsed_denoise_s': time.perf_counter() - started,
                'allocated_bytes': torch.npu.memory_allocated(),
                'reserved_bytes': torch.npu.memory_reserved(),
                'peak_allocated_bytes': torch.npu.max_memory_allocated()})
            if PHASE == 'trace' and step == 0:
                write(f'first-step-complete/rank-{rank}.json', {'rank': rank, 'time': time.time(),
                    'scheduler_update_complete': True})
                # Intentionally gate every worker after the scheduler update;
                # supervisor terminates the service before step 2 or VAE.
                while True:
                    time.sleep(0.1)
        kwargs['on_step'] = on_step
        return original_loop(*args, **kwargs)
    module.minimax_h3_denoise_loop = denoise_loop


class Loader(importlib.abc.Loader):
    def __init__(self, original):
        self.original = original
    def create_module(self, spec):
        return self.original.create_module(spec)
    def exec_module(self, module):
        self.original.exec_module(module)
        patch(module)


class Finder(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        if fullname != TARGET:
            return None
        spec = importlib.machinery.PathFinder.find_spec(fullname, path)
        if spec and spec.loader:
            spec.loader = Loader(spec.loader)
        return spec


def install():
    sys.meta_path.insert(0, Finder())
