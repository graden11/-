"""Load the unchanged successful main environment plus isolated experiment hooks."""
import importlib.util
from pathlib import Path

path = Path('/workspace/codex/h3-prob/compat/sitecustomize.py')
spec = importlib.util.spec_from_file_location('_main_compat', path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

import sys
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'handoff/experiments/bf16-direct-store-20261130'))
sys.path.insert(0, str(ROOT / 'repairs/gil-release'))
import queued_store
assert Path(queued_store.__file__).resolve().parent == ROOT / 'repairs/gil-release'

import prob_direct_output
prob_direct_output.install()
from experiment_hooks import install
install()
