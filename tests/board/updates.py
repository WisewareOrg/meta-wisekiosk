"""RAUC and the board's one install path, as the update tests drive them."""

import functools
import json
import os
import pathlib
import re
import signal
import subprocess
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from typing import TYPE_CHECKING, Any, NamedTuple, cast

import pytest

from board.app.config import shows_a_loss
from board.part import ExecutionError, Part, invalid_if
from board.unit import Unit

if TYPE_CHECKING:
    from target_suite.candidate_bundles import CandidateBundles
    from target_suite.refused_offers import Offer, RefusedOffers


_INSTALL_TOOL = pathlib.Path(__file__).resolve().parents[2] / "tools" / "kiosk-install.sh"
# how long the install tool may take to clean up after a SIGTERM
_CLEANUP_SECONDS = 120
_NONCE_PATH = "/tmp/kiosk-update-nonce"
# what a test bundle's install-check hook prints when it refuses (update_bundles.sh)
_NO_NONCE = "test bundle: no run nonce"
# prints BOOT_ORDER and each slot's BOOT_x_LEFT as name=value lines
_BOOT_VARIABLES_CMD = "fw_printenv BOOT_ORDER BOOT_A_LEFT BOOT_B_LEFT"
# 3 * (180 s boot wait + 180 s netcheck TimeoutStartSec + 30 s RebootWatchdogSec) + 180 s for the
# fallback boot
_FALLBACK_WAIT_SECONDS = 1350
_PROGRESS_CMD = "busctl get-property de.pengutronix.rauc / de.pengutronix.rauc.Installer Progress"
# a hang cutoff, the install tool's own checks included
_OFFER_TIMEOUT_SECONDS = 120
_COPY_STEP = "Copying image to "
# the sectors-written field of /sys/class/block/<dev>/stat
_STAT_SECTORS_WRITTEN = 6
_MARK_GOOD_UNIT = "rauc-mark-good.service"
_SETTINGS_PATH = "/boot/uboot.env"
# the only places whose settings a test may tear: the owner's leave for that write names them
_MAY_TEAR_SETTINGS = ("bench", "bench3a")
# past the install tool's own checks and the bundle's
_MARKED_BAD_WAIT_SECONDS = 180
# Waits until RAUC has marked slot {slot} bad, then stops it there, before it copies. RAUC marks a slot bad in two
# writes of the settings, and the slot's attempts left are the second.
_STOP_RAUC_ONCE_MARKED_BAD = """
systemctl start rauc.service || exit 1
rauc=$(systemctl show -p MainPID --value rauc.service)
[ "$rauc" -gt 0 ] || exit 1
read -r up _ < /proc/uptime
give_up=$((${{up%.*}} + {wait_s}))
until [ "$(fw_printenv -n BOOT_{slot}_LEFT)" = 0 ]; do
    read -r up _ < /proc/uptime
    [ "${{up%.*}}" -lt "$give_up" ] || exit 1
done
kill -STOP "$rauc" && sync
"""
# prints each slot's BOOT_x_LEFT in the backup sector as name=value lines, none on a card with no backup: the
# sector is 0x800 sectors in, and its settings follow a 4-byte checksum
_BACKUP_CMD = (
    "dd if=/dev/mmcblk0 bs=512 skip=2048 count=1 2>/dev/null | tail -c +5 | tr '\\0' '\\n' | "
    "sed -n '/^BOOT_[AB]_LEFT=[0-9]$/p'"
)
# the attempts left an installed update starts with; more means the slot was marked good
_TRIAL_ATTEMPTS = 3


class Slot(NamedTuple):
    """One of the card's two places for an image.

    Attributes:
        name: its bootname, `A` or `B`.
        device: its device.
    """

    name: str
    device: str


class Update(NamedTuple):
    """An image update installed, and the restart after it.

    Attributes:
        returncode: the install tool's return code; 0 installed.
        output: the tool's combined output.
        booted_before: the slot the board booted before the install.
        booted_after: the slot the board booted after the restart.
        restarted_at: the host `time.monotonic()` just before the restart; None if the install failed, so
            there was none.
    """

    returncode: int
    output: str
    booted_before: str
    booted_after: str
    restarted_at: float | None


