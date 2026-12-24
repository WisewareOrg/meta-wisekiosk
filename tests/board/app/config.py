"""The config the WiseKiosk app runs with."""

import os
from pathlib import Path

from board.part import Part, invalid_if
from board.unit import Unit

_RESTORE_SRC = Path(__file__).resolve().parents[2] / "target_suite" / "config-aside-restore.sh"
_RESTORE_SCRIPT = "/data/config/config-aside-restore"
_RESTORE_COUNTER = "/data/config/config-aside-restore.counter"
_RESTORE_UNIT = "config-aside-restore.service"


class Config(Part):
    """The config the WiseKiosk app on the board runs with, and the image default it is reseeded from.

    Attributes:
        LIVE_PATH: the live config on the board.
    """

    LIVE_PATH = "/data/config/config.json"
    _ASIDE_PATH = f"{LIVE_PATH}.aside"
    _DEFAULT_PATH = "/usr/share/wisekiosk/config.example.json"

    @property
    def _restore_cmd(self) -> str:
        """The restore script's command line, with the path of the unit it removes.

        Returns:
            The command line.
        """
        unit_path = Unit(self._board, _RESTORE_UNIT).path
        return f"/bin/sh {_RESTORE_SCRIPT} {self.LIVE_PATH} {self._ASIDE_PATH} {_RESTORE_COUNTER} {unit_path}"

    @property
    def _restore_unit_text(self) -> str:
        """The text of the unit that runs the restore script at boot.

        kiosk-provision, which seeds a missing config, is itself outside the default dependencies, in sysinit;
        so this unit is too, or its Before=kiosk-provision.service forms an ordering cycle.

        Returns:
            The unit's text.
        """
        return (
            "[Unit]\nDescription=Put back the config a test set aside\n"
            f"ConditionPathExists={_RESTORE_SCRIPT}\nDefaultDependencies=no\nRequiresMountsFor=/data\n"
            "Before=kiosk-provision.service\n"
            f"[Service]\nType=oneshot\nExecStart={self._restore_cmd}\n"
            "[Install]\nWantedBy=sysinit.target\n"
        )

    def sha256(self) -> str | None:
        """Read the sha256 of the live config.

        Returns:
            The hash, or None if the file is missing or unreadable.
        """
        return self._sha256(self.LIVE_PATH)

    def default_sha256(self) -> str | None:
        """Read the sha256 of the image default the board reseeds the live config from.

        Returns:
            The hash, or None if the file is missing or unreadable.
        """
        return self._sha256(self._DEFAULT_PATH)

    def confirm_a_loss_would_show(self, before: str | None) -> None:
        """Fail the check as invalid if the config held before a fault could not show its loss.

        Args:
            before: the live config's sha256 before the fault, None if it was missing.
        """
        with invalid_if("a loss of the board's config could not show"):
            assert shows_a_loss(before, self.default_sha256())

    def use(self, path: str | os.PathLike[str]) -> None:
        """Swap the app onto `path`'s config, and leave the instance running against it, until the test ends.

        When the test ends the browser stops, the config is unmounted, the backend restarts onto the live
        config, and the browser starts again: the backend's restart is registered before the bind mount,
        so it runs after the unmount.

        Args:
            path: the config file on the host.
        """
        app = self._board.app
        app.kiosk.stop()
        self._board.cleanup.callback(app.kiosk.start)
        self._board.cleanup.callback(self._restart_backend_and_wait)
        self._board.bind_over(path, self.LIVE_PATH)
        app.backend.restart()
        self._board.seconds_until(app.is_served)
        app.kiosk.start()
        self._board.cleanup.callback(app.kiosk.stop)

    def boot_without_config(self) -> float:
        """Restart the board holding no config: the live config set aside, put back after the test.

        The restore script goes on `/data`, its counter at 1, and its unit in `/etc`, enabled to run at boot
        before the seed: the boot after this restart skips the restore and sets the counter to 0, and the
        next boot makes it, so the config comes back without the host. `restore_set_aside` makes it when the
        test ends, before the unit is removed, and is registered once the script and the unit are there. The
        config is set aside and the board restarted in one command, so the host cannot be lost between the
        two. The check is invalid if the config was no longer aside after the restart.

        Returns:
            The host `time.monotonic()` before the restart, from `Board.restart_with`.
        """
        board = self._board
        board.put(str(_RESTORE_SRC), _RESTORE_SCRIPT)
        Unit(board, _RESTORE_UNIT).install(self._restore_unit_text)
        board.cleanup.callback(self.restore_set_aside)
        board.run(f"echo 1 > {_RESTORE_COUNTER}", check=True)
        restarted_at = board.restart_with(f"mv {self.LIVE_PATH} {self._ASIDE_PATH} && systemctl reboot")
        with invalid_if("the config was put back before the boot it was set aside for"):
            assert board.run(f"test -e {self._ASIDE_PATH}").returncode == 0
        return restarted_at

    def restore_set_aside(self) -> None:
        """Put back the config `boot_without_config` set aside, and restart the app onto it.

        Runs the restore script with its counter at 0, then restarts the backend and the browser. With no
        script on the board nothing was set aside, and nothing is done: the script is the first thing
        `boot_without_config` writes, and the last thing a restore removes.
        """
        board = self._board
        if board.run(f"test -e {_RESTORE_SCRIPT}").returncode != 0:
            return
        board.run(f"echo 0 > {_RESTORE_COUNTER} && {self._restore_cmd}", check=True)
        board.app.kiosk.stop()
        self._restart_backend_and_wait()
        board.app.kiosk.start()

    def _sha256(self, path: str) -> str | None:
        """Read the sha256 of the file `path` on the board.

        Args:
            path: the file on the board.

        Returns:
            The hash, or None if `sha256sum` returns nonzero (the file is missing or unreadable).
        """
        result = self._board.run(f"sha256sum {path}")
        if result.returncode != 0:
            return None
        return result.stdout[0].split()[0]

    def _restart_backend_and_wait(self) -> None:
        """Restart the backend and wait for the page."""
        self._board.app.backend.restart()
        self._board.seconds_until(self._board.app.is_served)


def shows_a_loss(live: str | None, default: str | None) -> bool:
    """Whether losing the live config, and reseeding the image default, would show as a change.

    Args:
        live: the live config's sha256, None if it was missing.
        default: the image default's sha256, None if it was missing.

    Returns:
        False if the board held no config, or held the image default, or the default is unreadable.
    """
    return live is not None and default is not None and live != default
