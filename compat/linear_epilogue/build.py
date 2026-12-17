"""Runtime-length original-910 Linear epilogue with original three checks."""
import hashlib
import json
from pathlib import Path

MAX_ELEMENTS = 1 << 30


def configuration():
    helper = Path(__file__).resolve().parents[2] / 'compat/modulation_fusion/bit_math.py'
    revision = hashlib.sha256(Path(__file__).read_bytes() + helper.read_bytes()).hexdigest()[:12]
    return {'name': 'prob_linear_epilogue_t256_' + revision, 'tile': 256, 'cores': 32}


def build():
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'compat/modulation_fusion'))
    from bit_math import BitMath
    from tbe import tik
    from tbe.common.platform import set_current_compile_soc_info

    set_current_compile_soc_info('Ascend910')
    config = configuration()
    instance = tik.Tik()
    source = instance.Tensor('float16', (MAX_ELEMENTS,), name='source', scope=tik.scope_gm)
    output = instance.Tensor('uint16', (MAX_ELEMENTS,), name='output', scope=tik.scope_gm)
    flags = instance.Tensor('uint16', (32, 3, 16), name='flags', scope=tik.scope_gm)
    count = instance.InputScalar('int64', name='count')
    multiplier = instance.InputScalar('float32', name='multiplier')
    tasks = (count + 255) // 256
    with instance.for_range(0, 32, block_num=32) as core:
        bits = BitMath(instance, tik)
        half = instance.Tensor('float16', (256,), name='half_values', scope=tik.scope_ubuf)
        values = instance.Tensor('float32', (256,), name='values', scope=tik.scope_ubuf)
        magnitude = instance.Tensor('float32', (256,), name='magnitude', scope=tik.scope_ubuf)
        packed = instance.Tensor('uint16', (256,), name='packed', scope=tik.scope_ubuf)
        bound = instance.Tensor('float32', (64,), name='bound', scope=tik.scope_ubuf)
        compared = instance.Tensor('uint16', (16,), name='compared', scope=tik.scope_ubuf)
        accepted = instance.Tensor('uint16', (3, 16), name='accepted', scope=tik.scope_ubuf)
        instance.vector_dup(48, accepted, 65535, 1, 1, 8)

        def check(stage, strict):
            instance.vabs(64, magnitude, values, 4, 1, 1, 8, 8)
            instance.vector_dup(64, bound, 65504. if strict else 3.4028234663852886e38, 1, 1, 8)
            method = instance.vcmpv_lt if strict else instance.vcmpv_le
            method(compared, magnitude, bound, 4, 1, 1, 8, 0)
            instance.vand(16, accepted[stage * 16], accepted[stage * 16], compared,
                          1, 1, 1, 1, 8, 8, 8)

        with instance.for_range(0, (tasks + 31) // 32) as iteration:
            task = iteration * 32 + core
            with instance.if_scope(task < tasks):
                valid = instance.Scalar('int64', name='valid', init_value=256)
                with instance.if_scope(task == tasks - 1):
                    valid.set_as(count - task * 256)
                instance.vector_dup(128, half, 0, 2, 1, 8)
                instance.data_move(half, source[task * 256], 0, 1, valid // 16, 0, 0)
                instance.vconv(64, '', values, half, 4, 1, 1, 8, 4)
                check(0, True)
                instance.vmuls(64, values, values, multiplier, 4, 1, 1, 8, 8)
                check(1, False)
                bits.round(values, packed)
                bits.expand(packed, values)
                check(2, False)
                instance.data_move(output[task * 256], packed, 0, 1, valid // 16, 0, 0)
        instance.data_move(flags[core * 48], accepted, 0, 1, 3, 0, 0)
    instance.BuildCCE(kernel_name=config['name'], inputs=[source], outputs=[output, flags], flowtable=[count, multiplier])
    return config


if __name__ == '__main__':
    print(json.dumps(build()), flush=True)
