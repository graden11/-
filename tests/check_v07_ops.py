"""Real packaged paths: same-input epilogue, flags, preparation and linear dispatch."""
import argparse
import json
import os
from pathlib import Path

import torch
import torch_npu
import prob_linear
from linear_epilogue import runtime as epilogue
from native_attention import native_operator
from runtime_cast import runtime as cast


def bits(left, right):
    return torch.equal(left.detach().cpu().contiguous().view(torch.int16), right.detach().cpu().contiguous().view(torch.int16))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    assert Path(prob_linear.__file__).resolve() == root / 'compat/prob_linear.py'
    assert Path(epilogue.__file__).resolve() == root / 'compat/linear_epilogue/runtime.py'
    assert Path(native_operator.__file__).resolve() == root / 'compat/native_attention/native_operator.py'
    torch.set_num_threads(2)
    torch.manual_seed(1217)
    rows = []
    with torch.inference_mode():
        for rank in range(8):
            torch.npu.set_device(rank)
            for length in (17, 113, 769):
                source = torch.randn(length, 3 * 2 * 128).bfloat16().to('npu')
                value = source[:, 4 * 128:].view(length, 2, 128).unsqueeze(0).permute(0, 2, 1, 3)
                padding = (length + 15) // 16 * 16
                os.environ['H3_PROB_ATTN_PREPARE_CORE'] = '0'
                old, old_scale = native_operator.prepare_operand(value, padding)
                before = cast.COUNTS.get('expand', 0)
                os.environ['H3_PROB_ATTN_PREPARE_CORE'] = '1'
                new, new_scale = native_operator.prepare_operand(value, padding)
                assert bits(old, new) and old_scale == new_scale
                assert cast.COUNTS.get('expand', 0) == before + 1
                rows.append({'rank': rank, 'kind': 'preparation', 'length': length, 'bits_equal': True})
            for count, factor in ((16, 1.), (4112, .125), (8192, 16.)):
                source = torch.randn(count).half().to('npu')
                output = torch.empty_like(source, dtype=torch.bfloat16)
                reference = (source.float() * factor).bfloat16()
                flags = epilogue.enqueue(source, output, factor)
                epilogue.finish(flags.unsqueeze(0), [0], 'packaged test')
                assert bits(reference, output)
                rows.append({'rank': rank, 'kind': 'same_product_epilogue', 'count': count, 'bits_equal': True})
            source = torch.full((16,), 65504., dtype=torch.float16, device='npu')
            output = torch.empty_like(source, dtype=torch.bfloat16)
            flags = epilogue.enqueue(source, output, 1.)
            try:
                epilogue.finish(flags.unsqueeze(0), [0], 'range rejection')
            except FloatingPointError:
                pass
            else:
                raise AssertionError('FP16 saturation boundary accepted')
            x = torch.randn(17, 128).bfloat16().to('npu')
            weight = torch.randn(32, 128).bfloat16().to('npu')
            original = epilogue.enqueue
            calls = []

            def checked(source, output, factor, *values, **named):
                result = original(source, output, factor, *values, **named)
                assert bits((source.float() * factor).bfloat16(), output)
                calls.append(1)
                return result

            epilogue.enqueue = checked
            try:
                os.environ['H3_PROB_LINEAR_EPILOGUE'] = '1'
                result = prob_linear.scaled_fp16_linear(x, weight)
                assert result.shape == (17, 32) and torch.isfinite(result.float()).all() and len(calls) == 1
                os.environ['H3_PROB_LINEAR_EPILOGUE'] = '0'
                prob_linear.scaled_fp16_linear(x, weight)
                assert len(calls) == 1
            finally:
                epilogue.enqueue = original
            rows.append({'rank': rank, 'kind': 'linear_dispatch_and_same_gemm', 'enabled_calls': 1, 'disabled_calls': 0, 'range_rejection': True})
            epilogue.close_all()
            cast.close_all()
            torch.npu.synchronize()
            print('PASS rank', rank, 'checks', len(rows), flush=True)
    args.output.write_text(json.dumps({'passed': True, 'checks': rows, 'packaged_import_paths_verified': True,
                                      'scope': 'Eight devices, real packaged operators and flags. Not a new full model benchmark.'}, indent=2) + '\n')


if __name__ == '__main__':
    main()
