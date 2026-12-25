"""Fuse strided gate/up loads, SiLU and product. Round to BF16 twice."""

from pathlib import Path
import hashlib, sys

here = Path(__file__).resolve().parent
math_dir = here


def name(width, variant):
    rev = hashlib.sha256(
        Path(__file__).read_bytes() + (math_dir / "vector_math.py").read_bytes()
    ).hexdigest()[:12]
    return f"prob_act_{variant}_w{width}_{rev}"


def build(width, variant):
    from tbe import tik
    from tbe.common.platform import set_current_compile_soc_info

    sys.path.insert(0, str(math_dir))
    from vector_math import VectorMath

    assert width % 256 == 0 and 256 <= width <= 2048 and variant in ("stable",)
    set_current_compile_soc_info("Ascend910")
    op = tik.Tik()
    packed = op.Tensor("uint16", (1 << 30,), name="packed", scope=tik.scope_gm)
    out = op.Tensor("uint16", (1 << 29,), name="out", scope=tik.scope_gm)
    count = op.InputScalar("int64", name="count")
    n = width // 64
    with op.for_range(0, 32, block_num=32) as core:
        vm = VectorMath(op, tik, width)
        raw = op.Tensor("uint16", (width * 2,), name="raw", scope=tik.scope_ubuf)
        gate = op.Tensor("float32", (width,), name="gate", scope=tik.scope_ubuf)
        up = op.Tensor("float32", (width,), name="up", scope=tik.scope_ubuf)
        denom = op.Tensor("float32", (width,), name="denom", scope=tik.scope_ubuf)
        numerator = op.Tensor(
            "float32", (width,), name="numerator", scope=tik.scope_ubuf
        )
        with op.for_range(0, (count // width + 31) // 32) as i:
            row = core + i * 32
            with op.if_scope(row < count // width):
                op.data_move(raw, packed[row * width * 2], 0, 1, width // 8, 0, 0)
                vm.expand(raw, gate)
                vm.expand(raw[width:], up)
                # Keep both exponent inputs non-positive for large negative BF16 gates.
                op.vabs(64, denom, gate, n, 1, 1, 8, 8)
                op.vmuls(64, denom, denom, -1.0, n, 1, 1, 8, 8)
                op.vadd(64, numerator, gate, denom, n, 1, 1, 1, 8, 8, 8)
                op.vmuls(64, numerator, numerator, 0.5, n, 1, 1, 8, 8)
                op.vexp(64, numerator, numerator, n, 1, 1, 8, 8)
                op.vexp(64, denom, denom, n, 1, 1, 8, 8)
                op.vadds(64, denom, denom, 1.0, n, 1, 1, 8, 8)
                op.vmul(64, gate, gate, numerator, n, 1, 1, 1, 8, 8, 8)
                op.vdiv(64, gate, gate, denom, n, 1, 1, 1, 8, 8, 8)
                vm.native(gate)
                op.vmul(64, up, gate, up, n, 1, 1, 1, 8, 8, 8)
                vm.model_output(up, raw)
                op.data_move(out[row * width], raw, 0, 1, width // 16, 0, 0)
    op.BuildCCE(
        kernel_name=name(width, variant),
        inputs=[packed],
        outputs=[out],
        flowtable=[count],
    )


if __name__ == "__main__":
    build(int(sys.argv[1]), sys.argv[2])
