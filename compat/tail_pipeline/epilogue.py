"""Checked FP16 products to rounded FP32 communication buffers."""
import ctypes
import fcntl
import json
import math
import os
from pathlib import Path
import subprocess
import sys

import torch
import torch_npu
from torch.utils.cpp_extension import load
from bf16_direct_store.direct_store import Binary
from .build_epilogue import MAX_ELEMENTS, configuration
from .compiler import environment as compiler_environment

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CACHE = Path(os.environ.get('H3_PROB_TAIL_PIPELINE_CACHE', str(ROOT / 'runtime/tail-pipeline'))) / 'epilogue'
_EXTENSION = None
_KERNELS = {}


def extension():
    global _EXTENSION
    if _EXTENSION is None:
        directory = CACHE / 'extension'
        directory.mkdir(parents=True, exist_ok=True)
        package = Path(torch_npu.__file__).resolve().parent
        cann = Path('/usr/local/Ascend/cann-9.1.0')
        with (directory / 'compile.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            _EXTENSION = load(name='prob_tail_transport_epilogue', sources=[str(HERE / 'queued_epilogue.cpp')],
                extra_include_paths=[str(package / 'include'), str(cann / 'include')],
                extra_cflags=['-O2', '-g0'], extra_ldflags=['-L' + str(package / 'lib'), '-ltorch_npu',
                '-L' + str(cann / 'lib64'), '-lruntime'], build_directory=str(directory), verbose=True)
    return _EXTENSION


def supported(tensor, dtype):
    return (tensor.device.type == 'npu' and tensor.dtype == dtype and tensor.layout == torch.strided
            and tensor.is_contiguous() and 0 < tensor.numel() <= MAX_ELEMENTS and tensor.numel() % 16 == 0
            and tensor.data_ptr() % 32 == 0 and not torch.is_grad_enabled() and not tensor.requires_grad
            and not tensor.is_conj() and not tensor.is_neg()
            and torch.npu.current_device() == tensor.device.index and torch.npu.get_soc_version() == 103
            and torch_npu.get_npu_format(tensor) in (0, 2))


class Kernel:
    def __init__(self):
        self.device = torch.npu.current_device()
        self.closed = True
        extension()
        config = configuration()
        directory = CACHE / 'build'
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / 'kernel_meta' / (config['name'] + '.json')
        with (directory / (config['name'] + '.lock')).open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not path.exists():
                with (directory / (config['name'] + '.log')).open('w') as log:
                    subprocess.run([sys.executable, str(HERE / 'build_epilogue.py')], cwd=directory,
                                   env=compiler_environment(), stdout=log, stderr=subprocess.STDOUT,
                                   check=True, timeout=240)
        metadata = json.loads(path.read_text())
        assert metadata['blockDim'] == 32
        blob = path.with_suffix('.o').read_bytes()
        self.binary = ctypes.create_string_buffer(blob)
        self.stub = ctypes.create_string_buffer(metadata['kernelName'].encode())
        self.lib = ctypes.CDLL('/usr/local/Ascend/cann-9.1.0/lib64/libruntime.so')
        self.lib.rtDevBinaryRegister.argtypes = [ctypes.POINTER(Binary), ctypes.POINTER(ctypes.c_void_p)]
        self.lib.rtFunctionRegister.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_uint32]
        self.lib.rtDevBinaryUnRegister.argtypes = [ctypes.c_void_p]
        self.handle = ctypes.c_void_p()
        descriptor = Binary(0x43554245, 0, ctypes.cast(self.binary, ctypes.c_void_p), len(blob))
        self.check(self.lib.rtDevBinaryRegister, ctypes.byref(descriptor), ctypes.byref(self.handle))
        try:
            self.check(self.lib.rtFunctionRegister, self.handle, ctypes.cast(self.stub, ctypes.c_void_p),
                       metadata['kernelName'].encode(), ctypes.cast(self.stub, ctypes.c_void_p), 0)
        except BaseException:
            self.check(self.lib.rtDevBinaryUnRegister, self.handle)
            raise
        self.closed = False

    @staticmethod
    def check(function, *args):
        code = function(*args)
        if code:
            raise RuntimeError(f'{function.__name__}: {code}')

    def close(self):
        if not self.closed:
            assert torch.npu.current_device() == self.device
            torch.npu.synchronize()
            self.check(self.lib.rtDevBinaryUnRegister, self.handle)
            self.closed = True


def enqueue(source, output, factor, flags=None):
    if (not supported(source, torch.float16) or not supported(output, torch.float32)
            or source.shape != output.shape or source.device != output.device
            or not math.isfinite(factor) or abs(factor) > 3.4028234663852886e38):
        raise ValueError('Supported FP16/FP32 pair and finite FP32 factor required')
    if flags is None:
        flags = torch.empty((32, 3, 16), dtype=torch.int16, device=source.device)
    if (not supported(flags, torch.int16) or flags.shape != (32, 3, 16) or flags.device != source.device):
        raise ValueError('Contiguous [32,3,16] flags required')
    key = (os.getpid(), source.device.index)
    if key not in _KERNELS:
        _KERNELS[key] = Kernel()
    kernel = _KERNELS[key]
    if kernel.closed:
        raise RuntimeError('Closed Linear epilogue kernel')
    extension().enqueue(source, output, flags, ctypes.cast(kernel.stub, ctypes.c_void_p).value, factor)
    return flags


def close_all():
    for kernel in _KERNELS.values():
        kernel.close()
    _KERNELS.clear()



def can_enqueue(source, output, factor):
    """Unsupported metadata follows the original checked path, before enqueue."""
    return (supported(source, torch.float16) and supported(output, torch.float32)
            and source.shape == output.shape and source.device == output.device
            and source.untyped_storage().data_ptr() != output.untyped_storage().data_ptr()
            and math.isfinite(factor) and abs(factor) <= 3.4028234663852886e38)


def finish(flags, starts, context):
    """Read the original three rejection stages once for all fused chunks."""
    if not starts:
        return
    statuses = (flags[:len(starts)].permute(0, 2, 1, 3).reshape(-1, 512) == -1).all(dim=-1).cpu().tolist()
    stages = ('FP16 range/saturation boundary in FP16 product',
              'non-finite restored FP32 output', 'non-finite model output')
    for index, passed in enumerate(statuses):
        if not passed:
            raise FloatingPointError(context + ': ' + stages[index % 3] + ' at chunk ' + str(starts[index // 3]))
