"""Starts of the board that fail: its WiFi chip fails before it joins its network, or its kernel crashes."""

from pathlib import Path
from typing import TYPE_CHECKING, Literal, NamedTuple

from board.part import Part, invalid_if
from board.unit import Unit

if TYPE_CHECKING:
    from board import Board

_SRC = Path(__file__).resolve().parent / "failing-start.sh"
_SCRIPT = "/data/test-failing-start.sh"
_RECORD = "/data/test-failing-start.record"
_UNIT = "test-failing-start.service"
_GIVE_UP_UNIT = "test-failing-start-give-up"
_NEVER_WORKED = "the chip never worked in that boot"
_DID_NOT_FAIL = "the chip did not fail before the appliance joined its network"
_STARTED_AGAIN = "the chip was started again after it failed"
# TST046: more than six starts in a row
_FAILING_STARTS = 7
# each failing start lasts at most the give-up's 180 s and 60 s to go down and come up; then 300 s for the start
# that works
_GIVE_WAY_WAIT_SECONDS = _FAILING_STARTS * 240 + 300


class FailedStart(NamedTuple):
    """A start the hook made fail, as its record tells it.

    Attributes:
        reset_cause: what the firmware gave as the start's cause, as `Board.reset_cause` prints it.
        gave_up: whether the hook's own give-up ended the start.
    """

    reset_cause: str
    gave_up: bool


