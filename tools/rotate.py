#!/usr/bin/env python3
"""Rotate the RAUC signing key: generate the new pair, build the two bundles, install them on one board.

  tools/rotate.py keygen <outdir> [common-name]
  OLD_KEYDIR=<dir> MACHINE=<machine> tools/rotate.py build <new-keydir>
  tools/rotate.py run <board> <new-keydir>

keygen   writes signing.key.pem and signing.cert.pem under <outdir>, refused if it already holds one.
         The CN is "WiseKiosk Signing Key <outdir's name without a leading kiosk->" unless given.
build    holds the builder's place `build`, builds in its tree, and writes
         build/rotation/new-signed.raucb (new keyring, signed by the new key) and
         build/rotation/transition.raucb (the same rootfs, signed by the old key held in OLD_KEYDIR);
         The kas file is kiosk-$MACHINE.yaml. It fails unless the built rootfs bakes the new cert.
run      installs the transition bundle on the board's inactive slot and reboots, then the new-signed
         bundle on the other slot and reboots. After each phase the board must be on the other slot
         and its keyring must be exactly the new certificate. <board> is the board's place; a device
         that already trusts the new key skips phase 1.

build and run validate their arguments, then run `bench exec`, which holds the place for the
whole step and runs the internal steps build-held and run-held there; `uv` must be on PATH. A run
stopped by a signal (INT, TERM) stops the install it started and releases the place, which can leave
the board mid-install; running `rotate run` again resumes.

Exit: 0 done; 2 bad usage; 1 any refusal or failure.
"""

import os
import re
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple

import toolkit
from toolkit import RefusalError

ROOT = Path(__file__).resolve().parent.parent
SSH = "tools/kiosk-ssh.sh"
USAGE = [
    "usage: rotate.py keygen <outdir> [common-name]",
    "       rotate.py build <new-keydir>   (OLD_KEYDIR and MACHINE set)",
    "       rotate.py run <board> <new-keydir>",
]
KEY = "signing.key.pem"
CERT = "signing.cert.pem"
REBOOT_WAIT_SECONDS = 300
POLL_SECONDS = 5
BOOTED_SLOT = re.compile(r"^RAUC_SYSTEM_BOOTED_BOOTNAME='(.*)'")
OVERRIDE = """\
header:
  version: 20
local_conf_header:
  zz-rauc-rotation: |
    AUTONOMOS_RAUC_KEY_DIR = "${{TOPDIR}}/rotation/keydir"
    AUTONOMOS_RAUC_KEY_FILE = "{key}"
    AUTONOMOS_RAUC_CERT_FILE = "{cert}"
    AUTONOMOS_RAUC_KEYRING_FILE = "signing.cert.pem"
"""


def usage() -> RefusalError:
    """Make the refusal that prints the usage.

    Returns:
        The refusal, exit status 2.
    """
    return RefusalError(USAGE, 2)


def fingerprint_of(path: Path) -> str:
    """Read the fingerprint of a certificate file.

    Args:
        path: The PEM file.

    Returns:
        The SHA-256 fingerprint.
    """
    return toolkit.fingerprint(path.read_bytes())


def keygen(args: Sequence[str]) -> int:
    """Generate the new signing pair into a directory that holds none.

    Args:
        args: The output directory and, optionally, the common name.

    Returns:
        The exit status.

    Raises:
        RefusalError: The arguments are wrong or the directory holds key material.
    """
    if not 1 <= len(args) <= 2:
        raise usage()
    outdir = Path(args[0])
    name = os.path.basename(os.path.normpath(args[0]))
    common_name = args[1] if len(args) == 2 and args[1] else f"WiseKiosk Signing Key {name.removeprefix('kiosk-')}"
    key, cert = outdir / KEY, outdir / CERT
    if key.exists() or cert.exists():
        raise RefusalError(
            [
                f"refusing to overwrite existing key material in {outdir}",
                f"  ({key} / {cert}) -- rotate into a fresh directory instead",
            ]
        )
    outdir.mkdir(parents=True, exist_ok=True)
    outdir.chmod(0o700)
    made = toolkit.run_tool(
        [
            *("openssl", "req", "-x509", "-newkey", "rsa:4096", "-nodes"),
            *("-keyout", key, "-out", cert, "-days", "3650", "-sha256"),
            *("-subj", f"/CN={common_name}/O=WiseKiosk/C=US"),
        ]
    )
    if made.returncode:
        raise RefusalError([], made.returncode)
    key.chmod(0o600)
    cert.chmod(0o644)
    print("generated RAUC signing pair:")
    print(f"  key  : {key}")
    print(f"  cert : {cert}")
    print(f"  CN   : {common_name}")
    print(f"  sha256 fingerprint: {fingerprint_of(cert)}")
    return 0


