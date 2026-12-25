"""Target suite: power cuts alone never move the appliance off an image that has started successfully."""

import pytest
from board_base import NEEDS_POWER_SWITCH, BoardTest

# the seconds of power each start gets: one start more than the three tries system.conf's boot-attempts-primary
# gives an update
STARTS_CUT_SHORT = (8, 12, 16, 20)


class TestPowerCut(BoardTest):
    """The power is cut without warning and restored, with nobody at the panel."""

    @pytest.mark.periodic
    @pytest.mark.sends_update
    @NEEDS_POWER_SWITCH
    def test_keeps_its_image(self) -> None:
        """TST043: cut short more starts in a row than undo an update; the board is back in 60 s on its own image.

        The board runs slot B, because one that loses its slot settings starts slot A.
        """
        self.record(requirement="TST043")
        self.board.updates.run_in("B")

        power_returned = self.board.cut_power(starts_cut_short=STARTS_CUT_SHORT)
        back_s = self.board.seconds_until(self.board.opens_a_shell, since=power_returned)
        runs = self.board.updates.rauc_status()["booted"]

        self.record(back_s=back_s, runs=runs)
        assert back_s <= 60, f"a remote shell opened after {back_s} s; TST043's bound is 60 s"
        assert runs == "B", f"the board runs slot {runs}, not B, which it ran before the cuts"
