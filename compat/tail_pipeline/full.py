"""Synchronous TP8 tail preserving both original full FP32 SUM messages."""
import os
import torch
import torch.distributed as dist
import torch_npu
import prob_linear
from .gate import Gate
from . import swiglu


class FullTail:
    def __init__(self, group, counts):
        self.group = group
        self.counts = counts
        self.gates = {}
        self.activation = None
        self.transport = os.environ.get('H3_PROB_TRANSPORT') == '1'
        self.vector = os.environ.get('H3_PROB_VECTOR_GATE') == '1'
        self.fuse = os.environ.get('H3_PROB_SWIGLU') == '1'
        self.prepare = int(os.environ.get('H3_PROB_TAIL_PREPARE_ROWS', '2048'))
        if self.prepare not in (2048, 8192) or dist.get_world_size(group) != 8:
            raise ValueError('Full tail requires TP8 and a supported preparation window')

    def close(self):
        if self.activation is not None:
            self.activation.close()
            self.activation = None
        for gate in self.gates.values():
            gate.close()
        self.gates.clear()

    def activate(self, hidden):
        if self.fuse and swiglu.supported(hidden):
            width = hidden.shape[1] // 2
            if self.activation is None or self.activation.width != width:
                if self.activation is not None:
                    self.activation.close()
                self.activation = swiglu.SwiGLU(width)
            self.counts['swiglu'] += 1
            return self.activation(hidden)
        if self.fuse:
            self.counts['swiglu_fallback'] += 1
        return torch_npu.npu_swiglu(hidden)

    def execute(self, data, conditions, eps, prefix):
        from vllm_omni.diffusion.layers import indexed_modulation as modulation

        indices = data['indices']

        def linear(value, weight, label, transport=False):
            return prob_linear.scaled_fp16_linear(value, data[weight], prefix=prefix + label,
                                                  prepare_rows=self.prepare, transport=transport)

        def branch(value, weight, label, residual, condition):
            buf = linear(value, weight, label, self.transport).float()
            self.counts['transport'] += int(self.transport)
            dist.all_reduce(buf, op=dist.ReduceOp.SUM, group=self.group)
            self.counts['full_sum'] += 1
            if not self.vector:
                return modulation.indexed_gate(residual, condition, buf.bfloat16(), indices)
            key = (*residual.shape, condition.shape[0], condition.stride(0))
            if key not in self.gates:
                self.gates[key] = Gate(*key)
            output = torch.empty_like(residual)
            flags = self.gates[key].enqueue(residual, condition, buf, indices, output)
            if not bool((flags == 1).all().item()):
                raise IndexError('Invalid condition table index')
            self.counts['vector_gate'] += 1
            return output

        updated = branch(data['attention_input'], 'attention_weight', '.attn.out_proj',
                         data['residual'], conditions[2])
        hidden = modulation.rms_norm_indexed_scale_shift(updated, data['norm2_weight'],
                                                         conditions[3], conditions[4], indices, eps)
        active = self.activate(linear(hidden, 'fc1_weight', '.mlp.fc1'))
        self.counts['prepare_rows_' + str(self.prepare)] += 3
        return branch(active, 'fc2_weight', '.mlp.fc2', updated, conditions[5])