def write_override(path: Path, key: str, cert: str) -> None:
    """Write the kas file that bakes the new cert and signs with the named pair.

    The baked keyring is always the new cert. kas applies local_conf_header blocks in key order, so
    zz- sorts this one last.

    Args:
        path: The kas override file.
        key: The signing key's file name in the staged key directory.
        cert: The signing cert's file name in the staged key directory.
    """
    path.write_text(OVERRIDE.format(key=key, cert=cert))


def check_build_inputs(new_keydir: str) -> Path:
    """Refuse a build whose keys are missing or whose old and new key directory are one.

    Args:
        new_keydir: The directory holding the new key pair.

    Returns:
        The old key directory, resolved.

    Raises:
        RefusalError: A variable is unset, a key file is missing, or the directories are the same.
    """
    old_dir, machine = os.environ.get("OLD_KEYDIR", ""), os.environ.get("MACHINE", "")
    if not old_dir or not machine:
        raise RefusalError(["OLD_KEYDIR and MACHINE must be set -- run 'just rotate build <new-keydir>'"])
    for directory, name in ((new_keydir, KEY), (new_keydir, CERT)):
        if not Path(directory, name).is_file():
            raise RefusalError([f"no {name} in {directory}"])
    for name, kind in ((KEY, "key"), (CERT, "cert")):
        if not Path(old_dir, name).is_file():
            raise RefusalError([f"current fleet {kind} not found ({old_dir}/{name}) -- set OLD_KEYDIR"])
    real_new, real_old = os.path.realpath(new_keydir), os.path.realpath(old_dir)
    if real_new == real_old:
        raise RefusalError(
            [
                "refusing: new keydir and old keydir are the same directory",
                f"  both resolve to {real_new}",
                "a rotation needs a NEW key -- generate one with 'just rotate keygen <outdir>',",
                "then 'just rotate build <outdir>'.",
            ]
        )
    return Path(real_old)


def build(args: Sequence[str]) -> int:
    """Validate the arguments, then run the build on the builder's place.

    Args:
        args: The directory holding the new key pair.

    Returns:
        The exit status of the step run on the place.

    Raises:
        RefusalError: The arguments or the keys are wrong.
    """
    if len(args) != 1:
        raise usage()
    os.environ["OLD_KEYDIR"] = str(check_build_inputs(args[0]))
    return exec_held(
        ["build", "--", "tools/rotate.py", "build-held", os.path.realpath(args[0]), f"{os.getcwd()}/build/rotation"]
    )


def exec_held(place_and_command: Sequence[str]) -> int:
    """Run a command on `bench exec`, which holds a place for as long as it runs; a signal stops it too.

    Args:
        place_and_command: The place, `--`, and the command to run holding it.

    Returns:
        The exit status of `bench exec`.
    """
    with subprocess.Popen(["uv", "run", "--locked", "bench", "exec", *place_and_command]) as child:
        for signum in (signal.SIGINT, signal.SIGTERM):
            signal.signal(signum, terminate)
        try:
            return child.wait()
        finally:
            if child.poll() is None:
                child.terminate()


def build_bundle(kconfig: str, override: Path, link: Path, target: Path, label: str) -> None:
    """Build the update bundle with one override and keep it.

    Args:
        kconfig: The kas file.
        override: The kas override file naming the signing pair.
        link: Where the build leaves the bundle.
        target: Where the bundle is kept.
        label: The build's name in the failure message.

    Raises:
        RefusalError: The build failed or left no bundle.
    """
    built = subprocess.run(
        ["tools/kas-run.sh", "shell", f"{kconfig}:{override}", "-c", "bitbake update-bundle"], check=False
    )
    if built.returncode:
        raise RefusalError([], built.returncode)
    if not link.is_file():
        raise RefusalError([f"build {label} produced no bundle at {link}"])
    shutil.copyfile(link, target)


