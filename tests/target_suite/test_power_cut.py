"""Target suite: a power cut never moves the appliance off an image that has started successfully."""

from collections.abc import Callable

import pytest
from board import Board
from board_base import NEEDS_POWER_SWITCH, BoardTest, case

# the seconds of power each start gets. With the full start after them that is six power-ons: were a power-on
# counted, the sixth would use up a good image's tries. Each is cut after the boot script has counted the start and
# before the image is marked good, which gives it its tries back.
STARTS_CUT_SHORT = (8, 10, 12, 14, 16)


class TestPowerCut(BoardTest):
    """The power is cut without warning and restored, with nobody at the panel."""

    @pytest.mark.periodic
    @pytest.mark.sends_update
    @NEEDS_POWER_SWITCH
    @pytest.mark.parametrize(
        ("requirement", "cut"),
        [
            case("TST043", lambda board: board.cut_power(starts_cut_short=STARTS_CUT_SHORT)),
            case("TST047", lambda board: board.updates.cut_power_with_settings_spoiled()),
        ],
    )
    def test_keeps_its_image(self, requirement: str, cut: Callable[[Board], float]) -> None:
        """Cut the power to a board on an image that worked; it is back within 60 s, on the same image.

        The board runs slot B, because one that loses its slot settings starts slot A.

        Args:
            requirement: the item.
            cut: cuts the power and restores it, returning the host `time.monotonic()` at which it returned.
        """
        self.record(requirement=requirement)
        self.board.updates.run_in("B")

        power_returned = cut(self.board)
        back_s = self.board.seconds_until(self.board.opens_a_shell, since=power_returned)
        runs = self.board.updates.rauc_status()["booted"]

        self.record(back_s=back_s, runs=runs)
        assert back_s <= 60, f"a remote shell opened after {back_s} s; {requirement}'s bound is 60 s"
        assert runs == "B", f"the board runs slot {runs}, not B, which it ran before the power was cut"
