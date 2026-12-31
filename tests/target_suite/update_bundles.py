#!/usr/bin/env python3
"""Build the bundles the image-update tests offer, under `tools/kas-run.sh shell`.

The image is merged-usr: /sbin, /bin and /lib are symlinks, so paths here are the /usr ones.

Each is a copy of the candidate's bundle with its rootfs edited, an install-check hook that
refuses without this run's nonce, and the operator's signature.

Usage: update_bundles.py <run-dir> <nonce> <stamp> <inspector-env> <candidate>
  run-dir   receives new-build.raucb, cannot-start.raucb, no-kernel.raucb, no-network.raucb and
            candidate.hash
  nonce     the content /tmp/kiosk-update-nonce must hold on the board for the hook to accept
  stamp     the value the new-build bundle's page carries in its kiosk-test-stamp meta tag
  inspector-env the VARIABLE=value that turns the browser's remote inspector on
  candidate the candidate's bundle, the one the board was installed with, a copy inside run-dir

It runs where `bitbake` is on the path, under `tools/kas-run.sh shell`, on that environment's Python 3 and its
standard library alone.
"""

import os
import posixpath
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import NamedTuple

NAME = "update_bundles.py"
USAGE = f"usage: {NAME} <run-dir> <nonce> <stamp> <inspector-env> <candidate>"
KINDS = ("new-build", "cannot-start", "no-kernel", "no-network")
KERNEL_NAMES = ("Image", "uImage")
DEBUGFS_QUIET_OUTPUT = re.compile(r"^(debugfs [0-9.]+ \(|debugfs: |Allocated inode: [0-9]+$|$)")
PAGE = "/srv/kiosk/index.html"
DROP_IN_DIR = "/etc/systemd/system/kiosk.service.d"
FIRMWARE_DIR = "/usr/lib/firmware/brcm"

HOOK_TEMPLATE = """\
#!/bin/sh
if [ "$1" = install-check ]; then
    if [ "$RAUC_MF_COMPATIBLE" != "$RAUC_SYSTEM_COMPATIBLE" ]; then
        echo "test bundle: compatible mismatch" >&2
        exit 10
    fi
    if [ "$(cat /tmp/kiosk-update-nonce 2> /dev/null)" != "{nonce}" ]; then
        echo "test bundle: no run nonce" >&2
        exit 10
    fi
    exit 0
fi
"""


class BundleError(Exception):
    """The run ends here with an exit status, after printing a message to standard error if it has one.

    Attributes:
        status: the exit status.
        message: what is printed to standard error first; empty prints nothing.
    """

    status: int
    message: str

    def __init__(self, status: int, message: str = "") -> None:
        """Hold the exit status and the message.

        Args:
            status: the exit status.
            message: what is printed to standard error first.
        """
        super().__init__(message)
        self.status = status
        self.message = message


def refuse(message: str) -> BundleError:
    """Make the failure that ends the run with exit status 1 and a message under this tool's name.

    Args:
        message: what follows the name.

    Returns:
        The failure, to raise.
    """
    return BundleError(1, f"{NAME}: {message}")


def run(*command: str) -> None:
    """Run a command with this process's own streams.

    Args:
        *command: the command and its arguments.

    Raises:
        BundleError: the command failed; its own status ends the run.
    """
    status = subprocess.run(command, check=False).returncode
    if status != 0:
        raise BundleError(status)


def run_to_file(path: Path, *command: str) -> None:
    """Run a command with its standard output written to a file.

    Args:
        path: the file.
        *command: the command and its arguments.

    Raises:
        BundleError: the command failed; its own status ends the run.
    """
    with path.open("wb") as sink:
        status = subprocess.run(command, stdout=sink, check=False).returncode
    if status != 0:
        raise BundleError(status)


