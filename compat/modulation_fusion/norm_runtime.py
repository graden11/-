"""Shared registration and lifecycle for the deployed affine fusion kernel.

Subclasses provide configuration, extension and builder; reduction remains
in the original PyTorch normalization path.
"""

import ctypes
import fcntl
import json
from pathlib import Path
import subprocess
import sys

import torch

from bf16_direct_store.direct_store import Binary

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / 'runtime/fused-norm'


class Norm:
    def __init__(self, rows, width, conditions, stride, eps):
        self.config = self.configuration(rows, width, conditions, stride, eps)
        self.device = torch.npu.current_device()
        self.closed = True
        self.extension()
        directory = CACHE / 'build'
        directory.mkdir(parents=True, exist_ok=True)
        name = self.config['name']
        path = directory / 'kernel_meta' / (name + '.json')
        with (directory / (name + '.lock')).open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not path.exists():
                with (directory / (name + '.log')).open('w') as log:
                    subprocess.run([sys.executable, str(Path(__file__).with_name(self.builder)),
                        '--rows', str(rows), '--width', str(width), '--conditions', str(conditions),
                        '--stride', str(stride), '--eps', str(eps)], cwd=directory, stdout=log,
                        stderr=subprocess.STDOUT, timeout=240, check=True)
        metadata = json.loads(path.read_text())
        self.blocks = metadata['blockDim']
        blob = path.with_suffix('.o').read_bytes()
        self.binary = ctypes.create_string_buffer(blob)
        self.stub = ctypes.create_string_buffer(metadata['kernelName'].encode())
        self.lib = ctypes.CDLL('/usr/local/Ascend/cann-9.1.0/lib64/libruntime.so')
        self.lib.rtDevBinaryRegister.argtypes = [ctypes.POINTER(Binary), ctypes.POINTER(ctypes.c_void_p)]
        self.lib.rtFunctionRegister.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p,
                                                ctypes.c_void_p, ctypes.c_uint32]
        self.lib.rtDevBinaryUnRegister.argtypes = [ctypes.c_void_p]
        self.handle = ctypes.c_void_p()
        descriptor = Binary(0x43554245, 0, ctypes.cast(self.binary, ctypes.c_void_p), len(blob))
        self.check(self.lib.rtDevBinaryRegister, ctypes.byref(descriptor), ctypes.byref(self.handle))
        self.check(self.lib.rtFunctionRegister, self.handle, ctypes.cast(self.stub, ctypes.c_void_p),
                   metadata['kernelName'].encode(), ctypes.cast(self.stub, ctypes.c_void_p), 0)
        self.closed = False

    @staticmethod
    def check(function, *arguments):
        result = function(*arguments)
        if result:
            raise RuntimeError(f'{function.__name__}: {result}')

    def close(self):
        if not self.closed:
            if torch.npu.current_device() != self.device:
                raise ValueError('Close on owning device')
            torch.npu.synchronize()
            self.check(self.lib.rtDevBinaryUnRegister, self.handle)
            self.closed = True
