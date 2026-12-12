"""The diagnostics bank refuses a session handed a build, before any board contact."""

import subprocess
import sys

from repo_tree import ROOT


def collect_only(*args: str) -> subprocess.CompletedProcess[str]:
    """Collect the given pytest arguments in a fresh interpreter, running nothing.

    Collection is enough: the refusal fires once collection ends, before any fixture.

    Args:
        *args: the pytest arguments, as a runner would pass them.

    Returns:
        The finished process, with its output as text.
    """
    return subprocess.run(  # noqa: S603
        [sys.executable, "-m", "pytest", "--collect-only", "-q", *args],
        cwd=ROOT,
        text=True,
        capture_output=True,
        timeout=120,
        check=False,
    )


def test_a_built_session_is_refused() -> None:
    """A session given `--bench-candidate` that names the bank exits 4 and points at `just kiosk-diagnose`."""
    arguments = ["tests/target_suite", "tests/diagnostics", "--bench-candidate", "x"]

    result = collect_only(*arguments)

    output = result.stdout + result.stderr
    assert result.returncode == 4, f"collection exited {result.returncode}, expected 4:\n{output}"
    assert "just kiosk-diagnose" in output, f"the refusal does not name `just kiosk-diagnose`:\n{output}"


def test_a_session_without_a_build_is_not_refused() -> None:
    """The bank run `kiosk-diagnose` makes, with no build, collects."""
    result = collect_only("tests/diagnostics")

    assert result.returncode == 0, f"collection exited {result.returncode}, expected 0:\n{result.stdout}{result.stderr}"