def bb_var(name: str, env_file: Path) -> str:
    """Read a variable from the output of `bitbake -e`.

    Args:
        name: the variable.
        env_file: the output.

    Returns:
        What the variable's `NAME="value"` line holds; empty if it has none.
    """
    pattern = re.compile(f'{re.escape(name)}="(.*)"')
    lines = env_file.read_text(errors="replace").split("\n")
    return "\n".join(m[1] for line in lines if (m := pattern.fullmatch(line)))


def required(name: str, value: str) -> str:
    """Require a value that is not empty.

    Args:
        name: what the value is, for the message.
        value: the value.

    Returns:
        The value.

    Raises:
        BundleError: the value is empty.
    """
    if not value:
        raise BundleError(1, f"{name}: parameter null or not set")
    return value


def manifest_value(manifest: Path, section: str, key: str) -> str:
    """Read the first value of a key within a section of a RAUC manifest.

    Args:
        manifest: the manifest.
        section: the section's name, without brackets.
        key: the key.

    Returns:
        The value; empty when absent.
    """
    in_section = False
    for line in manifest.read_text(errors="replace").split("\n"):
        if line.startswith("["):
            in_section = line == f"[{section}]"
        elif in_section and line.startswith(f"{key}="):
            return line[len(key) + 1 :]
    return ""