class Offered(NamedTuple):
    """How an offered image update's install ended.

    Attributes:
        returncode: the install tool's return code: 0 installed, 1 refused, 2 a D-Bus error, the board
            unable to say.
        output: the tool's combined output.
        reasons: what a refusal must name for the offer to have been judged as the item offers it.
    """

    returncode: int
    output: str
    reasons: tuple[str, ...]

    def confirm_refused_for_its_reasons(self) -> None:
        """Fail the check as invalid if the refusal did not name the offer's reasons."""
        with invalid_if(f"refused, but not for the reasons the offer names: {self.output}"):
            assert all(reason in self.output for reason in self.reasons)


class Installed(NamedTuple):
    """The start-of-run install: the build it installed, and what the board held before it.

    Attributes:
        commit: the commit the installed build is from.
        marker: a line written to the board's log before the install.
        marker_logged: whether the log held the marker before the install.
        config_before: the live config's sha256 before the install, None if it was missing.
        config_after: the live config's sha256 straight after the install's restart, None if it was missing.
        default_config: the installed image's default config's sha256, None if it was missing.
    """

    commit: str
    marker: str
    marker_logged: bool
    config_before: str | None
    config_after: str | None
    default_config: str | None

    def logged_marker(self) -> str:
        """The marker written to the log before the install.

        Returns:
            The marker; the check is invalid if the log did not hold it before the install.
        """
        with invalid_if("the marker never reached the log before the install"):
            assert self.marker_logged
        return self.marker

    def confirm_a_loss_would_show(self) -> None:
        """Fail the check as invalid if the config held before the install could not show its loss."""
        with invalid_if("a loss of the board's config could not show"):
            assert shows_a_loss(self.config_before, self.default_config)


