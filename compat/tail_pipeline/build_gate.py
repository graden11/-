"""Wider-tile FP32 transport Gate with exact RNE and optional condition reuse."""
import argparse
import hashlib
import json
from pathlib import Path


def configuration(rows, width, conditions, condition_stride, tile=1024, cached=True):
    if (rows <= 0 or rows % 4 or width <= 0 or width % 256 or conditions <= 0
            or condition_stride < width or condition_stride % 16 or tile not in (256, 1024, 2048)):
        raise ValueError('Unsupported aligned shape or tile')
    padded_width = (width + tile - 1) // tile * tile
    if cached and (tile > 1024 or conditions * padded_width * 4 > 147456):
        raise ValueError('Condition cache exceeds verified UB budget')
    revision = hashlib.sha256(Path(__file__).read_bytes() + Path(__file__).with_name('vector_math.py').read_bytes()).hexdigest()[:12]
    return dict(rows=rows, width=width, conditions=conditions, condition_stride=condition_stride,
                tile=tile, cached=cached, padded_width=padded_width, cores=min(32, rows),
                name=f'prob_transport_vector_t{tile}_c{int(cached)}_r{rows}_w{width}_g{conditions}_s{condition_stride}_{revision}')


def build(rows, width, conditions, condition_stride, tile=1024, cached=True):
    from tbe import tik
    from tbe.common.platform import set_current_compile_soc_info
    from vector_math import VectorMath
    set_current_compile_soc_info('Ascend910')
    config = configuration(rows, width, conditions, condition_stride, tile, cached)
    instance = tik.Tik()
    residual = instance.Tensor('uint16', (rows, width), name='residual', scope=tik.scope_gm)
    branch = instance.Tensor('float32', (rows, width), name='branch', scope=tik.scope_gm)
    gate = instance.Tensor('uint16', ((conditions - 1) * condition_stride + width,), name='gate', scope=tik.scope_gm)
    indices = instance.Tensor('int64', (rows,), name='indices', scope=tik.scope_gm)
    output = instance.Tensor('uint16', (rows, width), name='output', scope=tik.scope_gm)
    flags = instance.Tensor('int32', (config['cores'], 8), name='flags', scope=tik.scope_gm)
    with instance.for_range(0, config['cores'], block_num=config['cores']) as core:
        math = VectorMath(instance, tik, tile)
        residual_bits = instance.Tensor('uint16', (tile,), name='residual_bits', scope=tik.scope_ubuf)
        gate_bits = instance.Tensor('uint16', (tile,), name='gate_bits', scope=tik.scope_ubuf)
        output_bits = instance.Tensor('uint16', (tile,), name='output_bits', scope=tik.scope_ubuf)
        residual_wide = instance.Tensor('float32', (tile,), name='residual_wide', scope=tik.scope_ubuf)
        branch_wide = instance.Tensor('float32', (tile,), name='branch_wide', scope=tik.scope_ubuf)
        if cached:
            condition_cache = instance.Tensor('float32', (conditions, config['padded_width']), name='condition_cache', scope=tik.scope_ubuf)
        else:
            gate_wide = instance.Tensor('float32', (tile,), name='gate_wide', scope=tik.scope_ubuf)
        index_ub = instance.Tensor('int64', (4,), name='index_ub', scope=tik.scope_ubuf)
        accepted = instance.Tensor('int32', (8,), name='accepted', scope=tik.scope_ubuf)
        index = instance.Scalar('int64', name='condition_index')
        instance.vector_dup(8, accepted, 1, 1, 1, 8)
        instance.vector_dup(128, gate_bits, 0, tile // 128, 1, 8)

        def chunks(action):
            with instance.for_range(0, config['padded_width'] // tile) as chunk:
                valid = instance.Scalar('int64', name='valid', init_value=tile)
                if width % tile:
                    with instance.if_scope(chunk == config['padded_width'] // tile - 1):
                        valid.set_as(width % tile)
                action(chunk * tile, valid)

        if cached:
            with instance.for_range(0, conditions) as condition:
                def load_condition(offset, valid):
                    instance.data_move(gate_bits, gate[condition * condition_stride + offset], 0, 1, valid // 16, 0, 0)
                    math.expand(gate_bits, condition_cache, condition * config['padded_width'] + offset)
                chunks(load_condition)

        with instance.for_range(0, (rows + config['cores'] - 1) // config['cores']) as iteration:
            row = iteration * config['cores'] + core
            with instance.if_scope(row < rows):
                instance.data_move(index_ub, indices[row // 4 * 4], 0, 1, 1, 0, 0)
                index.set_as(index_ub[row % 4])
                with instance.if_scope((index >= 0) & (index < conditions)):
                    def consume(offset, valid):
                        instance.data_move(residual_bits, residual[row * width + offset], 0, 1, valid // 16, 0, 0)
                        instance.data_move(branch_wide, branch[row * width + offset], 0, 1, valid // 8, 0, 0)
                        math.expand(residual_bits, residual_wide)
                        math.native(branch_wide)
                        if cached:
                            gate_operand = condition_cache[index * config['padded_width'] + offset]
                        else:
                            instance.data_move(gate_bits, gate[index * condition_stride + offset], 0, 1, valid // 16, 0, 0)
                            math.expand(gate_bits, gate_wide)
                            gate_operand = gate_wide
                        instance.vmul(64, branch_wide, gate_operand, branch_wide, tile // 64, 1, 1, 1, 8, 8, 8)
                        instance.vadd(64, residual_wide, residual_wide, branch_wide, tile // 64, 1, 1, 1, 8, 8, 8)
                        math.model_output(residual_wide, output_bits)
                        instance.data_move(output[row * width + offset], output_bits, 0, 1, valid // 16, 0, 0)
                    chunks(consume)
                with instance.else_scope():
                    instance.vector_dup(8, accepted, 0, 1, 1, 8)
        instance.data_move(flags[core * 8], accepted, 0, 1, 1, 0, 0)
    instance.BuildCCE(kernel_name=config['name'], inputs=[residual, gate, branch, indices], outputs=[output, flags])
    return config


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    for arg in ('rows', 'width', 'conditions', 'condition-stride', 'tile', 'cached'):
        parser.add_argument('--' + arg, type=int, required=True)
    arguments = parser.parse_args()
    print(json.dumps(build(arguments.rows, arguments.width, arguments.conditions, arguments.condition_stride, arguments.tile, bool(arguments.cached))), flush=True)