def debugfs(image: Path, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    """Run debugfs on an image with its standard error left out of the output it gives.

    Args:
        image: the ext4 image.
        *args: debugfs's options before the image.
        stdin: what it reads, if anything.

    Returns:
        The finished process; its standard output is what it wrote.
    """
    return subprocess.run(
        ["debugfs", *args, str(image)],
        input=stdin,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        errors="replace",
        check=False,
    )


def debugfs_output(image: Path, request: str) -> str:
    """Run one debugfs request and give what it wrote.

    Args:
        image: the ext4 image.
        request: the request.

    Returns:
        Its standard output.

    Raises:
        BundleError: debugfs failed; its own status ends the run.
    """
    done = debugfs(image, "-R", request)
    if done.returncode != 0:
        raise BundleError(done.returncode)
    return done.stdout


def dump(image: Path, path: str, target: Path) -> None:
    """Copy a file out of an image.

    Args:
        image: the ext4 image.
        path: the file's path in the image.
        target: where the copy goes.
    """
    debugfs_output(image, f"dump {path} {target}")


def dir_names(image: Path, directory: str) -> list[str]:
    """List the names in a directory of an image.

    `ls -p` prints each entry as `/inode/mode/uid/gid/name/size/`, so the name is the sixth field.

    Args:
        image: the ext4 image.
        directory: the directory's path in the image.

    Returns:
        The names.
    """
    parts = (line.split("/") for line in debugfs_output(image, f"ls -p {directory}").split("\n"))
    return [fields[5] for fields in parts if len(fields) > 5]


def exists(image: Path, path: str) -> bool:
    """Say whether a path exists in an image.

    Args:
        image: the ext4 image.
        path: the path in the image.

    Returns:
        Whether it does.
    """
    return posixpath.basename(path) in dir_names(image, posixpath.dirname(path))


def stat_field(fields: str, name: str, digits: str) -> str:
    """Read a field from the output of debugfs's `stat`.

    Args:
        fields: the output.
        name: the field's name, before its colon.
        digits: the characters the value is made of, as a regular expression class.

    Returns:
        The value on the first line that holds the field; empty if none does.
    """
    pattern = re.compile(f".*{name}: *({digits}*).*")
    return next((m[1] for line in fields.split("\n") if (m := pattern.fullmatch(line))), "")


def inode_fields(image: Path, path: str) -> tuple[str, str, str]:
    """Read the owner and permission bits of a path in an image.

    Args:
        image: the ext4 image.
        path: the path in the image.

    Returns:
        Its uid, gid and mode, each as debugfs prints it; empty if it printed none.
    """
    fields = debugfs_output(image, f"stat {path}")
    return (
        stat_field(fields, "User", "[0-9]"),
        stat_field(fields, "Group", "[0-9]"),
        stat_field(fields, "Mode", "[0-7]"),
    )


def require_inode(image: Path, path: str, uid: str, gid: str, mode: str) -> None:
    """Require that a path in an image has the given owner and permission bits.

    Args:
        image: the ext4 image.
        path: the path in the image.
        uid: the uid it must have.
        gid: the gid it must have.
        mode: the permission bits it must have, in octal.

    Raises:
        BundleError: it has others.
    """
    found_uid, found_gid, found_mode = inode_fields(image, path)
    if found_uid != uid or found_gid != gid or int(found_mode or "0", 8) != int(mode, 8):
        raise refuse(f"{path} is {found_uid}:{found_gid} {found_mode}, not {uid}:{gid} {mode}")


def require_gone(image: Path, path: str) -> None:
    """Require that a path is gone from an image.

    Args:
        image: the ext4 image.
        path: the path in the image.

    Raises:
        BundleError: it is still there.
    """
    if exists(image, path):
        raise refuse(f"{path} is still in the image")


def require_present(image: Path, path: str) -> None:
    """Require that a path is in an image.

    Args:
        image: the ext4 image.
        path: the path in the image.

    Raises:
        BundleError: it is not there.
    """
    if not exists(image, path):
        raise refuse(f"{path} is not in the image")


class Manifest(NamedTuple):
    """What the candidate's manifest says the bundles repeat.

    Attributes:
        compatible: the bundle's compatible string.
        version: the bundle's version; empty if it has none.
        build: the bundle's build; empty if it has none.
        rootfs: the rootfs image's file name.
        adaptive: the rootfs image's adaptive setting; empty if it has none.
        format: the bundle format.
        rootfs_hooks: the rootfs image's hooks; empty if it has none.
        hook: the hook script's file name.
    """

    compatible: str
    version: str
    build: str
    rootfs: str
    adaptive: str
    format: str
    rootfs_hooks: str
    hook: str


class KeyPair(NamedTuple):
    """The operator's signing pair, as the build's environment names it.

    Attributes:
        key: the key file.
        cert: the certificate file.
    """

    key: str
    cert: str


class Build:
    """The bundles of one run, made from one candidate.

    Attributes:
        run_dir: receives the bundles.
        nonce: what the board's `/tmp/kiosk-update-nonce` must hold for the hook to accept a bundle.
        stamp: what the new-build bundle's page carries in its `kiosk-test-stamp` meta tag.
        inspector_env: the `VARIABLE=value` that turns the browser's remote inspector on.
        candidate: the candidate's bundle.
    """

    run_dir: Path
    nonce: str
    stamp: str
    inspector_env: str
    candidate: Path

    def __init__(self, run_dir: Path, nonce: str, stamp: str, inspector_env: str, candidate: Path) -> None:
        """Hold the run's inputs.

        Args:
            run_dir: receives the bundles.
            nonce: what the board's `/tmp/kiosk-update-nonce` must hold for the hook to accept a bundle.
            stamp: what the new-build bundle's page carries in its `kiosk-test-stamp` meta tag.
            inspector_env: the `VARIABLE=value` that turns the browser's remote inspector on.
            candidate: the candidate's bundle.
        """
        self.run_dir = run_dir
        self.nonce = nonce
        self.stamp = stamp
        self.inspector_env = inspector_env
        self.candidate = candidate

    def edit(self, work: Path, image: Path, commands: str) -> None:
        """Run debugfs commands against an image.

        debugfs exits 0 when a command fails, so any output beyond its banner, the echoed commands, inode
        allocations and blank lines fails.

        Args:
            work: the scratch directory.
            image: the ext4 image.
            commands: the commands, one per line.

        Raises:
            BundleError: debugfs failed, or wrote anything but those.
        """
        log = work / "debugfs.log"
        with log.open("wb") as sink:
            status = subprocess.run(
                ["debugfs", "-w", "-f", "-", str(image)],
                input=commands.encode(),
                stdout=sink,
                stderr=subprocess.STDOUT,
                check=False,
            ).returncode
        text = log.read_text(errors="replace")
        if status != 0 or not all(DEBUGFS_QUIET_OUTPUT.match(line) for line in text.split("\n")):
            sys.stderr.write(text)
            raise BundleError(1)

    def stamp_the_page(self, work: Path, image: Path) -> None:
        """Put the run's stamp in the page's `<head>`, keeping the page's owner and permission bits.

        Args:
            work: the scratch directory.
            image: the ext4 image.

        Raises:
            BundleError: the page has no `<head>`, or the stamp did not reach the image.
        """
        require_present(image, PAGE)
        page = work / "index.html"
        dump(image, PAGE, page)
        meta = f'<head><meta name="kiosk-test-stamp" content="{self.stamp}">'
        lines = page.read_bytes().split(b"\n")
        page.write_bytes(b"\n".join(line.replace(b"<head>", meta.encode(), 1) for line in lines))
        marker = f'content="{self.stamp}"'.encode()
        if marker not in page.read_bytes():
            raise refuse("the page has no <head> to stamp")
        found = inode_fields(image, PAGE)
        uid, gid, mode = required("uid", found[0]), required("gid", found[1]), required("mode", found[2])
        self.edit(
            work,
            image,
            f"rm {PAGE}\n"
            f"write {page} {PAGE}\n"
            f"set_inode_field {PAGE} uid {uid}\n"
            f"set_inode_field {PAGE} gid {gid}\n"
            f"set_inode_field {PAGE} mode 0{0o100000 | int(mode, 8):o}\n",
        )
        checked = work / "index.check.html"
        dump(image, PAGE, checked)
        if marker not in checked.read_bytes():
            raise refuse(f"the stamp did not reach {PAGE} in the image")
        require_inode(image, PAGE, uid, gid, mode)

    def turn_the_inspector_on(self, work: Path, image: Path) -> None:
        """Add a systemd drop-in that sets the browser's remote inspector variable.

        Args:
            work: the scratch directory.
            image: the ext4 image.

        Raises:
            BundleError: the drop-in did not reach the image intact.
        """
        directory = DROP_IN_DIR
        conf = f"{directory}/inspector.conf"
        require_present(image, "/etc/systemd/system")
        require_gone(image, directory)
        source = work / "inspector.conf"
        source.write_text(f"[Service]\nEnvironment={self.inspector_env}\n")
        self.edit(
            work,
            image,
            f"mkdir {directory}\n"
            f"write {source} {conf}\n"
            f"set_inode_field {directory} uid 0\n"
            f"set_inode_field {directory} gid 0\n"
            f"set_inode_field {directory} mode 040755\n"
            f"set_inode_field {conf} uid 0\n"
            f"set_inode_field {conf} gid 0\n"
            f"set_inode_field {conf} mode 0100644\n",
        )
        require_inode(image, directory, "0", "0", "0755")
        require_inode(image, conf, "0", "0", "0644")
        checked = work / "inspector.check.conf"
        dump(image, conf, checked)
        if source.read_bytes() != checked.read_bytes():
            raise refuse("the drop-in did not reach the image intact")

    def remove_paths(self, work: Path, image: Path, paths: list[str]) -> None:
        """Remove paths from an image, checking each was there and is gone.

        Args:
            work: the scratch directory.
            image: the ext4 image.
            paths: the paths in the image.
        """
        for path in paths:
            require_present(image, path)
        self.edit(work, image, "".join(f"rm {path}\n" for path in paths))
        for path in paths:
            require_gone(image, path)

    def remove_kernel(self, work: Path, image: Path) -> None:
        """Remove the name the boot script loads the kernel by.

        Args:
            work: the scratch directory.
            image: the ext4 image.

        Raises:
            BundleError: the image's /boot holds neither name.
        """
        for name in KERNEL_NAMES:
            if exists(image, f"/boot/{name}"):
                self.remove_paths(work, image, [f"/boot/{name}"])
                return
        raise refuse("no Image or uImage in the image's /boot")

    def remove_firmware(self, work: Path, image: Path) -> None:
        """Remove the brcmfmac firmware from an image.

        Args:
            work: the scratch directory.
            image: the ext4 image.

        Raises:
            BundleError: the image holds none.
        """
        names = [name for name in dir_names(image, FIRMWARE_DIR) if name.startswith("brcmfmac")]
        if not names:
            raise refuse("no brcmfmac firmware in the image")
        self.remove_paths(work, image, [f"{FIRMWARE_DIR}/{name}" for name in names])

    def write_hook(self, hook: Path, extracted: Path, original: str) -> None:
        """Write the bundle's hook script: the install check first, then the candidate's own hook.

        The hook runs in place of RAUC's own compatible check, so it keeps that refusal.

        Args:
            hook: where the script goes.
            extracted: the extracted candidate.
            original: the candidate's hook script's file name.
        """
        hook.write_bytes(HOOK_TEMPLATE.format(nonce=self.nonce).encode() + (extracted / original).read_bytes())
        hook.chmod(0o755)

    def build_bundle(self, kind: str, extracted: Path, manifest: Manifest, work: Path, keys: KeyPair) -> None:
        """Build one bundle.

        Args:
            kind: which one: `new-build`, `cannot-start`, `no-kernel` or `no-network`.
            extracted: the extracted candidate.
            manifest: what the candidate's manifest says.
            work: the scratch directory.
            keys: the operator's signing pair.

        Raises:
            BundleError: a step failed.
        """
        directory = work / kind
        directory.mkdir()
        image = directory / manifest.rootfs
        run("cp", "--sparse=always", str(extracted / manifest.rootfs), str(image))
        if kind == "new-build":
            self.stamp_the_page(work, image)
            self.turn_the_inspector_on(work, image)
        elif kind == "cannot-start":
            self.remove_paths(work, image, ["/usr/sbin/init", "/usr/bin/sh"])
        elif kind == "no-kernel":
            self.remove_kernel(work, image)
        else:
            self.remove_firmware(work, image)
        log = work / "e2fsck.log"
        with log.open("wb") as sink:
            checked = subprocess.run(["e2fsck", "-fn", str(image)], stdout=sink, stderr=subprocess.STDOUT, check=False)
        if checked.returncode != 0:
            sys.stderr.write(log.read_text(errors="replace"))
            raise refuse(f"the edited {kind} image does not check clean")
        self.write_hook(directory / "test-hook.sh", extracted, manifest.hook)
        lines = ["[update]", f"compatible={manifest.compatible}"]
        lines += [
            f"{key}={value}" for key, value in (("version", manifest.version), ("build", manifest.build)) if value
        ]
        lines += [f"description=test bundle: {kind}", "[bundle]", f"format={manifest.format}"]
        lines += ["[hooks]", "filename=test-hook.sh", "hooks=install-check", "[image.rootfs]"]
        lines += [f"filename={manifest.rootfs}"]
        lines += [f"hooks={manifest.rootfs_hooks}"] if manifest.rootfs_hooks else []
        lines += [f"adaptive={manifest.adaptive}"] if manifest.adaptive else []
        (directory / "manifest.raucm").write_text("\n".join(lines) + "\n")
        run(
            "rauc",
            "bundle",
            f"--cert={keys.cert}",
            f"--key={keys.key}",
            str(directory),
            str(self.run_dir / f"{kind}.raucb"),
        )
        shutil.rmtree(directory)

    def execute(self) -> None:
        """Find the tools and the operator's key, extract the candidate and build the bundles.

        Raises:
            BundleError: a step failed.
        """
        os.chdir(self.run_dir)
        work = Path(tempfile.mkdtemp(prefix="work.", dir=self.run_dir))
        try:
            self._build_all(work)
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def _build_all(self, work: Path) -> None:
        """Build every kind, once the tools and the candidate are ready.

        Args:
            work: the scratch directory.

        Raises:
            BundleError: a step failed.
        """
        env = work / "bundle-env.txt"
        run_to_file(env, "bitbake", "-e", "update-bundle")
        keys = KeyPair(
            required("operator_key", bb_var("RAUC_KEY_FILE", env)),
            required("operator_cert", bb_var("RAUC_CERT_FILE", env)),
        )
        keyring = required("keyring", bb_var("RAUC_KEYRING_FILE", env))

        run("bitbake", "rauc-native", "-c", "addto_recipe_sysroot")
        env = work / "rauc-env.txt"
        run_to_file(env, "bitbake", "-e", "rauc-native")
        rauc_bin = required("rauc_bin", bb_var("STAGING_BINDIR_NATIVE", env))

        run("bitbake", "e2fsprogs-native", "-c", "addto_recipe_sysroot")
        env = work / "e2fsprogs-env.txt"
        run_to_file(env, "bitbake", "-e", "e2fsprogs-native")
        e2fs_sbin = required("e2fs_sbin", bb_var("STAGING_DIR_NATIVE", env) + bb_var("base_sbindir_native", env))
        os.environ["PATH"] = os.pathsep.join([rauc_bin, e2fs_sbin, os.environ.get("PATH", "")])
        for tool in ("rauc", "debugfs", "e2fsck"):
            if shutil.which(tool) is None:
                raise refuse(f"no {tool} in {rauc_bin} or {e2fs_sbin}")

        info = subprocess.run(
            ["rauc", "info", f"--keyring={keyring}", "--output-format=shell", str(self.candidate)],
            stdout=subprocess.PIPE,
            text=True,
            check=False,
        )
        hashes = [
            shlex.split(line)[0].partition("=")[2]
            for line in info.stdout.split("\n")
            if line.startswith("RAUC_MF_HASH=")
        ]
        manifest_hash = required("RAUC_MF_HASH", hashes[-1] if hashes else "")
        Path("candidate.hash").write_text(manifest_hash + "\n")
        extracted = work / "extracted"
        run("rauc", "extract", "--trust-environment", f"--keyring={keyring}", str(self.candidate), str(extracted))

        path = extracted / "manifest.raucm"
        manifest = Manifest(
            compatible=required("compatible", manifest_value(path, "update", "compatible")),
            version=manifest_value(path, "update", "version"),
            build=manifest_value(path, "update", "build"),
            rootfs=required("rootfs_name", manifest_value(path, "image.rootfs", "filename")),
            adaptive=manifest_value(path, "image.rootfs", "adaptive"),
            format=required("format", manifest_value(path, "bundle", "format")),
            rootfs_hooks=manifest_value(path, "image.rootfs", "hooks"),
            hook=manifest_value(path, "hooks", "filename"),
        )
        for kind in KINDS:
            self.build_bundle(kind, extracted, manifest, work, keys)


def main(argv: list[str]) -> int:
    """Build the bundles.

    Args:
        argv: the run directory, the nonce, the stamp, the inspector variable and the candidate.

    Returns:
        The exit status.
    """
    if len(argv) < 5 or not all(argv[:5]):
        sys.stderr.write(f"{NAME}: {USAGE}\n")
        return 1
    run_dir, nonce, stamp, inspector_env, candidate = argv[:5]
    if not Path(candidate).is_file():
        sys.stderr.write(f"{NAME}: no candidate bundle at {candidate}\n")
        return 1
    try:
        Build(Path(run_dir).resolve(), nonce, stamp, inspector_env, Path(candidate).resolve()).execute()
    except BundleError as failure:
        if failure.message:
            sys.stderr.write(failure.message + "\n")
        return failure.status
    except OSError as error:
        sys.stderr.write(f"{NAME}: {error}\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
