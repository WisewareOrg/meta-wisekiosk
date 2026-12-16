"""Target suite: a log written while the board is cut off from the network outlasts the older logs at cleanup."""

from collections.abc import Callable

import pytest
from board import Board
from board.network import CutOffBoot
from board_base import NEEDS_POWER_SWITCH, BoardTest, case


class TestLogKeptWhenCutOff(BoardTest):
    """The board's log keeps what a start cut off from the network wrote, for as long as it keeps older logs."""

    @pytest.mark.parametrize(
        ("requirement", "restart"),
        [
            case("TST037", lambda board: board.network.restart_cut_off(power_cut=False)),
            case("TST038", lambda board: board.network.restart_cut_off(power_cut=True), marks=[NEEDS_POWER_SWITCH]),
        ],
    )
    def test_logs_kept_from_a_time_cut_off(self, requirement: str, restart: Callable[[Board], CutOffBoot]) -> None:
        """A marker logged while cut off is deleted by cap cleanup no sooner than any log older than it.

        Args:
            requirement: the item.
            restart: the item's stimulus: cut the board off the network, take it down, and log the marker in the
                boot that follows while it is still cut off.
        """
        self.record(requirement=requirement)

        boot = restart(self.board)
        order = self.board.system.cleanup_order(boot)

        self.record(
            marker=boot.marker,
            marker_deleted_at_step=order.marker_deleted_at,
            older_logs_gone_at_step=order.older_logs_gone_at,
            snapshot_files=order.snapshot_files,
            clock_behind_at_boot_s=round(self.board.system.clock_at_timesyncd_start_behind_s(), 1),
        )
        assert order.marker_outlasts_older_logs(), (
            f"the marker went at step {order.marker_deleted_at} while a log of an earlier boot remained until "
            f"step {order.older_logs_gone_at}"
        )