def build_held(args: Sequence[str]) -> int:
    """Build both bundles in the builder's tree and verify the baked keyring.

    The bundles reach the destination only once the baked keyring is verified.

    Args:
        args: The new key directory and the destination, both absolute, the destination being the caller's
            build/rotation.

    Returns:
        The exit status.

    Raises:
        RefusalError: A build failed, or the rootfs does not bake the new cert.
    """
    if len(args) != 2:
        raise usage()
    new_keydir, dest = Path(args[0]), Path(args[1])
    old_dir, machine = Path(os.environ["OLD_KEYDIR"]), os.environ["MACHINE"]
    deploy = Path(f"build/tmp-{machine}/deploy/images/{machine}")
    out, stage = Path("build/rotation"), Path("build/rotation/keydir")
    stage.mkdir(parents=True, exist_ok=True)
    stage.chmod(0o700)
    for source, name, mode in (
        (new_keydir / KEY, KEY, 0o600),
        (new_keydir / CERT, CERT, 0o644),
        (old_dir / KEY, "old.key.pem", 0o600),
        (old_dir / CERT, "old.cert.pem", 0o644),
    ):
        shutil.copyfile(source, stage / name)
        (stage / name).chmod(mode)
    builds = (
        ("A", "end-state bundle (new keyring, NEW-signed)", "endstate", (KEY, CERT), "new-signed"),
        (
            "B",
            "transition bundle (new keyring, OLD-signed)",
            "transition",
            ("old.key.pem", "old.cert.pem"),
            "transition",
        ),
    )
    for letter, description, name, pair, bundle in builds:
        print(f"== build {letter}: {description}")
        override = out / f"override-{name}.yaml"
        write_override(override, *pair)
        link = deploy / f"update-bundle-{machine}.raucb"
        build_bundle(f"kiosk-{machine}.yaml", override, link, out / f"{bundle}.raucb", letter)
    verify_baked_keyring(fingerprint_of(stage / CERT), deploy / f"core-image-base-{machine}.rootfs.ext4")
    dest.mkdir(parents=True, exist_ok=True)
    for bundle in ("new-signed.raucb", "transition.raucb"):
        shutil.copyfile(out / bundle, dest / bundle)
    print()
    print("built:")
    print(f"  {dest}/new-signed.raucb   (NEW-signed; the end state)")
    print(f"  {dest}/transition.raucb   (OLD-signed; install first on an old-key device)")
    print(f"next: just rotate run <board> {new_keydir}")
    return 0


def verify_baked_keyring(new_fp: str, rootfs: Path) -> None:
    """Refuse bundles whose rootfs does not bake the new cert.

    Args:
        new_fp: The new cert's fingerprint.
        rootfs: The built rootfs.ext4.

    Raises:
        RefusalError: debugfs or the rootfs is missing, or the baked keyring is not the new cert.
    """
    if shutil.which("debugfs") is None:
        raise RefusalError(["FAIL: debugfs missing -- cannot check the baked keyring"])
    if not rootfs.is_file():
        raise RefusalError([f"FAIL: no rootfs at {rootfs} -- cannot check the baked keyring"])
    baked_fp = toolkit.fingerprint(toolkit.baked_keyring(rootfs).stdout)
    if baked_fp != new_fp:
        raise RefusalError(
            [
                f"FAIL: rootfs keyring is {baked_fp or 'unreadable'}, expected new cert {new_fp}",
                "the key override did not apply -- do NOT deploy these bundles.",
            ]
        )
    print(f"verified: rootfs keyring == new cert ({baked_fp})")


def run(args: Sequence[str]) -> int:
    """Validate the arguments, then run the install on the board's place.

    Args:
        args: The board's place and the directory holding the new key pair.

    Returns:
        The exit status of the step run on the place.

    Raises:
        RefusalError: The arguments are wrong or an input is missing.
    """
    if len(args) != 2:
        raise usage()
    board, new_keydir = args
    bundles = f"{os.getcwd()}/build/rotation"
    if not Path(new_keydir, CERT).is_file():
        raise RefusalError([f"no {CERT} in {new_keydir}"])
    for name in ("transition.raucb", "new-signed.raucb"):
        if not Path(bundles, name).is_file():
            raise RefusalError([f"missing {bundles}/{name} -- run: just rotate build <new-keydir>"])
    return exec_held([board, "--", "tools/rotate.py", "run-held", board, os.path.realpath(new_keydir), bundles])


class Keyring(NamedTuple):
    """The keyring baked into a board's booted slot.

    Attributes:
        fingerprint: The first certificate's SHA-256 fingerprint.
        count: How many certificates it holds.
    """

    fingerprint: str
    count: int


