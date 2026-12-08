"""`bench.toml` names the bundle the bench keeps, as the Justfile's `kiosk-bundle-file` says it for each machine."""

import tomllib

import pytest
from repo_tree import ROOT


def machines() -> list[str]:
    """The machines the repository has a kas file for.

    Returns:
        Each `<machine>` of a `kiosk-<machine>.yaml` at the repository root.
    """
    return sorted(path.name.removeprefix("kiosk-").removesuffix(".yaml") for path in ROOT.glob("kiosk-*.yaml"))


def test_there_are_machines_to_check() -> None:
    """An empty machine list would let the per-machine check below pass having judged nothing."""
    assert machines()


@pytest.mark.parametrize("machine", machines())
def test_the_named_image_file_is_the_bundle_the_justfile_names(machine: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """The entry in `[image] files`, with `{machine}` substituted, is the Justfile's `kiosk-bundle-file`.

    Args:
        machine: the machine whose kas file exists.
        monkeypatch: points the Justfile at the machine and puts `tests/` on the import path.
    """
    monkeypatch.syspath_prepend(str(ROOT / "tests"))
    import just_values

    monkeypatch.setenv("BENCH_MACHINE", machine)
    files = tomllib.loads((ROOT / "bench.toml").read_text())["image"]["files"]

    assert [entry.replace("{machine}", machine) for entry in files] == [just_values.evaluate("kiosk-bundle-file")]
