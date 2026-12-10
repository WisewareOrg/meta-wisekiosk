"""The Justfile's variables, read through `just` so a test never spells a path or name the Justfile derives."""

import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def evaluate(name: str) -> str:
    """Evaluate one Justfile variable of the repository root's Justfile.

    Args:
        name: the variable's name.

    Returns:
        Its value, as `just --evaluate` prints it, without the trailing newline; a path is relative to
        the repository root. `just` exiting non-zero raises `subprocess.CalledProcessError`, so a value that
        could not be read never reads as an empty or default one.
    """
    run = subprocess.run(
        ["just", "--justfile", str(ROOT / "Justfile"), "--evaluate", name],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return run.stdout.rstrip("\n")


def recipe_parameters(name: str) -> list[str]:
    """Read one recipe's parameter names, in the order the repository root's Justfile declares them.

    Args:
        name: the recipe's name.

    Returns:
        The parameter names. `just` exiting non-zero raises `subprocess.CalledProcessError` and no such recipe
        raises `KeyError`, so a recipe that could not be read never reads as one with no parameters.
    """
    run = subprocess.run(
        ["just", "--justfile", str(ROOT / "Justfile"), "--dump", "--dump-format", "json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return [parameter["name"] for parameter in json.loads(run.stdout)["recipes"][name]["parameters"]]
