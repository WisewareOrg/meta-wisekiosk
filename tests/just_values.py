"""The Justfile's variables, read through `just` so a test never spells a path or name the Justfile derives."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def evaluate(name: str) -> str:
    """Evaluate one Justfile variable of the repository root's Justfile.

    Args:
        name: the variable's name.

    Returns:
        Its value, as `just --evaluate` prints it, without the trailing newline; a path is relative to
        the repository root. `just` exiting non-zero
        raises `subprocess.CalledProcessError`, so a value that could not be read never reads as an empty
        or default one.
    """
    run = subprocess.run(
        ["just", "--justfile", str(ROOT / "Justfile"), "--evaluate", name],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return run.stdout.rstrip("\n")
