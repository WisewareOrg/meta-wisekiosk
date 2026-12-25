"""Target suite: an image that worked and then breaks gives way to the other image on the card."""

from typing import Literal

import pytest
from board_base import BoardTest


@pytest.mark.periodic
@pytest.mark.sends_update
class TestBrokenImage(BoardTest):
    """The image the appliance runs breaks, with a working one in the other slot and nobody at the panel."""

    @pytest.mark.parametrize("fault", ["crash", "wifi"], ids=["crashes", "no_wifi"])
    @pytest.mark.parametrize("slot", ["A", "B"])
    def test_leaves_an_image_that_breaks(self, slot: str, fault: Literal["crash", "wifi"]) -> None:
        """TST046: make every start of the image fail, and restart once; the board changes to its other image.

        Args:
            slot: the slot the board runs.
            fault: how its starts fail.
        """
        self.record(requirement="TST046")
        self.board.updates.run_in(slot, older_image=True)
        self.board.system.failing_start.fail_starts(fault)

        failed_starts = self.board.system.failing_start.restart_until_one_works()
        fell_back_to = self.board.updates.booted_slot()

        self.record(
            failed_attempts=len(failed_starts),
            fell_back_to=fell_back_to,
            reset_causes=",".join(start.reset_cause for start in failed_starts),
        )
        assert fell_back_to != slot, f"the board still runs slot {slot}, whose image failed {len(failed_starts)} starts"
        assert len(failed_starts) <= 6, f"{len(failed_starts)} failed starts; TST046's bound is 6"
        gave_up = [number for number, start in enumerate(failed_starts, 1) if start.gave_up]
        assert not gave_up, f"the test's own give-up, not the appliance, ended failed starts {gave_up}"
