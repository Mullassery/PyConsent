import subprocess
import sys
from pathlib import Path

from pyconsent.conformance import load_vectors, run_vectors

ROOT = Path(__file__).resolve().parents[1]


def test_reference_evaluator_passes_every_vector():
    assert run_vectors() == []
    assert len(load_vectors()["cases"]) >= 30


def test_vectors_file_is_generated_from_source():
    result = subprocess.run(
        [sys.executable, str(ROOT / "tools/gen_vectors.py"), "--check"], check=False
    )
    assert result.returncode == 0, "run tools/gen_vectors.py to regenerate the vectors"
