"""Target suite: the replayed page's motion stays within a bound of frame stalls."""

from board.app import MOTION_WINDOW_AFTER_SECONDS, MOTION_WINDOW_SECONDS, STALL_CUTOFF_MS
from board_test import BoardTest
from replay import CARDS4_LIVE, replaying


class TestMotion(BoardTest):
    """The replayed page's motion stays within a bound of frame stalls."""

    @replaying(CARDS4_LIVE)
    def test_motion_stutter(self) -> None:
        """TST009: over 320 s opening 40 s after the replayed page is complete, at most 24 frames of 250 ms or more."""
        self.record(requirement="TST009")
        self.board.app.run_behind_replay()
        self.board.app.turn_the_inspector_on()

        stalls = self.board.app.frame_stalls(
            cutoff_ms=STALL_CUTOFF_MS, window_s=MOTION_WINDOW_SECONDS, after_s=MOTION_WINDOW_AFTER_SECONDS
        )

        self.record(stalls=stalls)
        assert stalls <= 24, f"{stalls} frame intervals of {STALL_CUTOFF_MS} ms or longer; TST009's bound is 24"
