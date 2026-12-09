"""`just kiosk-ota` installs a bundle it is given without building one, and builds as before when it is given none."""

import subprocess

import pytest
from repo_tree import ROOT


def dry_run(*arguments: str) -> str:
    """Print the commands `just kiosk-ota` would run, without running them.

    Args:
        *arguments: the recipe's arguments.

    Returns:
        The commands, which `just` prints to stderr.
    """
    run = subprocess.run(
        ["just", "--justfile", str(ROOT / "Justfile"), "--dry-run", "kiosk-ota", *arguments],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return run.stderr


def test_a_given_bundle_is_installed_without_a_build() -> None:
    """With a bundle, no `_fetch-bundle` (the recipe's only route to a build) runs; the install gets that file."""
    commands = dry_run("a-place", "/kept/any-name.raucb")

    assert "_fetch-bundle" not in commands
    assert "just kiosk-install a-place /kept/any-name.raucb" in commands


def test_without_a_bundle_the_recipe_fetches_one_first(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without a bundle the recipe is the by-hand path: the builder's bundle is fetched, then installed.

    Args:
        monkeypatch: puts `tests/` on the import path.
    """
    monkeypatch.syspath_prepend(str(ROOT / "tests"))
    import just_values

    commands = dry_run("a-place")

    fetched = just_values.evaluate("fetched-bundle-file")

    assert f"_fetch-bundle {fetched}" in commands
    assert f"just kiosk-install a-place {fetched}" in commands
