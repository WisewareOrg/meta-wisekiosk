"""Target suite: an image that worked and then breaks gives way to the other image on the card."""

from typing import Literal

import pytest
from board_base import BoardTest


class TestBrokenImage(BoardTest):
    """The image the appliance runs breaks, with a working one in the other slot and nobody at the panel."""

    @pytest.mark.periodic
    @pytest.mark.sends_update
    @pytest.mark.parametrize("fault", ["crash", "wifi"], ids=["crashes", "no_wifi"])
    def test_leaves_an_image_that_breaks(self, fault: Literal["crash", "wifi"]) -> None:
        """TST046: make every start of the image in slot A fail, and restart once; the board changes to slot B.

        The image that breaks is in slot A because a board that loses its boot settings starts slot A: only a
        change to slot B shows that the failed starts caused it.

        Args:
            fault: how its starts fail.
        """
        self.record(requirement="TST046")
        self.board.updates.run_in("A")
        self.board.system.failing_start.fail_starts(fault)

        failed_starts = self.board.system.failing_start.restart_until_one_works()
        fell_back_to = self.board.updates.rauc_status()["booted"]

        self.record(failed_attempts=failed_starts.count, fell_back_to=fell_back_to)
        assert fell_back_to == "B", f"the board still runs slot A, whose image failed {failed_starts.count} starts"
        assert failed_starts.count <= 6, f"{failed_starts.count} failed starts; TST046's bound is 6"
        assert failed_starts.gave_up == 0, (
            f"the test's own give-up, not the appliance, ended {failed_starts.gave_up} of the failed starts"
        )
