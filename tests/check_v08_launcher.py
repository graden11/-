"""Exercise the v0.8 wrapper without loading the model or allocating devices."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    root = Path(__file__).resolve().parents[1]
    launcher = root / "scripts/start-v08-sequential.sh"
    with tempfile.TemporaryDirectory(prefix="h3-v08-") as folder:
        directory = Path(folder)
        binary = directory / "vllm"
        binary.write_text(
            '#!/bin/bash\nexec "' + sys.executable + '" -S -c \'import os,json,sys; '
            'print(json.dumps([{key:value for key,value in os.environ.items() '
            'if key.startswith("H3_")},sys.argv[1:]]))\' "$@"\n'
        )
        binary.chmod(0o755)
        command = ['bash', '-c', 'source() { return 0; }; export -f source; bash "$1" --port 18090',
                   'check', str(launcher)]

        def invoke(label, expect_success=True, **options):
            env = {"PATH": folder + ":" + os.environ["PATH"], "H3_RUN_DIR": str(directory / label)}
            env.update({"H3_PROB_" + key: value for key, value in options.items()})
            result = subprocess.run(command, env=env, text=True, capture_output=True)
            if not expect_success:
                assert result.returncode != 0 and not result.stdout, label
                return
            assert not result.returncode, result.stderr
            values, args = json.loads(result.stdout)
            assert args[0] == "serve" and args[-2:] == ["--port", "18090"]
            assert values["H3_PROB_LINEAR_EPILOGUE"] == values["H3_PROB_ATTN_PREPARE_CORE"] == "1"
            return {key.removeprefix("H3_PROB_"): value for key, value in values.items()}

        default = invoke("default")
        switches = ("V08", "TRANSPORT", "VECTOR_GATE", "SWIGLU")
        assert all(default[key] == "1" for key in switches)
        assert default["TAIL_PREPARE_ROWS"] == "8192"
        assert default["TAIL_PIPELINE"] == default["LONG_ATTENTION"] == default["DETERMINISTIC"] == "0"
        assert default["TAIL_PIPELINE_AUDIT_DIR"] == str(directory / "default/tail-full")
        fallback = invoke("fallback", V08="0", DETERMINISTIC="1", LONG_ATTENTION="1")
        assert all(fallback[key] == "0" for key in switches)
        assert fallback["TAIL_PREPARE_ROWS"] == "2048"
        assert fallback["LONG_ATTENTION"] == fallback["DETERMINISTIC"] == "1"
        for key in switches[1:]:
            assert invoke(key, **{key: "0"})[key] == "0"
        invoke("default", False)
        invoke("conflict", False, TAIL_PIPELINE="1")
        invoke("invalid", False, V08="2")
        invoke("rows", False, TAIL_PREPARE_ROWS="4096")
    print("PASS v0.8 defaults, separate controls, rollback and invalid settings")


if __name__ == "__main__":
    main()
