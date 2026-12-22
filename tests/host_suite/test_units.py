"""Host suite: every unit this layer ships verifies and is enabled the way systemd reads it.

systemd-analyze verify and systemctl is-enabled read the unpacked rootfs directly.
--recursive-errors=no is load-bearing: without it, verify fails a unit over a
generator-produced dependency (data.mount, from /etc/fstab) that a static extracted tree
never has, even though the named unit itself is fine.
"""

import glob
import shutil
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path

import just_values

ROOT = Path(__file__).resolve().parent.parent.parent


def recipe_units() -> dict[str, list[str]]:
    """Map each service, timer or path file this layer's recipes ship to the `.bb` files of its recipe directory.

    Returns:
        Unit basename to `.bb` file names; empty for a directory with only `.bbappend` files.
    """
    layer = ROOT / "meta-wisekiosk"
    units = {}
    for pattern in ("*.service", "*.timer", "*.path"):
        for match in glob.glob(str(layer / "recipes-*" / "**" / pattern), recursive=True):
            category, recipe = Path(match).relative_to(layer).parts[:2]
            units[Path(match).name] = [bb.name for bb in (layer / category / recipe).glob("*.bb")]
    return units


def expected_units(units: Mapping[str, Sequence[str]], manifest: str) -> set[str]:
    """Pick the units the built image must hold.

    A unit is exempt only when its recipe directory has `.bb` files and none of their recipe names is a
    package in the manifest; a directory with only `.bbappend` files is always expected.

    Args:
        units: unit basename to the `.bb` file names of its recipe directory.
        manifest: the build's `.rootfs.manifest`, one `<package> <arch> <version>` per line.

    Returns:
        The expected unit basenames.
    """
    installed = {line.split()[0] for line in manifest.splitlines() if line.strip()}
    return {
        unit
        for unit, recipes in units.items()
        if not recipes or any(recipe.split("_")[0].removesuffix(".bb") in installed for recipe in recipes)
    }


def test_units_verify_and_are_enabled(rootfs: Path) -> None:
    """Every unit the built image installs passes `systemd-analyze verify` and reports enabled or static.

    Args:
        rootfs: the unpacked root filesystem of the built image.
    """
    for tool in ("systemd-analyze", "systemctl"):
        assert shutil.which(tool) is not None, f"{tool} is not on PATH"

    manifest = Path(just_values.evaluate("rootfs-manifest")).read_text()
    assert "kiosk-session " in manifest, "the manifest does not list kiosk-session; it is not this image's manifest"
    unit_names = sorted(expected_units(recipe_units(), manifest))
    assert unit_names, "no expected units found -- the glob in recipe_units() is broken"

    failures = []
    for unit in unit_names:
        verify = subprocess.run(
            ["systemd-analyze", "verify", f"--root={rootfs}", "--recursive-errors=no", unit],
            capture_output=True,
            text=True,
            check=False,
        )
        if verify.returncode != 0:
            failures.append(f"{unit}: verify exited {verify.returncode}: {verify.stdout}{verify.stderr}")
            continue

        enabled = subprocess.run(
            ["systemctl", f"--root={rootfs}", "is-enabled", unit],
            capture_output=True,
            text=True,
            check=False,
        )
        # A unit with no [Install] reports "static", not "enabled" -- both pass. Known
        # limit: is-enabled matches the .wants/.requires entry by name, never its target.
        state = enabled.stdout.strip()
        if state not in ("enabled", "static"):
            failures.append(f"{unit}: is-enabled reported {state!r} (rc {enabled.returncode})")

    assert failures == [], "\n".join(failures)


def test_the_wifi_reload_decides_before_good_marking(rootfs: Path) -> None:
    """kiosk-wifi-reload.service is ordered before boot-complete.target, so good-marking waits for its decision.

    The ordering is the kiosk-netcheck README's convention: the slot rule never reads a counter that good-marking
    in the same boot has reset. The unit and every drop-in are read as systemd reads them, an empty `Before=`
    clearing the list.

    Args:
        rootfs: the unpacked root filesystem of the built image.
    """
    config = subprocess.run(
        ["systemd-analyze", f"--root={rootfs}", "cat-config", "systemd/system/kiosk-wifi-reload.service"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    section, before = "", []
    for line in (raw.strip() for raw in config.splitlines()):
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("["):
            section = line
        elif section == "[Unit]" and line.partition("=")[0].strip() == "Before":
            names = line.partition("=")[2].split()
            before = [*before, *names] if names else []

    assert "boot-complete.target" in before, f"kiosk-wifi-reload.service is ordered before {before} only:\n{config}"


MANIFEST_OTHER = "unrelated-a armv6 1.0\nunrelated-b armv6 2.0\n"


def test_units_whose_recipe_package_is_in_the_manifest_are_expected() -> None:
    """A unit whose recipe's package is installed must be in the rootfs, whichever way its recipe file is named."""
    units = {"a.service": ["foo_1.0.bb"], "b.service": ["bar_git.bb"], "c.timer": ["baz.bb"]}
    manifest = "foo armv6 1.0\nbar armv6 git\nbaz armv6 r0\n"

    assert expected_units(units, manifest) == {"a.service", "b.service", "c.timer"}


def test_units_whose_recipe_package_is_not_in_the_manifest_are_exempt() -> None:
    """A unit whose recipe package this image does not install is not checked, whatever its recipe file name."""
    units = {"a.service": ["foo_1.0.bb"], "b.service": ["bar_git.bb"], "c.timer": ["baz.bb"]}

    assert expected_units(units, MANIFEST_OTHER) == set()


def test_units_of_a_bbappend_only_directory_are_always_expected() -> None:
    """A directory with no `.bb` file has no package to find absent, so its unit is expected."""
    assert expected_units({"w.service": []}, MANIFEST_OTHER) == {"w.service"}
