"""`just kiosk-install` installs the bundle it is given, and refuses to run without one."""

import subprocess

from repo_tree import ROOT


def dry_run(*arguments: str) -> subprocess.CompletedProcess[str]:
    """Print the commands `just kiosk-install` would run, without running them.

    Args:
        *arguments: the recipe's arguments.

    Returns:
        The finished `just`, whose stderr holds the commands.
    """
    return subprocess.run(
        ["just", "--justfile", str(ROOT / "Justfile"), "--dry-run", "kiosk-install", *arguments],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def test_a_given_bundle_is_installed_as_it_is() -> None:
    """The install tool gets the board and the given file, and no bundle is made for it."""
    run = dry_run("a-place", "/kept/any-name.raucb")

    assert run.returncode == 0
    assert "kiosk-install.sh a-place /kept/any-name.raucb" in run.stderr


def test_without_a_bundle_the_recipe_fails() -> None:
    """A missing bundle is an error, never a default one."""
    run = dry_run("a-place")

    assert run.returncode != 0
    assert "recipe `kiosk-install` got 1 positional argument but takes 2" in run.stderr
