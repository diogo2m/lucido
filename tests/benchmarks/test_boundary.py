from __future__ import annotations

import subprocess
import sys


def test_core_does_not_import_the_benchmark_package():
    """The framework boundary is real: importing lucido must not import simulation/."""
    code = (
        "import sys; import lucido; "
        "assert 'simulation' not in sys.modules, sorted(sys.modules)"
    )
    subprocess.run([sys.executable, "-c", code], check=True)


def test_examples_do_not_import_the_benchmark_package():
    code = (
        "import sys; import lucido_examples; "
        "assert 'simulation' not in sys.modules, sorted(sys.modules)"
    )
    subprocess.run([sys.executable, "-c", code], check=True)
