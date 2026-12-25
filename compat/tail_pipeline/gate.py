"""Validated transport Gate registration and stream-aware submission."""
import ctypes
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys

import torch
import torch_npu
from bf16_direct_store.direct_store import Binary
from torch.utils.cpp_extension import load

from .build_gate import configuration
from .compiler import environment as compiler_environment


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CACHE = Path(os.environ.get('H3_PROB_TAIL_PIPELINE_CACHE', str(ROOT / 'runtime/tail-pipeline'))) / 'gate'
_EXTENSION = None


def extension():
    global _EXTENSION
    if _EXTENSION is None:
        directory = CACHE / 'extension'
        directory.mkdir(parents=True, exist_ok=True)
        package = Path(torch_npu.__file__).resolve().parent
        cann = Path('/usr/local/Ascend/cann-9.1.0')
        with (directory / 'compile.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            _EXTENSION = load(name='prob_tail_transport_gate', sources=[str(HERE / 'queued_gate.cpp')],
                extra_include_paths=[str(package / 'include'), str(cann / 'include')],
                extra_cflags=['-O2', '-g0'], extra_ldflags=['-L' + str(package / 'lib'), '-ltorch_npu',
                '-L' + str(cann / 'lib64'), '-lruntime'], build_directory=str(directory), verbose=True)
    return _EXTENSION


class Gate:
    def __init__(self, rows, width, conditions, stride):
        padded = (width + 1023) // 1024 * 1024
        cached = conditions * padded * 4 <= 147456
        self.config = configuration(rows, width, conditions, stride, tile=1024, cached=cached)
        self.device = torch.npu.current_device()
        self.closed = True
        extension()
        directory = CACHE / 'build'
        directory.mkdir(parents=True, exist_ok=True)
        name = self.config['name']
        path = directory / 'kernel_meta' / (name + '.json')
        with (directory / (name + '.lock')).open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not path.exists():
                with (directory / (name + '.log')).open('w') as log:
                    subprocess.run([sys.executable, str(HERE / 'build_gate.py'), '--rows', str(rows),
                        '--width', str(width), '--conditions', str(conditions), '--condition-stride', str(stride),
                        '--tile', '1024', '--cached', str(int(cached))], cwd=directory,
                        env=compiler_environment(), stdout=log, stderr=subprocess.STDOUT, check=True, timeout=240)
        metadata = json.loads(path.read_text())
        self.blocks = metadata['blockDim']
        self.binary = ctypes.create_string_buffer(path.with_suffix('.o').read_bytes())
        self.stub = ctypes.create_string_buffer(metadata['kernelName'].encode())
        self.lib = ctypes.CDLL('/usr/local/Ascend/cann-9.1.0/lib64/libruntime.so')
        self.lib.rtDevBinaryRegister.argtypes = [ctypes.POINTER(Binary), ctypes.POINTER(ctypes.c_void_p)]
        self.lib.rtFunctionRegister.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p,
                                                ctypes.c_void_p, ctypes.c_uint32]
        self.lib.rtDevBinaryUnRegister.argtypes = [ctypes.c_void_p]
        self.handle = ctypes.c_void_p()
        descriptor = Binary(0x43554245, 0, ctypes.cast(self.binary, ctypes.c_void_p), len(self.binary.raw) - 1)
        self.check(self.lib.rtDevBinaryRegister, ctypes.byref(descriptor), ctypes.byref(self.handle))
        try:
            self.check(self.lib.rtFunctionRegister, self.handle, ctypes.cast(self.stub, ctypes.c_void_p),
                       metadata['kernelName'].encode(), ctypes.cast(self.stub, ctypes.c_void_p), 0)
        except BaseException:
            self.check(self.lib.rtDevBinaryUnRegister, self.handle)
            raise
        self.closed = False

    @staticmethod
    def check(function, *arguments):
        status = function(*arguments)
        if status:
            raise RuntimeError(str(function.__name__) + ': ' + str(status))

    def enqueue(self, residual, condition, branch, indices, output):
        tensors = (residual, condition, branch, indices, output)
        shape = (self.config['rows'], self.config['width'])
        if (self.closed or torch.is_grad_enabled() or torch.npu.current_device() != self.device
                or any(value.device.type != 'npu' or value.device.index != self.device
                       or value.requires_grad or value.data_ptr() % 32 for value in tensors)
                or any(value.dtype != torch.bfloat16 for value in (residual, condition, output))
                or branch.dtype != torch.float32 or indices.dtype != torch.int64
                or any(tuple(value.shape) != shape for value in (residual, branch, output))
                or indices.shape != residual.shape[:1]
                or tuple(condition.shape) != (self.config['conditions'], shape[1])
                or condition.stride() != (self.config['condition_stride'], 1)
                or any(not value.is_contiguous() for value in (residual, branch, indices, output))):
            raise ValueError('Unsupported transport Gate metadata')
        flags = torch.empty((self.blocks, 8), dtype=torch.int32, device=residual.device)
        extension().enqueue(*tensors[:4], output, flags, ctypes.cast(self.stub, ctypes.c_void_p).value, self.blocks)
        return flags

    def close(self):
        if not self.closed:
            if torch.npu.current_device() != self.device:
                raise ValueError('Close transport Gate on owning device')
            torch.npu.synchronize()
            self.check(self.lib.rtDevBinaryUnRegister, self.handle)
            self.closed = True
