"""Checked row-wise tail scheduling without request-specific tensor assumptions."""
from concurrent.futures import ThreadPoolExecutor
import math
import os
from queue import Empty, Queue
import threading

import torch
import torch.distributed as dist
import torch.nn.functional as functional
from prob_checks import DeferredChecks
import prob_linear
from prob_layout_paths import contiguous
from runtime_cast import runtime as conversion
from vllm_omni.diffusion.layers import indexed_modulation as modulation

from . import epilogue
from . import CHUNK_ROWS
from .gate import Gate, extension as gate_extension


class Engine:
    def __init__(self, group, chunk_rows=CHUNK_ROWS):
        if chunk_rows <= 0 or chunk_rows % 2048:
            raise ValueError('Tail chunk rows must be a positive multiple of 2048')
        self.device = torch.npu.current_device()
        self.group, self.chunk_rows = group, chunk_rows
        self.producer, self.consumer, self.comm = (torch.npu.Stream() for _ in range(3))
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='prob-tail-consumer')
        self.cancelled = threading.Event()
        self.gates = {}
        self.closed = False
        self.calls = 0
        self.counts = {}
        self.references = []
        self.gate_flags = []
        self.weights = {}
        self.data, self.conditions = {}, ()
        conversion.prepare()
        gate_extension()
        key = (os.getpid(), self.device)
        if key not in epilogue._KERNELS:
            epilogue._KERNELS[key] = epilogue.Kernel()

    def gate(self, residual, condition, branch, indices, output):
        key = (residual.shape[0], residual.shape[1], condition.shape[0], condition.stride(0))
        flags = self.gates[key].enqueue(residual, condition, branch, indices, output)
        self.gate_flags.append(flags)
        self.references.extend((residual, condition, branch, indices, output, flags))

    def linear(self, value, weight, label, output=None, produced=None):
        checks = DeferredChecks('ProB tail ' + label)
        target = math.sqrt(8192.0 / weight.shape[1])
        key = weight.data_ptr()
        if key not in self.weights:
            self.weights[key] = prob_linear._scaled_half(weight, target, 'weight', checks=checks)
        half_weight, weight_scale, _ = self.weights[key]
        transport = output is not None
        if output is None:
            output = torch.empty((value.shape[0], weight.shape[0]), device=value.device, dtype=torch.bfloat16)
        from linear_epilogue import runtime as normal_epilogue
        implementation = epilogue if transport else normal_epilogue
        count = (value.shape[0] + 511) // 512
        flags = torch.empty((count, 32, 3, 16), dtype=torch.int16, device=value.device)
        starts = []
        for start, stop, half_input, input_scale, _ in prob_linear._scaled_input_chunks(value, target, checks):
            product = prob_linear._ORIGINAL_LINEAR(half_input, half_weight)
            implementation.enqueue(product, output[start:stop], input_scale * weight_scale, flags[len(starts)])
            starts.append(start)
            if produced is not None:
                produced(stop)
        checks.finish()
        implementation.finish(flags, starts, 'ProB tail ' + label)
        self.references.extend((value, weight, half_weight, flags, output))
        return output

    def activate(self, value):
        hidden = self.linear(value, self.data['fc1_weight'], 'mlp.fc1')
        gate, up = hidden.chunk(2, dim=-1)
        gate_copy = contiguous(gate, 'MLP_LAYOUT_CORE')
        up_copy = contiguous(up, 'MLP_LAYOUT_CORE')
        gate_wide = conversion.convert(gate_copy, torch.float32)
        silu_wide = functional.silu(gate_wide)
        silu_rounded = conversion.convert(silu_wide, torch.bfloat16)
        silu_restored = conversion.convert(silu_rounded, torch.float32)
        up_wide = conversion.convert(up_copy, torch.float32)
        product = silu_restored * up_wide
        output = conversion.convert(product, torch.bfloat16)
        self.references.extend((hidden, gate_copy, up_copy, gate_wide, silu_wide,
                                silu_rounded, silu_restored, up_wide, product, output))
        return output

    def submit(self, value, start, stop, ready, kind):
        with torch.npu.stream(self.comm):
            self.comm.wait_event(ready)
            view = value[start:stop]
            work = dist.all_reduce(view, op=dist.ReduceOp.SUM, group=self.group, async_op=True)
            work.wait()
            complete = torch.npu.Event()
            complete.record(self.comm)
        self.references.extend((value, view, ready, work, complete))
        self.counts[kind] += 1
        return complete

    def project(self, value, weight, output, kind, overlap):
        previous = 0

        def produced(stop):
            nonlocal previous
            if stop - previous < self.chunk_rows and stop != value.shape[0]:
                return
            ready = torch.npu.Event()
            ready.record(torch.npu.current_stream())
            if kind == 'attention':
                complete = self.submit(output, previous, stop, ready, kind)
                self.ready_groups.put((previous, stop, complete))
            else:
                self.ready_down.put((output, previous, stop, ready))
            previous = stop

        self.linear(value, weight, kind, output=output, produced=produced if overlap else None)
        if overlap:
            if previous != value.shape[0]:
                raise RuntimeError('Incomplete tail projection')
        else:
            for start in range(0, value.shape[0], self.chunk_rows):
                dist.all_reduce(output[start:start + self.chunk_rows], op=dist.ReduceOp.SUM, group=self.group)
                self.counts[kind] += 1

    def consume(self, start, stop, projected, residual, down, overlap):
        selected = self.data['indices'][start:stop]
        self.gate(self.data['residual'][start:stop], self.conditions[2], projected[start:stop],
                  selected, residual[start:stop])
        value = modulation.rms_norm_indexed_scale_shift(residual[start:stop], self.data['norm2_weight'],
            self.conditions[3], self.conditions[4], selected, self.eps)
        activated = self.activate(value)
        self.project(activated, self.data['fc2_weight'], down[start:stop], 'down', overlap)

    def consume_groups(self, projected, residual, down, groups):
        with torch.inference_mode():
            torch.npu.set_device(self.device)
            with torch.npu.stream(self.consumer):
                for _ in range(groups):
                    while True:
                        if self.cancelled.is_set():
                            return
                        try:
                            start, stop, ready = self.ready_groups.get(timeout=0.2)
                            break
                        except Empty:
                            continue
                    self.consumer.wait_event(ready)
                    self.consume(start, stop, projected, residual, down, True)

    def execute(self, data, conditions, eps, overlap=True):
        if self.closed:
            raise RuntimeError('Closed tail engine')
        self.data, self.conditions, self.eps = data, conditions, eps
        self.cancelled.clear()
        self.counts = {'attention': 0, 'down': 0}
        rows, width = data['residual'].shape
        lengths = {rows, min(rows, self.chunk_rows)}
        if rows % self.chunk_rows:
            lengths.add(rows % self.chunk_rows)
        if len(self.gates) > 32:
            for kernel in self.gates.values():
                kernel.close()
            self.gates.clear()
        for length in sorted(lengths):
            for condition in (conditions[2], conditions[5]):
                key = (length, width, condition.shape[0], condition.stride(0))
                if key not in self.gates:
                    self.gates[key] = Gate(*key)
        projected = torch.empty_like(data['residual'], dtype=torch.float32)
        down = torch.empty_like(projected)
        residual = torch.empty_like(data['residual'])
        groups = (rows + self.chunk_rows - 1) // self.chunk_rows
        main = torch.npu.current_stream()
        future = None
        complete = False
        try:
            if overlap:
                self.ready_groups, self.ready_down = Queue(), Queue()
                self.producer.wait_stream(main)
                self.consumer.wait_stream(main)
                future = self.pool.submit(self.consume_groups, projected, residual, down, groups)
                with torch.npu.stream(self.producer):
                    self.project(data['attention_input'], data['attention_weight'], projected, 'attention', True)
                for _ in range(groups):
                    while True:
                        try:
                            output, start, stop, ready = self.ready_down.get(timeout=0.2)
                            break
                        except Empty:
                            if future.done():
                                future.result()
                                raise RuntimeError('Missing tail down projection')
                    self.submit(output, start, stop, ready, 'down')
                future.result(timeout=300)
                main.wait_stream(self.producer)
                main.wait_stream(self.consumer)
                main.wait_stream(self.comm)
            else:
                self.project(data['attention_input'], data['attention_weight'], projected, 'attention', False)
                for start in range(0, rows, self.chunk_rows):
                    self.consume(start, min(start + self.chunk_rows, rows), projected, residual, down, False)
            output = torch.empty_like(residual)
            self.gate(residual, conditions[5], down, data['indices'], output)
            if not bool(torch.stack([(flag == 1).all() for flag in self.gate_flags]).all().item()):
                raise IndexError('Tail Gate index outside condition table')
            if self.counts != {'attention': groups, 'down': groups} or len(self.weights) != 3:
                raise RuntimeError('Invalid tail collective or weight preparation counts')
            self.calls += 1
            complete = True
            return output
        finally:
            if future is not None and not future.done():
                self.cancelled.set()
                future.cancel()
                try:
                    future.result(timeout=30)
                except Exception:
                    pass
            if not complete:
                torch.npu.synchronize()
            self.references, self.gate_flags, self.weights = [], [], {}
            self.data, self.conditions = {}, ()

    def close(self):
        if not self.closed:
            self.pool.shutdown(wait=True, cancel_futures=True)
            torch.npu.synchronize()
            for kernel in self.gates.values():
                kernel.close()
            self.gates.clear()
            self.closed = True
