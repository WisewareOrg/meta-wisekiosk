"""`just kiosk-ota` installs a bundle it is given without building one, and builds as before when it is given none."""

import subprocess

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
    """With a bundle, no `_fetch-bundle` runs and no `bitbake` is reached; the install gets that file."""
    commands = dry_run("a-place", "/kept/any-name.raucb")

    assert "_fetch-bundle" not in commands
    assert "bitbake" not in commands
    assert "kiosk-install.sh a-place /kept/any-name.raucb" in commands


def test_without_a_bundle_the_recipe_fetches_one_first() -> None:
    """Without a bundle the recipe is the by-hand path: the builder's bundle is fetched, then installed."""
    commands = dry_run("a-place")

    assert "_fetch-bundle" in commands
    assert "kiosk-install.sh a-place" in commands
