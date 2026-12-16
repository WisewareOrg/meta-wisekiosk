"""Target suite: the logs of a start are deleted by cap cleanup no sooner than any older log."""

from collections.abc import Callable

import pytest
from board import Board
from board.system.start_logs import StartMarker
from board_base import NEEDS_POWER_SWITCH, BoardTest, case


def _power_cut_after_newest_log(board: Board) -> StartMarker:
    """TST038's stimulus: the newest log file newer than the last scheduled clock save, then a power cut.

    Args:
        board: the board under test.

    Returns:
        The marker and the boot it was logged in.
    """
    board.system.save_clock_behind_newest_log()
    return board.system.restart_logging_marker(power_cut=True)


class TestStartLogsDeletedInOrder(BoardTest):
    """The board's log keeps what a start logged early, for as long as it keeps older logs."""

    @pytest.mark.parametrize(
        ("requirement", "restart"),
        [
            case("TST037", lambda board: board.system.restart_logging_marker(power_cut=False)),
            case("TST038", lambda board: _power_cut_after_newest_log(board), marks=[NEEDS_POWER_SWITCH]),
        ],
    )
    def test_start_marker_deleted_no_sooner_than_older_logs(
        self, requirement: str, restart: Callable[[Board], StartMarker]
    ) -> None:
        """A marker logged early in a start is deleted by cap cleanup no sooner than any log older than it.

        Args:
            requirement: the item.
            restart: the item's stimulus: restart the board, or cut its power, and log the marker early in the
                start that follows.
        """
        self.record(requirement=requirement)

        start = restart(self.board)
        order = self.board.system.cleanup_order(start)

        self.record(
            marker=start.marker,
            marker_deleted_at_step=order.marker_deleted_at,
            older_logs_gone_at_step=order.older_logs_gone_at,
            snapshot_files=order.snapshot_files,
            clock_at_timesyncd_start_behind_s=round(self.board.system.clock_at_timesyncd_start_behind_s(), 1),
        )
        assert order.marker_outlasts_older_logs(), (
            f"the marker went at step {order.marker_deleted_at} while a log of an earlier boot remained until "
            f"step {order.older_logs_gone_at}"
        )
