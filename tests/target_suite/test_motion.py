"""Target suite: the replayed page's motion stays within a bound of frame stalls."""

from board.app import STALL_CUTOFF_MS
from board_base import BoardTest
from replay import CARDS4_LIVE, replaying

# the most frame intervals of STALL_CUTOFF_MS or longer in the window: TST009
MOST_STALLS = 24


class TestMotion(BoardTest):
    """The replayed page's motion stays within a bound of frame stalls."""

    @replaying(CARDS4_LIVE)
    def test_motion_stutter(self) -> None:
        """TST009: over 320 s opening 40 s after the replayed page is complete, at most 24 frames of 250 ms or more."""
        self.record(requirement="TST009")
        self.board.app.run_replayed_page_to_complete()

        stalls = self.board.app.motion_window_stalls()

        self.record(stalls=stalls, stalls_max=MOST_STALLS)
        assert stalls <= MOST_STALLS, (
            f"{stalls} frame intervals of {STALL_CUTOFF_MS} ms or longer; TST009's bound is {MOST_STALLS}"
        )
