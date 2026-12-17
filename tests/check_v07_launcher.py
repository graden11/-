"""Capture the release launcher; verify both defaults, fallbacks and service policy."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    project = Path(__file__).resolve().parents[1]
    rows = []
    with tempfile.TemporaryDirectory(prefix='h3-v07-launcher-') as temporary:
        directory = Path(temporary)
        capture = directory / 'capture.py'
        capture.write_text('import os,sys,json\nprint(json.dumps({"env":dict(os.environ),"args":sys.argv[1:]}))\n')
        binary = directory / 'vllm'
        binary.write_text(f'#!/bin/bash\nexec {sys.executable} -S "{capture}" "$@"\n')
        binary.chmod(0o755)
        environment = {key: value for key, value in os.environ.items() if not key.startswith('H3_')}
        environment['PATH'] = str(directory) + ':' + environment['PATH']
        script = 'source() { case "$1" in */env.sh) return 0;; *) builtin source "$@";; esac; }; export -f source; bash "$1" --port 18090'
        for index, (linear, prepare, policy) in enumerate([(None, None, 'text'), ('0', '0', 'text'), ('1', '1', 'full')]):
            environment.update(H3_RUN_DIR=str(directory / f'run-{index}'), H3_PROB_STAGE_POLICY=policy)
            for key, value in [('H3_PROB_LINEAR_EPILOGUE', linear), ('H3_PROB_ATTN_PREPARE_CORE', prepare)]:
                if value is None:
                    environment.pop(key, None)
                else:
                    environment[key] = value
            output = subprocess.check_output(['bash', '-c', script, 'capture', str(project / 'scripts/start-v07-sequential.sh')], env=environment, text=True)
            data = json.loads(output)
            values = data['env']
            assert values['H3_PROB_LINEAR_EPILOGUE'] == (linear or '1')
            assert values['H3_PROB_ATTN_PREPARE_CORE'] == (prepare or '1')
            assert values['H3_PROB_STAGE_POLICY'] == policy
            assert values['PYTHONPATH'].split(':')[0] == str(project / 'runtime_adapters/residency-site')
            assert values['H3_PROB_T2VA_IDLE_DIAGNOSTICS_DIR'] == environment['H3_RUN_DIR'] + '/placement'
            for name in ('ATTN', 'QKV', 'MLP_UP', 'MLP_DOWN', 'ATTN_OUT'):
                assert values[f'H3_PROB_{name}_FP16_CHECK'] == '1'
            assert '--tensor-parallel-size' in data['args'] and data['args'][-2:] == ['--port', '18090']
            repeated = subprocess.run(['bash', '-c', script, 'capture', str(project / 'scripts/start-v07-sequential.sh')], env=environment, capture_output=True)
            assert repeated.returncode != 0
            rows.append({'linear': values['H3_PROB_LINEAR_EPILOGUE'], 'prepare': values['H3_PROB_ATTN_PREPARE_CORE'], 'policy': policy, 'passed': True})
        environment.update(H3_RUN_DIR=str(directory / 'invalid'), H3_PROB_STAGE_POLICY='invalid')
        invalid = subprocess.run(['bash', '-c', script, 'capture', str(project / 'scripts/start-v07-sequential.sh')], env=environment, capture_output=True)
        assert invalid.returncode != 0 and b'must be text or full' in invalid.stderr
    args.output.write_text(json.dumps({'passed': True, 'cases': rows, 'invalid_policy_rejected': True}, indent=2) + '\n')
    print('PASS v0.7 launcher defaults, explicit fallback switches, policy and directory guards')


if __name__ == '__main__':
    main()