class FailingStart(Part):
    """Starts that fail early, through a hook in /etc.

    The hook's script (`failing-start.sh`, which holds what it does) and record go on `/data`, and its unit in
    `/etc` (`Unit.install`). The script, record, unit and give-up go when the test ends, and `remove_files`
    removes what a dead run left.

    Attributes:
        GIVE_UP_SECONDS: the uptime at which the hook's give-up restarts a boot whose `wlan0` has no IPv4
            address. It is later than TST041's and TST042's bounds, and early enough that the boot after it
            answers inside `Board.restart`'s wait.
    """

    GIVE_UP_SECONDS = 180

    def __init__(self, board: "Board") -> None:
        """Bind to the board.

        Args:
            board: the board under test.
        """
        super().__init__(board)
        self._hook = Unit(board, _UNIT)

    def restart_with(self, *, whole_boot: bool) -> tuple[float, dict[str, object]]:
        """Restart the board, its next boot having the WiFi chip fail early, and read the hook's record.

        The hook runs once, at the next boot: its unit removes itself first (`Unit.removal`). The record is
        read once the board answers, so it can show a later state than the one the check is about. The check
        is invalid if the chip never worked in that boot or did not fail before the appliance joined its
        network. With `whole_boot` it is also invalid if the chip was started again after it failed: WiFi is
        the board's only interface, so the board answering in the boot the chip failed in means the chip
        started again.

        Args:
            whole_boot: whether every load of the driver in that boot fails, not only the first.

        Returns:
            The host `time.monotonic()` before the restart, from `Board.restart`, and the record's properties that
            tell the stimulus apart: `stimulus`, `real-fault` where the hook's record shows the appliance's recovery
            had already started, else `injected`.
        """
        self._arm("wifi" if whole_boot else "chip", starts=1)
        restarted_at = self._board.restart()

        booted = self._board.boot_id()
        record = next(iter(self._blocks()), {})
        with invalid_if(_DID_NOT_FAIL):
            assert record, "the hook did not run, or could not remove its unit"
            assert record.get("give_up") == "1", f"the hook could not arm its give-up: {record}"
        with invalid_if(_NEVER_WORKED):
            assert record.get("wlan0") == "1", f"wlan0 did not appear in the boot after the restart: {record}"
        stimulus = "real-fault" if record.get("recovery") == "started" else "injected"
        if stimulus == "injected":
            with invalid_if(_DID_NOT_FAIL):
                assert record.get("recovery") == "none", (
                    f"the hook could not tell whether the recovery had run: {record}"
                )
                assert record.get("rule") != "failed", f"the hook could not write its every-load rule: {record}"
                assert record.get("rc") == "0", f"removing brcmfmac_wcc returned {record.get('rc')}: {record}"
                assert record.get("wlan0_after") == "0", f"wlan0 was still there after the injection: {record}"
        if whole_boot:
            with invalid_if(_STARTED_AGAIN):
                assert booted != record["boot"], f"the board answered in the boot its chip failed in ({stimulus})"
        return restarted_at, {"stimulus": stimulus}

    def fail_starts(self, fault: Literal["crash", "wifi"]) -> None:
        """Make the image the board runs fail at each of its next seven starts, until the test ends.

        The hook's unit stays, in that image alone. From the eighth start it does nothing, so the fault ends by
        itself, and it damages no file of the image.

        Args:
            fault: `crash` crashes the kernel while it starts; `wifi` leaves the WiFi chip failed for the whole start.
        """
        self._arm(fault, starts=_FAILING_STARTS)

    def restart_until_one_works(self) -> list[FailedStart]:
        """Restart the board armed by `fail_starts`, wait with its power left on until it answers, and read the record.

        The wait outlasts all seven failing starts. The check is invalid unless a start was recorded, and every
        start recorded shows its fault took: a crash that ended it, or `wlan0` gone and kept from coming back.

        Returns:
            The starts that failed, in order.
        """
        self._board.restart_with("systemctl reboot", within=_GIVE_WAY_WAIT_SECONDS)
        blocks = self._blocks()
        with invalid_if("the image was not made to fail at every start the hook acted in"):
            assert blocks, "the hook recorded no start"
            for block in blocks:
                assert self._took(block), f"the fault did not take: {block}"
        return [FailedStart(block["reset_cause"], "gave_up" in block) for block in blocks]

    def remove_files(self) -> None:
        """Remove the hook's unit, script and record, if a run left them."""
        self._hook.remove()
        self._board.run(f"rm -f {_SCRIPT} {_RECORD}", check=True)

    def _arm(self, fault: Literal["chip", "crash", "wifi"], *, starts: int) -> None:
        """Put the hook on the board, enabled from its next start, until the test ends.

        Args:
            fault: how a start fails, as `failing-start.sh` takes it.
            starts: how many starts fail; with 1 the unit removes itself before it runs.
        """
        board = self._board
        board.put(str(_SRC), _SCRIPT)
        board.cleanup.callback(board.run, f"rm -f {_SCRIPT} {_RECORD}", check=True)
        board.cleanup.callback(board.run, f"systemctl stop {_GIVE_UP_UNIT}.timer")
        board.run(f"rm -f {_RECORD}", check=True)
        removal = f"ExecStartPre=/bin/sh -c '{self._hook.removal}'\n" if starts == 1 else ""
        self._hook.install(
            "[Unit]\n"
            "Description=Make a start of the board fail early\n"
            "DefaultDependencies=no\n"
            "RequiresMountsFor=/data\n"
            "After=systemd-remount-fs.service\n"
            "Before=wpa_supplicant.service\n"
            "[Service]\n"
            "Type=oneshot\n"
            "TimeoutStartSec=infinity\n"
            f"{removal}"
            f"ExecStart=/bin/sh {_SCRIPT} {_RECORD} {self.GIVE_UP_SECONDS} {_GIVE_UP_UNIT} {fault} {starts}\n"
            "[Install]\n"
            "WantedBy=sysinit.target\n"
        )

    def _blocks(self) -> list[dict[str, str]]:
        """Read the hook's record.

        Returns:
            One mapping per start it acted in, in order, its fields as `failing-start.sh` names them; none if there
            is no record.
        """
        blocks: list[dict[str, str]] = []
        for line in self._board.run(f"cat {_RECORD} 2>/dev/null || true", check=True).stdout:
            name, value = line.split("=", 1)
            if name == "boot":
                blocks.append({})
            blocks[-1][name] = value
        return blocks

    @staticmethod
    def _took(block: dict[str, str]) -> bool:
        """Whether a start's record shows that its fault took.

        Args:
            block: the start's fields.

        Returns:
            True if the crash was reached and the start did not outlive it, or `wlan0` was gone and the rule that keeps
            the driver from loading was written.
        """
        if block["fault"] == "crash":
            return block.get("give_up") == "1" and "survived" not in block
        return block.get("rule") == "ok" and block.get("wlan0_after") == "0"
