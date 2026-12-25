"""Target suite: after a power cut at any moment, the appliance starts by itself on the image it should."""

from collections.abc import Callable

import pytest
from board import Board
from board_base import NEEDS_POWER_SWITCH, BoardTest

# TST043: more times in a row than the three failed starts that undo an image update
FOUR_STARTS_CUT_SHORT = (8, 12, 16, 20)


@pytest.mark.periodic
@pytest.mark.sends_update
@NEEDS_POWER_SWITCH
class TestPowerCut(BoardTest):
    """The power is cut without warning and restored, with nobody at the panel.

    The rows are in the order they run, so each starts from the state the last one left.
    """

    @pytest.mark.parametrize(
        ("requirement", "slot", "older_image", "cut"),
        [
            pytest.param("TST044", "A", True, lambda board: board.cut_power(), id="TST044-running-A"),
            pytest.param(
                "TST044",
                "A",
                True,
                lambda board: board.cut_power(restarting=True, after=1),
                id="TST044-shutting-down-A",
            ),
            pytest.param(
                "TST043", "A", True, lambda board: board.cut_power(restarting=True, after=10), id="TST043-once-A"
            ),
            pytest.param(
                "TST043",
                "A",
                True,
                lambda board: board.cut_power(starts_cut_short=FOUR_STARTS_CUT_SHORT),
                id="TST043-in-a-row-A",
            ),
            pytest.param(
                "TST003",
                "A",
                True,
                lambda board: board.updates.cut_power_during_install(board.updates.torn_settings),
                id="TST003-beginning-A",
            ),
            pytest.param(
                "TST003",
                "A",
                True,
                lambda board: board.updates.cut_power_during_install(board.updates.copying),
                id="TST003-middle-A",
            ),
            pytest.param("TST044", "B", True, lambda board: board.cut_power(after=60), id="TST044-running-B"),
            pytest.param(
                "TST044",
                "B",
                True,
                lambda board: board.cut_power(restarting=True, after=3),
                id="TST044-shutting-down-B",
            ),
            pytest.param(
                "TST043", "B", True, lambda board: board.cut_power(restarting=True, after=18), id="TST043-once-B"
            ),
            pytest.param(
                "TST043",
                "B",
                True,
                lambda board: board.cut_power(starts_cut_short=FOUR_STARTS_CUT_SHORT),
                id="TST043-in-a-row-B",
            ),
            pytest.param(
                "TST003",
                "B",
                True,
                lambda board: board.updates.cut_power_during_install(board.updates.torn_settings),
                id="TST003-beginning-B",
            ),
            pytest.param(
                "TST003",
                "B",
                True,
                lambda board: board.updates.cut_power_during_install(board.updates.copying),
                id="TST003-middle-B",
            ),
            pytest.param(
                "TST043",
                "B",
                False,
                lambda board: board.cut_power(restarting=True, after=28),
                id="TST043-once-B-no-older-image",
            ),
            pytest.param(
                "TST043",
                "B",
                False,
                lambda board: board.cut_power(starts_cut_short=FOUR_STARTS_CUT_SHORT),
                id="TST043-in-a-row-B-no-older-image",
            ),
            pytest.param(
                "TST043",
                "A",
                False,
                lambda board: board.cut_power(restarting=True, after=10),
                id="TST043-once-A-no-older-image",
            ),
            pytest.param(
                "TST043",
                "A",
                False,
                lambda board: board.cut_power(starts_cut_short=FOUR_STARTS_CUT_SHORT),
                id="TST043-in-a-row-A-no-older-image",
            ),
        ],
    )
    def test_keeps_its_image(
        self, requirement: str, slot: str, older_image: bool, cut: Callable[[Board], float]
    ) -> None:
        """Cut the power of a board whose image has started successfully; it is back within 60 s on that image.

        The slot tells which image started: the older image is usually the same build.

        Args:
            requirement: the item.
            slot: the slot the board runs.
            older_image: whether the other slot holds an image able to start.
            cut: the moment of the cut; returns the instant power last began to return.
        """
        self.record(requirement=requirement)
        self.board.updates.run_in(slot, older_image=older_image)

        power_returned = cut(self.board)
        back_s = self.board.seconds_until(self.board.opens_a_shell, since=power_returned)
        runs = self.board.updates.booted_slot()

        self.record(back_s=back_s, runs=runs, reset_cause=self.board.reset_cause())
        assert back_s <= 60, f"a remote shell opened after {back_s} s; {requirement}'s bound is 60 s"
        assert runs == slot, f"the board runs slot {runs}, not {slot}, which it ran before the cut"

    @pytest.mark.parametrize(
        ("requirement", "slot", "cut"),
        [
            pytest.param(
                "TST003, TST045",
                "A",
                lambda board: (board.updates.cut_power_after_install(), {}),
                id="TST003-TST045-installed-from-A",
            ),
            pytest.param(
                "TST003, TST045",
                "B",
                lambda board: (board.updates.cut_power_after_install(), {}),
                id="TST003-TST045-installed-from-B",
            ),
            pytest.param(
                "TST045",
                "A",
                lambda board: board.updates.cut_power_before_the_mark(0.6),
                id="TST045-first-start-from-A",
            ),
            pytest.param(
                "TST045",
                "B",
                lambda board: board.updates.cut_power_before_the_mark(0.9),
                id="TST045-about-to-be-marked-good-from-B",
            ),
        ],
    )
    def test_starts_either_image(
        self, requirement: str, slot: str, cut: Callable[[Board], tuple[float, dict[str, object]]]
    ) -> None:
        """Cut the power once an update is installed whole, before its first successful start; it is back within 60 s.

        The card holds the update and the image before it, and either may start.

        Args:
            requirement: the items.
            slot: the slot the board runs before the update.
            cut: installs the update and cuts the power; returns the instant power began to return, and the
                record's properties that tell the moment.
        """
        self.record(requirement=requirement)
        self.board.updates.run_in(slot)

        power_returned, moment = cut(self.board)
        self.record(**moment)
        back_s = self.board.seconds_until(self.board.opens_a_shell, since=power_returned)

        self.record(back_s=back_s, runs=self.board.updates.booted_slot(), reset_cause=self.board.reset_cause())
        assert back_s <= 60, f"a remote shell opened after {back_s} s; the bound is 60 s"
