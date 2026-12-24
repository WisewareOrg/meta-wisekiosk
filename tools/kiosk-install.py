#!/usr/bin/env python3
"""Install a RAUC bundle on a board and show slot state, without rebooting.

Inspect `rauc status` first, then
`uv run --locked bench exec <place> -- tools/kiosk-ssh.sh <place> 'systemctl reboot'`.

  tools/kiosk-install.py <place> <bundle>

Run it under `bench exec <place> --`: the hold on the place is what keeps a second install, or a job,
off the board. <bundle> is an absolute path when the caller is not in the tree the script runs in.

The board streams BUNDLE: for the length of the install, a pinned nginx container on a port
docker chooses serves it, holding only BUNDLE, in memory, and the board runs `rauc install` on
its URL at the address its own ssh session comes from (SSH_CLIENT).

Checks, in order: the reproducibility gate (--tree) against the tree containing this script; the
device clock's skew from the host (reported, never set); and, after `rauc install`, that
BOOT_ORDER leads with the slot that was NOT booted before and that slot's *_LEFT counter is
above 0 (target_activated).

Before `rauc install` it deletes any dmesg and ftrace records already in
pstore, so a read-back after a reset holds only that install's. During it, it
streams the board's kernel log, journal and once-a-second
memory/load/SD/undervoltage stats to the console, timestamped on this host.
The install's session ends once the board stops answering its keepalives. If
it ends that way and the board answers again with a new boot_id, the board's
pstore is printed into the same capture.

Exit: 0 installed and the target slot activated; 2 no place or no bundle given; an ssh or rauc
command that fails outright, its own status (e.g. 255); 1 any other failure.
"""

import io
import os
import re
import signal
import subprocess
import sys
import threading
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from time import monotonic, sleep, time

NGINX_IMAGE = "nginx:1.30.9-alpine@sha256:83cc137be6094da4a311e2882a048eb15d463ff06250f4c05dd611d27468bdce"
TOOLS = Path(__file__).resolve().parent

SLOT_STATE_COMMAND = (
    'fw_printenv BOOT_ORDER BOOT_A_LEFT BOOT_B_LEFT; rauc status 2>&1 | grep -E "Booted|Activated|boot status"'
)
BOOT_ID_COMMAND = "cat /proc/sys/kernel/random/boot_id"

# Every $ below is the remote busybox shell's.
STATS_COMMAND = (
    'h=; for d in /sys/class/hwmon/hwmon*; do [ "$(cat "$d"/name 2>/dev/null)" = rpi_volt ] && h="$d"; done; '
    'while true; do m=; for f in MemFree Dirty Writeback; do set -- $(grep "^$f:" /proc/meminfo); m="$m$1$2 "; done; '
    'set -- $(cat /proc/loadavg); l="load=$1 $2 $3"; set -- $(cat /sys/block/mmcblk0/stat); k="mmc=$*"; '
    'u=$(cat "$h/in0_lcrit_alarm"); echo "$m$l $k uv=$u"; sleep 1; done'
)

PSTORE_MOUNT = (
    'grep -q " /sys/fs/pstore " /proc/mounts || mount -t pstore pstore /sys/fs/pstore || echo "pstore did not mount"'
)

# Each step reports its own failure: failing to clear never stops the install.
CLEAR_COMMAND = PSTORE_MOUNT + "\nrm -f /sys/fs/pstore/dmesg-ramoops-* /sys/fs/pstore/ftrace-ramoops-0"

PSTORE_COMMAND = PSTORE_MOUNT + '\nfor f in /sys/fs/pstore/*; do [ -e "$f" ] || continue; echo "== $f"; cat "$f"; done'

CLOCK_SKEW_LIMIT_SECONDS = 3600
SERVER_ANSWER_SECONDS = 30
BOARD_ANSWER_SECONDS = 300
READER_JOIN_SECONDS = 5
SSH_FAILED = 255
SIGNAL_STATUS_BASE = 128

_WRITE_LOCK = threading.Lock()


class InstallError(Exception):
    """The install ends here with an exit status, after printing a message if it has one.

    Attributes:
        status: the exit status.
        message: what is printed to standard output first; empty prints nothing.
    """

    status: int
    message: str

    def __init__(self, status: int, message: str = "") -> None:
        """Hold the exit status and the message.

        Args:
            status: the exit status.
            message: what is printed to standard output first.
        """
        super().__init__(message)
        self.status = status
        self.message = message


def out(text: str) -> None:
    """Write a line to standard output at once, so it falls in order with the commands' own output.

    Args:
        text: the line, without its newline.
    """
    with _WRITE_LOCK:
        sys.stdout.write(text + "\n")
        sys.stdout.flush()