class HeldRun:
    """The install run on one board, in the board's tree under its hold.

    Attributes:
        place: The board's place.
        child: The install in progress, if one is.
    """

    place: str
    child: subprocess.Popen[bytes] | None

    def __init__(self, place: str, new_keydir: Path, bundles: Path) -> None:
        """Name the board, the new key directory and the bundles.

        Args:
            place: The board's place.
            new_keydir: The directory holding the new key pair, absolute.
            bundles: The directory holding the two bundles, absolute.
        """
        self.place = place
        self.new_keydir = new_keydir
        self.bundles = bundles
        self.child: subprocess.Popen[bytes] | None = None

    def ssh(
        self, command: str, *, stdout: int = subprocess.PIPE, stderr: int | None = None
    ) -> subprocess.CompletedProcess[str]:
        """Run a command on the board.

        Args:
            command: The command line the board's shell runs.
            stdout: Where the command's standard output goes: a pipe it is read from, or `subprocess.DEVNULL`.
            stderr: Where its error stream goes: this process's own, or `subprocess.DEVNULL`.

        Returns:
            The finished command.
        """
        return subprocess.run(
            [SSH, self.place, command], stdout=stdout, stderr=stderr, text=True, errors="replace", check=False
        )

    def keyring(self) -> Keyring:
        """Read the keyring baked into the booted slot.

        Returns:
            The first certificate's fingerprint and the certificate count.

        Raises:
            RefusalError: The board cannot be read.
        """
        done = self.ssh("cat /etc/rauc/keyring.pem")
        if done.returncode:
            raise RefusalError([], 1)
        pem = done.stdout.rstrip("\n")
        count = sum("BEGIN CERTIFICATE" in line for line in pem.split("\n"))
        return Keyring(toolkit.fingerprint(f"{pem}\n".encode()), count)

    def boot_slot(self) -> str:
        """Name the slot the board booted.

        Returns:
            The booted slot's name, empty when it could not be read.
        """
        shown = self.ssh("rauc status --output-format=shell").stdout
        found = [m[1] + line[m.end() :] for line in shown.split("\n") if (m := BOOTED_SLOT.match(line))]
        return "\n".join(found)

    def pin_clock(self) -> None:
        """Set the board's clock to this host's.

        Raises:
            RefusalError: The board refused.
        """
        now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")
        done = self.ssh(f"date -u -s '{now}'", stdout=subprocess.DEVNULL)
        if done.returncode:
            raise RefusalError([], done.returncode)

    def boot_id(self) -> str:
        """Read the board's boot id.

        Returns:
            The boot id, empty when the board does not answer.
        """
        done = self.ssh("cat /proc/sys/kernel/random/boot_id", stderr=subprocess.DEVNULL)
        return "" if done.returncode else done.stdout.rstrip("\n")

    def reboot_and_wait(self) -> None:
        """Reboot the board and wait for another boot.

        Raises:
            RefusalError: The board did not come back in time.
        """
        before = self.boot_id()
        started = int(time.time())
        self.ssh("systemctl reboot", stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        while True:
            now = self.boot_id()
            if now and now != before:
                break
            if int(time.time()) - started > REBOOT_WAIT_SECONDS:
                raise RefusalError([f"!! {self.place} did not come back in {REBOOT_WAIT_SECONDS}s"])
            time.sleep(POLL_SECONDS)
        print(f"back after {int(time.time()) - started}s")

    def install_bundle(self, bundle: Path) -> None:
        """Install a bundle on the board's inactive slot, in the background so an interrupt can stop it.

        Args:
            bundle: The bundle.

        Raises:
            RefusalError: The install failed.
        """
        self.child = subprocess.Popen(
            ["tools/kiosk-install.py", self.place, bundle], stdin=subprocess.DEVNULL, process_group=0
        )
        code = self.child.wait()
        self.child = None
        if code:
            raise RefusalError([], code)

    def require_new_keyring(self, new_fp: str) -> None:
        """Refuse a board whose keyring is not exactly the new certificate.

        Args:
            new_fp: The new certificate's fingerprint.

        Raises:
            RefusalError: The keyring holds another certificate or more than one.
        """
        keyring = self.keyring()
        if keyring.fingerprint != new_fp or keyring.count != 1:
            raise RefusalError(
                [
                    f"!! the keyring on {self.place} is {keyring.fingerprint} with {keyring.count} certificate(s); "
                    f"want exactly {new_fp}.",
                    f"!! recover with: just kiosk-rollback {self.place}, then {SSH} {self.place} 'systemctl reboot'",
                ]
            )

    def stop_install(self) -> None:
        """Stop the install in progress, if there is one."""
        if self.child is not None:
            self.child.terminate()
            self.child.wait()

    def phase_one(self, new_fp: str, booted: str) -> None:
        """Install the transition bundle and require the board on the other slot trusting the new key.

        Args:
            new_fp: The new certificate's fingerprint.
            booted: The slot the board booted before.

        Raises:
            RefusalError: The transition slot did not boot.
        """
        print("=== phase 1: transition bundle (new keyring, OLD-signed) -> inactive slot")
        self.pin_clock()
        self.install_bundle(self.bundles / "transition.raucb")
        self.reboot_and_wait()
        slot = self.boot_slot()
        if not slot or slot == booted:
            raise RefusalError(
                [
                    f"!! transition slot did not boot: device is back on slot {booted or '?'} (still trusts the old key).",
                    "!! U-Boot rolled back on its own; the device is safe and bootable. Investigate the",
                    "!! transition bundle -- do NOT force the failed slot.",
                ]
            )
        self.require_new_keyring(new_fp)
        print(f"phase 1 OK: slot {booted or '?'} -> {slot}, device now trusts the new key ({new_fp})")

    def phase_two(self, new_fp: str) -> None:
        """Install the end-state bundle and require the board on the other slot trusting the new key.

        Args:
            new_fp: The new certificate's fingerprint.

        Raises:
            RefusalError: The end-state slot did not boot.
        """
        print("=== phase 2: end-state bundle (new keyring, NEW-signed) -> the other slot")
        before = self.boot_slot()
        self.pin_clock()
        self.install_bundle(self.bundles / "new-signed.raucb")
        self.reboot_and_wait()
        slot = self.boot_slot()
        if not slot or slot == before:
            raise RefusalError(
                [
                    f"!! end-state slot did not boot: device rolled back to slot {before or '?'} (trusts the new key).",
                    "!! the device is safe, but the SECOND slot was never confirmed on the new key -- do NOT",
                    "!! retire the old key yet. Investigate the end-state bundle and re-run 'just rotate run'.",
                ]
            )
        self.require_new_keyring(new_fp)
        print(f"rotation complete on {self.place}: booted slot {slot}, both slots trust the new key ({new_fp})")
        print("the old key is now retired on this device.")

    def run(self) -> int:
        """Install both bundles, checking the board after each.

        Returns:
            The exit status.

        Raises:
            RefusalError: The board is unreachable or a phase failed.
        """
        new_fp = fingerprint_of(self.new_keydir / CERT)
        if self.ssh("true", stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
            raise RefusalError([f"cannot reach {self.place} through {SSH}"])
        current = self.keyring().fingerprint
        booted = self.boot_slot()
        print(f"device {self.place}: booted slot {booted or '?'}, trusts {current}")
        print(f"target new fp    : {new_fp}")
        if current == new_fp:
            self.require_new_keyring(new_fp)
            print("device already trusts the new key on the booted slot; skipping phase 1")
        else:
            self.phase_one(new_fp, booted)
        self.phase_two(new_fp)
        return 0


def terminate(signum: int, _frame: object) -> None:
    """Turn a termination signal into an exit, so the install in progress is stopped.

    Args:
        signum: The signal.
        _frame: The interrupted frame, unused.

    Raises:
        SystemExit: Always, with the conventional status for the signal.
    """
    raise SystemExit(128 + signum)


def run_held(args: Sequence[str]) -> int:
    """Install both bundles on the board, in the board's tree under its hold.

    Args:
        args: The board's place, the new key directory and the bundle directory, the paths absolute.

    Returns:
        The exit status.

    Raises:
        RefusalError: The arguments are wrong, or the run refused.
    """
    if len(args) != 3:
        raise usage()
    held = HeldRun(args[0], Path(args[1]), Path(args[2]))
    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, terminate)
    try:
        return held.run()
    finally:
        held.stop_install()


def main(argv: Sequence[str]) -> int:
    """Run one step of the rotation from the repository root.

    Args:
        argv: The step and its arguments.

    Returns:
        The exit status: 0 done, 2 bad usage, 1 any refusal or failure.
    """
    steps = {"keygen": keygen, "build": build, "build-held": build_held, "run": run, "run-held": run_held}
    os.chdir(ROOT)
    try:
        if not argv or argv[0] not in steps:
            raise usage()
        return steps[argv[0]](argv[1:])
    except RefusalError as refusal:
        return refusal.emit()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
