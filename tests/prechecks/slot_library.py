"""The shipped slot library, `kiosk-slots.sh`, under a scratch board root with `rauc` mocked."""

import re
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple

from repo_tree import ROOT
from shipped_script import rewrite

LIBRARY = ROOT / "meta-wisekiosk/recipes-core/kiosk-netcheck/files/kiosk-slots.sh"
INSTALLED_AT = "/usr/lib/kiosk-netcheck/kiosk-slots.sh"
BOARD_PATHS = re.compile(r"(?<![\w./-])(?:/data/kiosk-netcheck|/proc/mounts)")


class Slot(NamedTuple):
    """One slot as `rauc status --detailed --output-format=shell` reports it; `None` omits the field.

    Attributes:
        bootname: `RAUC_SLOT_BOOTNAME_<n>`.
        state: `RAUC_SLOT_STATE_<n>`, `booted` or `inactive`.
        status: `RAUC_SLOT_BOOT_STATUS_<n>`, `good` or `bad`.
        hash: `RAUC_SLOT_STATUS_BUNDLE_HASH_<n>`.
    """

    bootname: str
    state: str
    status: str | None
    hash: str | None


DEFAULT_SLOTS = (Slot("A", "booted", "good", "hA"), Slot("B", "inactive", "good", "hB"))
BOOTED_BAD = (Slot("A", "booted", "bad", "hA"), Slot("B", "inactive", "good", "hB"))
BOOTED_STATUS_UNKNOWN = (Slot("A", "booted", None, "hA"), Slot("B", "inactive", "good", "hB"))
BOTH_BAD = (Slot("A", "booted", "bad", "hA"), Slot("B", "inactive", "bad", "hB"))


class SlotLibrary:
    """The library at its installed path under `root`, with `/data/kiosk-netcheck` there too.

    `bin` holds the mocked commands, `rauc` among them, and is first on `env`'s `PATH`; `proof_dir` is the
    library's `/data/kiosk-netcheck` under `root`; `left` is what the library's rewrite missed, which each
    fixture asserts empty.
    """

    def __init__(self, root: Path) -> None:
        """Place the library and the `rauc` mock, answering with the default slots.

        Args:
            root: the scratch board root.
        """
        self.root = root
        self.bin = root / "bin"
        self.proof_dir = root / "data/kiosk-netcheck"
        self.env = {"PATH": f"{self.bin}:/usr/bin:/bin", "LC_ALL": "C"}
        self._count = self.proof_dir / "wifi-restarts"
        self.library, self.left = rewrite(LIBRARY, INSTALLED_AT, root, BOARD_PATHS, tools=("rauc",))
        self._status = root / "rauc-status"
        self._fails = root / "rauc-fails"
        self.bin.mkdir()
        rauc = self.bin / "rauc"
        rauc.write_text(f'#!/bin/sh\ncat "{self._status}"\n[ -e "{self._fails}" ] && exit 1\nexit 0\n')
        rauc.chmod(0o755)
        self.write_status(DEFAULT_SLOTS)

    def write_status(self, slots: Sequence[Slot] | None) -> None:
        """Set what `rauc status` prints, in RAUC's own quoting.

        Args:
            slots: the slots, numbered from 1 in order; `None` prints the default slots and exits 1.
        """
        self._fails.unlink(missing_ok=True)
        if slots is None:
            self._fails.touch()
            slots = DEFAULT_SLOTS
        lines = [f"RAUC_SLOTS='{' '.join(str(n) for n in range(1, len(slots) + 1))}'"]
        for n, slot in enumerate(slots, start=1):
            fields = {
                "STATE": slot.state,
                "BOOTNAME": slot.bootname,
                "BOOT_STATUS": slot.status,
                "STATUS_BUNDLE_HASH": slot.hash,
            }
            lines += [f"RAUC_SLOT_{name}_{n}='{value}'" for name, value in fields.items() if value is not None]
        self._status.write_text("\n".join(lines) + "\n")

    def prove(self, bootname: str, bundle_hash: str) -> None:
        """Write the proof that a slot's image reached the network, as kiosk-netcheck writes it.

        Args:
            bootname: the slot.
            bundle_hash: the hash the proof holds.
        """
        self.proof_dir.mkdir(parents=True, exist_ok=True)
        (self.proof_dir / f"reached.{bootname}").write_text(f"{bundle_hash}\n")

    def mount_data(self, mounted: bool) -> None:
        """Write `/proc/mounts` with `/data` mounted or not.

        Args:
            mounted: whether `/data` is in it.
        """
        mounts = self.root / "proc/mounts"
        mounts.parent.mkdir(parents=True, exist_ok=True)
        mounts.write_text(f"/dev/mmcblk0p4 {self.root}/data ext4 rw 0 0\n" if mounted else "/dev/root / ext4 rw 0 0\n")

    def set_count(self, value: int | str | None) -> None:
        """Arrange the recovery-restart count on /data.

        Args:
            value: a number to hold; `""` for an empty file; `None` for no file; `"unreadable"` makes the
                count's path a directory; `"unwritable"` makes `/data/kiosk-netcheck` a regular file.
        """
        if value is None:
            return
        if value == "unwritable":
            self.proof_dir.parent.mkdir(parents=True, exist_ok=True)
            self.proof_dir.write_text("")
            return
        self.proof_dir.mkdir(parents=True, exist_ok=True)
        if value == "unreadable":
            self._count.mkdir()
        else:
            self._count.write_text(f"{value}\n" if value != "" else "")

    def count(self) -> str | None:
        """Read the recovery-restart count on /data.

        Returns:
            Its text stripped; `None` for no file; `"unreadable"` for a path that is not a regular file.
        """
        if not self._count.exists():
            return None
        if not self._count.is_file():
            return "unreadable"
        return self._count.read_text().strip()

    def source(self, snippet: str) -> list[str]:
        """Run a shell snippet with the library sourced.

        Args:
            snippet: the commands to run after sourcing it.

        Returns:
            The snippet's output lines.

        Raises:
            RuntimeError: the shell could not find a command the snippet runs, so a non-zero status it
                returned is no answer.
        """
        run = subprocess.run(
            ["sh", "-c", f'. "{self.library}"\n{snippet}'], env=self.env, check=True, capture_output=True, text=True
        )
        # dash reports `sh: 1: <name>: not found`, bash run as sh `sh: line 1: <name>: command not found`
        not_found = (": not found", ": command not found")
        missing = [line.split(": ")[-2] for line in run.stderr.splitlines() if line.endswith(not_found)]
        if missing:
            raise RuntimeError(f"the shell found no command {missing}")
        return run.stdout.splitlines()