class Updates(Part):
    """RAUC on the board, and the one install path `tools/kiosk-install.sh` takes to it.

    Attributes:
        CANDIDATE_INSTALL_TIMEOUT_SECONDS: a hang backstop on one install, well past a slot's first adaptive
            install, which hashes the whole slot.
    """

    CANDIDATE_INSTALL_TIMEOUT_SECONDS = 1200

    @functools.cached_property
    def bundles(self) -> "CandidateBundles":
        """This run's test bundles; the test is skipped outside a build.

        The run's first read builds them, minutes of bitbake in the kas container, inside whichever test
        reads them first: in a full run, TST006's.

        Returns:
            The bundles.
        """
        return cast("CandidateBundles", self._board.fixture("candidate_bundles"))

    @functools.cached_property
    def refused_offers(self) -> "RefusedOffers":
        """The updates the board must refuse, built on first use.

        Returns:
            The offers.
        """
        return cast("RefusedOffers", self._board.fixture("refused_offers"))

    @functools.cached_property
    def installed(self) -> Installed:
        """The start-of-run install; the test is skipped outside a build, where there was none.

        Returns:
            The install.
        """
        installed = cast("Installed | None", self._board.fixture("install_candidate"))
        if installed is None:
            pytest.skip("no bench_candidate: a plain pytest run, or bench test --skip-build")
        return installed

    def bench_image_install_command(self, bench_image: pathlib.Path) -> list[str]:
        """The `just kiosk-install` command for the bench's image on this board.

        Args:
            bench_image: the bench's image, the `bench_image` fixture.

        Returns:
            The command line.
        """
        return ["just", "kiosk-install", self._board.place, str(bench_image)]

    def install_bench_image(self, bench_image: pathlib.Path) -> None:
        """Install the bench's image on the board, through `just kiosk-install`.

        Args:
            bench_image: the bench's image, the `bench_image` fixture.
        """
        subprocess.run(self.bench_image_install_command(bench_image), check=True)

    def boot_order(self) -> tuple[list[str], dict[str, int]]:
        """Read BOOT_ORDER and each slot's BOOT_x_LEFT from `fw_printenv`.

        Returns:
            The slots' bootnames in the order the bootloader tries them, then the attempts left per
            bootname.
        """
        stdout = self._board.run(_BOOT_VARIABLES_CMD, check=True).stdout
        variables = dict(line.split("=", 1) for line in stdout)
        attempts_left = {name: int(variables[f"BOOT_{name}_LEFT"]) for name in ("A", "B")}
        return variables["BOOT_ORDER"].split(), attempts_left

    def next_boot_slot(self) -> str | None:
        """Read which slot the bootloader boots at the next restart: the first in BOOT_ORDER with attempts left.

        Returns:
            Its bootname, or None if no slot has attempts left.
        """
        order, attempts_left = self.boot_order()
        return next((slot for slot in order if attempts_left[slot] > 0), None)

    def build_commit(self) -> str:
        """Read the meta-wisekiosk commit the board's image was built from.

        Returns:
            The commit named by the meta-wisekiosk line of /etc/buildinfo.
        """
        result = self._board.run("cat /etc/buildinfo", timeout=None)
        assert result.returncode == 0, "could not read /etc/buildinfo on the board"
        line = next((entry for entry in result.stdout if entry.split()[:2] == ["meta-wisekiosk", "="]), None)
        assert line is not None, f"no meta-wisekiosk layer line in buildinfo:\n{chr(10).join(result.stdout)}"
        return line.split()[2].rsplit(":", 1)[-1]

    def install_bundle(self, bundle: pathlib.Path, timeout: float) -> tuple[int, str, float]:
        """Install `bundle` through `tools/kiosk-install.sh`, the board's one install path.

        An assertion fails the test if it is not marked `sends_update`, which runs it after every other.

        Args:
            bundle: the bundle on the host.
            timeout: the longest the install may take.

        Returns:
            The tool's return code, its combined stdout and stderr, and the seconds it took.

        Raises:
            subprocess.TimeoutExpired: the install ran past `timeout`.
        """
        test = cast(pytest.FixtureRequest, self._board.fixture("request")).node
        assert test.get_closest_marker("sends_update"), f"{test.nodeid} sends an update but is not marked sends_update"
        started = time.monotonic()
        tool = subprocess.Popen(
            [str(_INSTALL_TOOL), self._board.place, str(bundle)],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )
        try:
            output, _ = tool.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            # the whole group, so the ssh running the install exits with the tool
            os.killpg(tool.pid, signal.SIGTERM)
            tool.communicate(timeout=_CLEANUP_SECONDS)
            raise
        return tool.returncode, output, round(time.monotonic() - started, 1)

    def install_and_restart(self, bundle: pathlib.Path) -> Update:
        """Install `bundle` over the air and, if it installed, restart the board.

        The board returns to the candidate when the test ends.

        Args:
            bundle: one of this run's test bundles, or the candidate's own.

        Returns:
            How the install ended, the slot booted before and after, and when the restart began.
        """
        self.return_to_candidate_after_test(self.bundles)
        if bundle != self.bundles.candidate:
            self.allow_test_bundle(bundle)
        booted_before = self.booted_slot()
        returncode, output, _seconds = self.install_bundle(bundle, self.CANDIDATE_INSTALL_TIMEOUT_SECONDS)
        if returncode != 0:
            return Update(returncode, output, booted_before, booted_before, None)
        restarted_at = self._board.restart_with("systemctl reboot")
        return Update(returncode, output, booted_before, self.booted_slot(), restarted_at)

    def run_in(self, slot: str, older_image: bool = True) -> None:
        """Bring the board to `slot`, on an image that has started successfully, with an older image or none beside it.

        While the board is on the other slot, or an image is wanted in the other slot and it has no attempts
        left, the candidate is installed and the board restarted: no install when the state is already right,
        and two at most. Without an older image, the other slot is then marked bad and its first 4 MiB zeroed.
        A later install into it is safe: RAUC hashes each block it reads through its saved index of the slot,
        and skips one that differs. The board returns to the candidate when the test ends. The check is
        invalid if the state is not reached.

        Args:
            slot: the slot's bootname.
            older_image: whether the other slot is to hold an image able to start.
        """
        self.return_to_candidate_after_test(self.bundles)
        for _ in range(2):
            self.wait_until_started()
            if self.booted_slot() == slot and (self._other_slot_can_start() or not older_image):
                break
            with invalid_if("the board could not be brought to its starting state"):
                self._install_candidate()
            self._board.restart()
        self.wait_until_started()
        if not older_image:
            self._board.run("rauc status mark-bad other", check=True)
            zero = f"dd if=/dev/zero of={self._other_slot().device} bs=1M count=4 conv=fsync"
            self._board.run(zero, check=True, timeout=None)
        with invalid_if(f"the board is not on slot {slot} with {'an' if older_image else 'no'} older image"):
            assert self.booted_slot() == slot and self._other_slot_can_start() == older_image, str(self.boot_order())

    def wait_until_started(self) -> None:
        """Wait until the image the board runs has started successfully: `rauc-mark-good.service` is active.

        RAUC's own "good" is not read: it also says good of an update on trial. The check is invalid if the
        image does not get there.
        """
        with invalid_if("the image the board runs did not start successfully"):
            self._board.seconds_until(Unit(self._board, _MARK_GOOD_UNIT).is_active)

    def time_to_the_mark_s(self) -> float:
        """Restart the board, and time how long its image takes to be marked good.

        Returns:
            The seconds from asking for the restart to `rauc-mark-good.service` starting.
        """
        asked_at = self._board.restart()
        self.wait_until_started()
        read_at = time.monotonic()
        started = self._board.run(
            f"systemctl show -p ExecMainStartTimestampMonotonic --value {_MARK_GOOD_UNIT}", check=True
        ).text
        marked_at = read_at - (self._board.uptime_s() - int(started) / 1e6)
        return round(marked_at - asked_at, 1)

    def cut_power_during_install(self, reached: Callable[[Callable[[], Future], Slot], bool]) -> float:
        """Cut the board's power at a moment of an update's install into the slot not booted, then restore it.

        The update is this run's new build, which no slot already holds. Once the board answers again, the
        check is invalid if the update's slot was activated, as an install that completed before the cut leaves
        it. The install's own end is not waited for, since its ssh outlives the cut by tens of seconds. The
        board returns to the candidate when the test ends.

        Args:
            reached: the moment, `copying` or `torn_settings`: given what starts the install and the slot it
                writes, it starts the install and returns once the moment is reached, with whether the install
                could still complete.

        Returns:
            The host `time.monotonic()` at which power began to return.
        """
        self.return_to_candidate_after_test(self.bundles)
        bundle = self.bundles.new_build
        self.allow_test_bundle(bundle)
        update_slot = self._other_slot()
        pool = ThreadPoolExecutor(max_workers=1)
        self._board.cleanup.callback(pool.shutdown)
        could_complete = reached(
            lambda: pool.submit(self.install_bundle, bundle, self.CANDIDATE_INSTALL_TIMEOUT_SECONDS), update_slot
        )
        power_returned = self._board.cut_power()
        if could_complete:
            order, attempts_left = self.boot_order()
            with invalid_if("the power was cut after the update was written: its slot was activated"):
                assert not (order[0] == update_slot.name and attempts_left[update_slot.name] > 0)
        return power_returned

    def copying(self, start_install: Callable[[], Future], slot: Slot) -> bool:
        """Start an install, and return once RAUC is copying the image: a moment of `cut_power_during_install`.

        The moment comes once RAUC reports copying and the slot's device has been written to since the
        install began; the check is invalid if the install ended, or did not reach that, first.

        Args:
            start_install: starts the install.
            slot: the slot it writes.

        Returns:
            True: the install goes on until the power is cut, so it could complete.
        """
        written = self._sectors_written(slot.device)
        installing = start_install()
        with invalid_if("the update was not being written when the power was cut"):
            self._board.seconds_until(lambda: self._is_writing(installing, slot.device, since=written))
        return True

    def torn_settings(self, start_install: Callable[[], Future], slot: Slot) -> bool:
        """Start an install, and leave `/boot/uboot.env` torn as a cut in its first write does.

        A moment of `cut_power_during_install`. The test fails on any place but the bench's own. One command on
        the board waits until RAUC has marked the slot bad, its first write of an install, and stops RAUC there,
        so the slot still holds a whole image. One 512-byte sector of the settings is then overwritten with
        random bytes. The check is invalid if the slot had been written to, or if the settings can still be read.

        Nothing here restores the file: the boot script of the next start writes it whole, from the backup
        sector on a card that has one and from its defaults on one that does not.

        Args:
            start_install: starts the install.
            slot: the slot it is to write.

        Returns:
            False: RAUC is stopped, so the install cannot complete.
        """
        place = self._board.place
        assert place in _MAY_TEAR_SETTINGS, f"{place} is not a board whose settings a test may tear"
        read_order = "fw_printenv BOOT_ORDER"
        written = self._sectors_written(slot.device)
        # RAUC left stopped, where the power was not cut, would hang every later call to it
        self._board.cleanup.callback(self._board.run, "systemctl kill --signal=CONT rauc.service")
        start_install()
        with invalid_if(f"RAUC was not stopped once it had marked slot {slot.name} bad"):
            stop = _STOP_RAUC_ONCE_MARKED_BAD.format(slot=slot.name, wait_s=_MARKED_BAD_WAIT_SECONDS)
            self._board.run(stop, check=True, timeout=None)
        order = self._board.run(read_order, check=True).text
        with invalid_if("RAUC had begun to copy when it was stopped"):
            assert self._sectors_written(slot.device) == written
        self._board.run(
            f"dd if=/dev/urandom of={_SETTINGS_PATH} bs=512 count=1 conv=notrunc && sync", check=True, timeout=None
        )
        with invalid_if("the settings were not torn"):
            assert self._board.run(read_order).text != order, f"they still read {order}"
        return False

    def cut_power_after_install(self, **cut: Any) -> float:
        """Install the candidate whole into the slot not booted, cut the board's power, then restore it.

        The image to fall back to has started successfully first. Either slot then holds the candidate, which
        the board returns to when the test ends. The check is invalid if the update does not install.

        Args:
            **cut: when the power is cut, as `Board.cut_power` takes it; as the install returns when empty.

        Returns:
            The host `time.monotonic()` at which power began to return.
        """
        self.return_to_candidate_after_test(self.bundles)
        self.wait_until_started()
        with invalid_if("the update did not install"):
            self._install_candidate()
        return self._board.cut_power(**cut)

    def cut_power_before_the_mark(self, share: float) -> tuple[float, dict[str, object]]:
        """Install the candidate, restart into it, and cut the power before the update is marked good.

        The cut comes at `share` of this board's own time to the mark, taken from an ordinary restart before the
        install. The check is invalid if the update was marked good before the power went. The backup sector
        tells: it holds the attempts left at the last start, more than `_TRIAL_ATTEMPTS` only once the slot was
        marked good. A card with no such sector cannot tell, and is not judged.

        Args:
            share: the share of the time to the mark at which to cut.

        Returns:
            The host `time.monotonic()` at which power began to return, and the record's properties: the cut's second,
            `cut_after_s`, and the update's attempts left in the backup sector, `backup_attempts_left`.
        """
        after_s = round(share * self.time_to_the_mark_s(), 1)
        update_slot = self._other_slot()
        power_returned = self.cut_power_after_install(restarting=True, after=after_s)
        attempts_left = self._backup_attempts_left(update_slot.name)
        with invalid_if("the update was marked good before the power was cut"):
            assert attempts_left is None or attempts_left <= _TRIAL_ATTEMPTS, f"{attempts_left} attempts left"
        properties = {
            "cut_after_s": after_s,
            "backup_attempts_left": "unknown" if attempts_left is None else attempts_left,
        }
        return power_returned, properties

    def offer(self, offer: "Offer") -> Offered:
        """Offer the board an image update through its one install path.

        Args:
            offer: the update, and what its refusal must name.

        Returns:
            How the install ended, with what its refusal must name.
        """
        returncode, output, _seconds = self.install_bundle(offer.bundle, _OFFER_TIMEOUT_SECONDS)
        return Offered(returncode, output, offer.reasons)

    def allow_test_bundle(self, bundle: pathlib.Path) -> None:
        """Offer a test bundle without this run's nonce, then put the nonce in the board's `/tmp` until the test ends.

        A test bundle is signed by the operator key and carries the fleet's `compatible`; its install-check
        hook, which refuses without the nonce, is what keeps a copy from installing on any other board. The
        check is invalid if the board does not refuse the bundle for that reason. The offer gets the install
        timeout, not an offer's, so a bundle the hook wrongly lets through installs whole and the test's
        return to the candidate restores the board.

        Args:
            bundle: one of this run's test bundles.
        """
        self._board.run(f"rm -f {_NONCE_PATH}", check=True)
        returncode, output, _seconds = self.install_bundle(bundle, self.CANDIDATE_INSTALL_TIMEOUT_SECONDS)
        with invalid_if("a test bundle's install-check hook did not refuse it without the run's nonce"):
            assert returncode == 1, f"the offer returned {returncode}, not a refusal: {output}"
            assert _NO_NONCE in output, f"refused, but not by the hook: {output}"
        self._board.run(f"printf %s {self.bundles.nonce} > {_NONCE_PATH}", check=True)
        self._board.cleanup.callback(self._board.run, f"rm -f {_NONCE_PATH}", check=True)

    def return_to_candidate_after_test(self, candidate: "CandidateBundles") -> None:
        """When the test ends, put the board back on the candidate unless it runs it and will boot it next.

        Args:
            candidate: the candidate the board started the test on.
        """
        self._board.cleanup.callback(self._restore_candidate, candidate)

    def rauc_status(self) -> dict:
        """Read `rauc status --detailed` as the board's own `rauc` reports it.

        Returns:
            The status, parsed from its JSON: the board's `compatible`, its `booted` slot, and each slot
            with its state, device and installed bundle.
        """
        return json.loads(self._board.run("rauc status --detailed --output-format=json", check=True).text)

    def booted_slot(self) -> str:
        """Read which slot the board runs.

        Returns:
            Its bootname.
        """
        return self.rauc_status()["booted"]

    def running_bundle(self) -> str:
        """Read the hash of the bundle the booted slot was installed from.

        Returns:
            The hash, as RAUC records it.
        """
        status = self.rauc_status()
        booted = [slot for entry in status["slots"] for slot in entry.values() if slot["state"] == "booted"]
        assert booted, f"no booted slot in rauc status: {status!r}"
        return booted[0]["slot_status"]["bundle"]["hash"]

    def install_and_fall_back(self, bundle: pathlib.Path, starts: bool) -> int:
        """Install `bundle` over the air, restart into it, and wait for the board to fall back from it.

        The image to fall back to has started successfully first, so it has all its attempts. The board returns
        to the candidate when the test ends, brought back by the plug first where the bench has one. The check
        is invalid if no attempt to start the update was used, or an update that starts did not leave one boot
        in the journal for each failed attempt.

        Args:
            bundle: one of this run's test bundles, whose boots fail.
            starts: whether the update starts before it fails, so each attempt is a boot the journal keeps.

        Returns:
            How many attempts to start the update failed, as its slot's attempts left count them down.
        """
        self.return_to_candidate_after_test(self.bundles)
        self.wait_until_started()
        self.allow_test_bundle(bundle)
        if self._board.has_power_switch:
            self._board.recover_by_plug_after_test()
        update_slot = self._other_slot().name
        returncode, output, _seconds = self.install_bundle(bundle, self.CANDIDATE_INSTALL_TIMEOUT_SECONDS)
        with invalid_if(f"the update did not install, so there was nothing to fall back from: {output}"):
            assert returncode == 0
        _order, attempts = self.boot_order()
        boots, read_before = self._journal_boot_ids()
        self._board.restart_with("systemctl reboot", within=_FALLBACK_WAIT_SECONDS)
        _order, attempts_left = self.boot_order()
        failed = attempts[update_slot] - attempts_left[update_slot]
        with invalid_if("the update was never tried: no attempt to start it was used"):
            assert failed >= 1
        if starts:
            with invalid_if("the update did not start once for each failed attempt"):
                # journalctl lists boot ids without the dashes /proc/sys/kernel/random/boot_id has
                after, read_after = self._journal_boot_ids()
                started = after - boots - {self._board.boot_id().replace("-", "")}
                assert len(started) == failed, (
                    f"{len(started)} boots for {failed} attempts; "
                    f"before the restart {read_before}; after it {read_after}"
                )
        return failed

    def _other_slot(self) -> Slot:
        """Read which slot the board does not run.

        Returns:
            The slot.
        """
        status = self.rauc_status()
        others = [slot for entry in status["slots"] for slot in entry.values() if slot["state"] != "booted"]
        assert others, f"no slot other than the booted one in rauc status: {status!r}"
        return Slot(others[0]["bootname"], others[0]["device"])

    def _other_slot_can_start(self) -> bool:
        """Whether the slot the board does not run has attempts left.

        Returns:
            True if it does.
        """
        _order, attempts_left = self.boot_order()
        return attempts_left[self._other_slot().name] > 0

    def _backup_attempts_left(self, slot: str) -> int | None:
        """Read the attempts left the boot script saved for `slot` in the backup sector at the last start.

        Args:
            slot: the slot's bootname.

        Returns:
            The attempts left; None if the card holds no backup.
        """
        variables = dict(line.split("=", 1) for line in self._board.run(_BACKUP_CMD, check=True).stdout)
        attempts_left = variables.get(f"BOOT_{slot}_LEFT")
        return None if attempts_left is None else int(attempts_left)

    def _install_candidate(self) -> None:
        """Install the candidate into the slot not booted; an assertion fails if it does not install."""
        returncode, output, _seconds = self.install_bundle(
            self.bundles.candidate, self.CANDIDATE_INSTALL_TIMEOUT_SECONDS
        )
        assert returncode == 0, f"installing the candidate returned {returncode}: {output}"

    def _journal_boot_ids(self) -> tuple[set[str], str]:
        """Read the boot ids in the board's journal, and what the read saw.

        Returns:
            The boot ids, without dashes, and a line saying how many the read listed, what journalctl
            printed to stderr, the board's uptime and the journal directory's files just after it.
        """
        result = self._board.run("journalctl --list-boots -o json", check=True, timeout=None)
        ids = {boot["boot_id"] for boot in json.loads("\n".join(result.stdout))}
        state = self._board.run(
            "cut -d' ' -f1 /proc/uptime; mountpoint /data; ls /var/log/journal/*/ | wc -l; df -h /data | tail -n 1",
            timeout=None,
        )
        return ids, f"listed {len(ids)}, stderr {result.stderr}, then {' | '.join(state.stdout + state.stderr)}"

    def _is_writing(self, installing: Future, device: str, since: int) -> bool:
        """Whether an install still running is copying the image into `device`, written to since `since`.

        Args:
            installing: the install.
            device: the slot's device.
            since: the device's sectors written before the install began.

        Returns:
            True if RAUC reports its copy step and the device's written-sector count has risen; an
            assertion fails if the install has ended.
        """
        assert not installing.done(), f"the install ended: {installing.result()[:2]}"
        step, written = self._write_progress(device)
        return step.startswith(_COPY_STEP) and written > since

    def _sectors_written(self, device: str) -> int:
        """Read the sectors written so far to `device`.

        Args:
            device: the slot's device.

        Returns:
            The count.
        """
        stat = self._board.run(f"cat {self._stat_path(device)}", check=True).text
        return int(stat.split()[_STAT_SECTORS_WRITTEN])

    @staticmethod
    def _stat_path(device: str) -> str:
        """Name the file that holds a device's I/O counters.

        Args:
            device: the device.

        Returns:
            The path.
        """
        return f"/sys/class/block/{os.path.basename(device)}/stat"

    def _write_progress(self, device: str) -> tuple[str, int]:
        """Read RAUC's install step and the sectors written so far to `device`.

        Args:
            device: the slot's device.

        Returns:
            The step's message, and the sectors written.

        Raises:
            ExecutionError: the read failed, which `Board.seconds_until` takes as a read that does not hold.
        """
        read = self._board.run(f"{_PROGRESS_CMD} && cat {self._stat_path(device)}")
        step = re.fullmatch(r'\(isi\) \d+ "(.*)" \d+', read.stdout[0].strip()) if len(read.stdout) == 2 else None
        if step is None:
            raise ExecutionError(_PROGRESS_CMD, read.stdout, read.stderr)
        return step[1], int(read.stdout[1].split()[_STAT_SECTORS_WRITTEN])

    def _restore_candidate(self, candidate: "CandidateBundles") -> None:
        """Put the board back on the candidate unless it runs it and will boot it next.

        Args:
            candidate: the candidate the board started the test on.
        """
        order, _attempts_left = self.boot_order()
        if self.running_bundle() == candidate.hash and order[0] == self.rauc_status()["booted"]:
            return
        self._install_candidate()
        self._board.restart_with("systemctl reboot")
