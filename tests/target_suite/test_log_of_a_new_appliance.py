"""Target suite: a new appliance's log keeps what its start logged, across its first image update."""

import pytest
from board_base import BoardTest


class TestLogOfANewAppliance(BoardTest):
    """The log of an appliance whose log storage is as flashing its card leaves it."""

    @pytest.mark.periodic
    @pytest.mark.sends_update
    def test_log_of_a_new_appliance_kept(self) -> None:
        """TST048: a marker logged in a start, before the log storage is ready, is in the log after an image update."""
        self.record(requirement="TST048")
        candidate = self.board.updates.bundles.candidate

        marker = self.board.system.restart_with_log_storage_late()
        folder_on_storage = self.board.system.log_folder_on_storage()
        update = self.board.updates.install_and_restart(candidate)
        logged = self.board.system.log_markers()

        self.record(
            marker=marker,
            log_folder_on_storage_before_update=folder_on_storage,
            install_rc=update.returncode,
            marker_kept=marker in logged,
        )
        assert update.returncode == 0, f"the update's install returned {update.returncode}: {update.output}"
        assert update.booted_after != update.booted_before, "the board did not restart into the update"
        assert marker in logged, f"the marker {marker} is not among the log's markers after the update: {logged}"