def err(text: str) -> None:
    """Write a line to standard error at once.

    Args:
        text: the line, without its newline.
    """
    with _WRITE_LOCK:
        sys.stderr.write(text + "\n")
        sys.stderr.flush()


def exit_status(returncode: int) -> int:
    """Give a child's return code as a shell reports it.

    Args:
        returncode: the child's return code; negative when a signal ended it.

    Returns:
        The code, or 128 plus the signal number.
    """
    return SIGNAL_STATUS_BASE - returncode if returncode < 0 else returncode


def line_ts(message: str) -> str:
    """Prefix a message with this host's local time to the microsecond.

    Args:
        message: the text.

    Returns:
        `<host-ts> <message>`.
    """
    return f"{datetime.now().astimezone():%Y-%m-%dT%H:%M:%S.%f%z} {message}"


def stamp(tag: str, lines: Iterable[str]) -> None:
    """Write each line to standard output as `<host-ts> [tag] <line>`, then note the session's end on standard error.

    Args:
        tag: what names the stream.
        lines: the lines, each with or without its newline.
    """
    for line in lines:
        out(line_ts(f"[{tag}] {line.removesuffix('\n')}"))
    err(line_ts(f"[{tag}] session ended"))


def stamp_output(tag: str, proc: "subprocess.Popen[bytes]") -> None:
    """Stamp everything a process writes to its standard output, until it closes.

    Args:
        tag: what names the stream.
        proc: the process, started with its standard output a pipe.
    """
    assert proc.stdout is not None
    with io.TextIOWrapper(proc.stdout, encoding="utf-8", errors="replace", newline="\n") as lines:
        stamp(tag, lines)


def _values(text: str, prefix: str) -> str:
    """Give what follows `prefix` on each line that starts with it, the lines joined.

    Args:
        text: the lines.
        prefix: what the wanted lines start with.

    Returns:
        The values.
    """
    return "\n".join(line.removeprefix(prefix) for line in text.splitlines() if line.startswith(prefix))


def target_activated(before: str, after: str) -> bool:
    """Say whether the slot not booted in `before` now leads BOOT_ORDER with its `*_LEFT` counter above 0.

    Args:
        before: the slot state read before the install.
        after: the slot state read after it.

    Returns:
        True if the other slot is next to boot.
    """
    booted_line = re.compile(r".*Booted from: rootfs\.[0-9] \((.)\).*")
    booted = [m[1] for line in before.splitlines() if (m := booted_line.fullmatch(line))]
    target = {"A": "B", "B": "A"}.get("\n".join(booted), "")
    if not target:
        return False
    order = _values(after, "BOOT_ORDER=")
    left = _values(after, f"BOOT_{target}_LEFT=")
    return order.startswith(target) and left.isascii() and left.isdigit() and int(left) > 0


class Install:
    """One install on one place: the board's commands, the bundle server and the capture.

    Attributes:
        place: the bench place.
        server: the bundle server container's id; empty until one is started.
        url: where the board fetches the bundle.
    """

    place: str
    server: str
    url: str

    def __init__(self, ssh: Path, place: str) -> None:
        """Name the place and the command that reaches it.

        Args:
            ssh: `kiosk-ssh.sh`.
            place: the bench place.
        """
        self._ssh = [str(ssh), place]
        self.place = place
        self.server = ""
        self.url = ""
        self._served = False
        self._capturing = False
        self._captures: list[tuple[subprocess.Popen[bytes], threading.Thread]] = []

    def read(self, command: str) -> str:
        """Run a command on the board and give what it wrote, without trailing newlines.

        Args:
            command: the board's shell command.

        Returns:
            Its standard output.

        Raises:
            InstallError: the command failed; its own status ends the install.
        """
        done = subprocess.run([*self._ssh, command], stdout=subprocess.PIPE, text=True, check=False)
        if done.returncode != 0:
            raise InstallError(exit_status(done.returncode))
        return done.stdout.rstrip("\n")

    def run(self, command: str) -> int:
        """Run a command on the board with this process's own standard streams.

        Args:
            command: the board's shell command.

        Returns:
            Its exit status.
        """
        return exit_status(subprocess.run([*self._ssh, command], check=False).returncode)

    def stream(self, tag: str, command: str) -> None:
        """Start a command on the board in the background, stamped as `tag`.

        Args:
            tag: what names the stream.
            command: the board's shell command.
        """
        proc = subprocess.Popen(
            [*self._ssh, command], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
        )
        reader = threading.Thread(target=stamp_output, args=(tag, proc), daemon=True)
        reader.start()
        self._captures.append((proc, reader))

    def clear_pstore(self) -> None:
        """Delete the dmesg and ftrace records already in pstore; a failure never stops the install."""
        self._run_stamped("clear", CLEAR_COMMAND)

    def start_capture(self) -> None:
        """Stream the board's kernel log, journal and stats."""
        err(line_ts("capture started"))
        self._capturing = True
        self.stream("kernel", "dmesg -w --time-format iso")
        self.stream("journal", "journalctl -f -o short-iso-precise")
        self.stream("stats", STATS_COMMAND)

    def stop_capture(self) -> None:
        """Stop the capture; safe to call again."""
        if not self._capturing:
            return
        self._capturing = False
        err(line_ts("capture stopped"))
        for proc, _ in self._captures:
            proc.terminate()
        for proc, reader in self._captures:
            proc.wait()
            reader.join(timeout=READER_JOIN_SECONDS)
        self._captures = []

    def serve(self, bundle: Path) -> None:
        """Serve the bundle on a port docker chooses, and set `url` to it at the address the board's ssh comes from.

        Args:
            bundle: the bundle on this host.

        Raises:
            InstallError: a step failed.
        """
        address = self._board_address()
        self._remove_dead_servers()
        if not self._muted("docker", "image", "inspect", NGINX_IMAGE) and not self._docker_pulled():
            raise InstallError(1, f"could not pull {NGINX_IMAGE}")
        started = subprocess.run(
            ["docker", "run", "-d", "--rm", "--label", f"kiosk-install.pid={os.getpid()}", "-p", "80"]
            + ["--tmpfs", "/usr/share/nginx/html", NGINX_IMAGE],
            stdout=subprocess.PIPE,
            text=True,
            check=False,
        )
        if started.returncode != 0:
            raise InstallError(1, "could not start the bundle server")
        self.server = started.stdout.rstrip("\n")
        self._served = True
        port = self._server_port()
        name = bundle.name
        with bundle.open("rb") as source:
            copied = subprocess.run(
                ["docker", "exec", "-i", self.server, "sh", "-c", 'cat > "/usr/share/nginx/html/$1"', "sh", name],
                stdin=source,
                check=False,
            )
        if copied.returncode != 0:
            raise InstallError(1, "could not copy the bundle into the server")
        self._wait_for_server(f"http://127.0.0.1:{port}/{name}")
        self.url = f"http://{address}:{port}/{name}"
        out(f"== serving {bundle} at {self.url}")

    def stop_server(self) -> None:
        """Stop the bundle server; safe to call again."""
        if not self._served:
            return
        self._served = False
        subprocess.run(
            ["docker", "stop", self.server], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False
        )

    def cleanup(self) -> None:
        """Stop the server, then the capture."""
        self.stop_server()
        self.stop_capture()

    def reset_readback(self, boot_id: str) -> None:
        """Wait for the board to answer again; a boot id other than `boot_id` means it reset, and its pstore is printed.

        Args:
            boot_id: the board's boot id before the install.
        """
        started = monotonic()
        while True:
            done = subprocess.run([*self._ssh, BOOT_ID_COMMAND], stdout=subprocess.PIPE, text=True, check=False)
            now = done.stdout.rstrip("\n") if done.returncode == 0 else ""
            if now:
                break
            if monotonic() - started > BOARD_ANSWER_SECONDS:
                err("== board did not answer within 300s -- pstore not read")
                return
            sleep(5)
        if now == boot_id:
            err("== session lost with no reset (boot_id unchanged) -- the install may still be running on the board")
            return
        err(f"== board reset during install (boot_id {boot_id} -> {now}); its pstore follows")
        self._run_stamped("pstore", PSTORE_COMMAND)

    def install(self, bundle: Path, tools: Path) -> int:
        """Run the install.

        Args:
            bundle: the bundle on this host.
            tools: the directory holding `reproducibility-gate.sh`.

        Returns:
            The exit status.

        Raises:
            InstallError: a step failed.
        """
        if subprocess.run([str(tools / "reproducibility-gate.sh"), "--tree"], check=False).returncode != 0:
            return 1
        out("== before")
        before = self.read(SLOT_STATE_COMMAND)
        out(before)
        device_epoch = int(self.read("date +%s"))
        host_epoch = int(time())
        skew = host_epoch - device_epoch
        out(f"== clock: device epoch {device_epoch}, host {host_epoch}, skew {skew}s")
        if abs(skew) > CLOCK_SKEW_LIMIT_SECONDS:
            out(f"   WARNING: device clock off by {skew}s -- if rauc rejects the cert below,")
            out("            this is why: clock persistence may have failed (see #31).")
        self.serve(bundle)
        boot_id = self.read(BOOT_ID_COMMAND)
        out("== installing")
        self.start_capture()
        self.clear_pstore()
        status = self.run(f"rauc install {self.url}")
        self.stop_capture()
        self.stop_server()
        if status != 0:
            if status == SSH_FAILED:
                self.reset_readback(boot_id)
            return status
        out("== after")
        after = self.read(SLOT_STATE_COMMAND)
        out(after)
        if not target_activated(before, after):
            raise InstallError(1, "REFUSING: install did not activate the target slot")
        reboot = f"uv run --locked bench exec {self.place} -- tools/kiosk-ssh.sh {self.place} 'systemctl reboot'"
        out(f"Now: {reboot}   (fallback slot stays bootable if it fails)")
        return 0

    def _run_stamped(self, tag: str, command: str) -> None:
        """Run a command on the board in the foreground, its output stamped as `tag`.

        Args:
            tag: what names the output.
            command: the board's shell command.
        """
        proc = subprocess.Popen([*self._ssh, command], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        stamp_output(tag, proc)
        proc.wait()

    def _board_address(self) -> str:
        """Ask the board for the address its ssh session comes from.

        Returns:
            The address.

        Raises:
            InstallError: the board reported none.
        """
        done = subprocess.run([*self._ssh, 'echo "${SSH_CLIENT%% *}"'], stdout=subprocess.PIPE, text=True, check=False)
        address = done.stdout.rstrip("\n")
        if not address:
            raise InstallError(1, "the board did not report its ssh client address")
        return address

    @staticmethod
    def _remove_dead_servers() -> None:
        """Remove a bundle server whose owner pid `ps` cannot see, in one listing, so a failed read removes nothing.

        One is left by an install killed before its cleanup ran, or is a live install's whose pid this
        process cannot see (another pid namespace).
        """
        listing = subprocess.run(
            ["docker", "ps", "-a", "--filter", "label=kiosk-install.pid"]
            + ["--format", '{{.ID}} {{.Label "kiosk-install.pid"}}'],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            check=False,
        )
        for line in listing.stdout.splitlines():
            existing, _, owner = line.strip().partition(" ")
            if not Install._muted("ps", "-p", owner.strip()):
                Install._muted("docker", "rm", "-f", existing)

    @staticmethod
    def _muted(*command: str) -> bool:
        """Run a command with its output muted.

        Args:
            *command: the command and its arguments.

        Returns:
            Whether it succeeded.
        """
        done = subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        return done.returncode == 0

    @staticmethod
    def _docker_pulled() -> bool:
        """Pull the nginx image, its standard output muted.

        Returns:
            Whether it succeeded.
        """
        done = subprocess.run(["docker", "pull", "-q", NGINX_IMAGE], stdout=subprocess.DEVNULL, check=False)
        return done.returncode == 0

    def _server_port(self) -> str:
        """Ask docker for the bundle server's port.

        Returns:
            The port.

        Raises:
            InstallError: docker reported none.
        """
        done = subprocess.run(["docker", "port", self.server, "80/tcp"], stdout=subprocess.PIPE, text=True, check=False)
        port = done.stdout.partition("\n")[0].rpartition(":")[2]
        if not port:
            raise InstallError(1, "docker did not report the bundle server's port")
        return port

    @staticmethod
    def _wait_for_server(url: str) -> None:
        """Wait until the bundle server answers a one-byte read of its bundle.

        Args:
            url: the bundle's URL on this host.

        Raises:
            InstallError: the server did not answer in time.
        """
        started = monotonic()
        while subprocess.run(["curl", "-sf", "-o", "/dev/null", "-r", "0-0", url], check=False).returncode != 0:
            if monotonic() - started >= SERVER_ANSWER_SECONDS:
                raise InstallError(1, "the bundle server did not answer within 30s")
            sleep(1)


def usage() -> str:
    """Give the usage text.

    Returns:
        This module's docstring.
    """
    return __doc__ or ""


def terminate(signum: int, frame: object) -> None:
    """End the process on SIGTERM through the normal exit, so the cleanup runs.

    Args:
        signum: the signal number.
        frame: the interrupted frame.

    Raises:
        SystemExit: always.
    """
    raise SystemExit(SIGNAL_STATUS_BASE + signum)


def main(argv: list[str]) -> int:
    """Install the bundle on the place.

    Args:
        argv: the place and the bundle, after the program name.

    Returns:
        The exit status.
    """
    if argv[:1] in (["-h"], ["--help"]):
        sys.stdout.write(usage())
        return 0
    place, bundle = ([*argv, "", ""])[:2]
    if not place or not bundle:
        sys.stderr.write(usage())
        return 2
    if not Path(bundle).is_file():
        out(f"no bundle at {bundle}")
        return 1
    signal.signal(signal.SIGTERM, terminate)
    resolved = Path(bundle).resolve()
    tools = TOOLS
    os.chdir(tools.parent)
    install = Install(tools / "kiosk-ssh.sh", place)
    try:
        return install.install(resolved, tools)
    except InstallError as stop:
        if stop.message:
            out(stop.message)
        return stop.status
    except OSError as error:
        err(f"kiosk-install: {error}")
        return 1
    finally:
        install.cleanup()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
