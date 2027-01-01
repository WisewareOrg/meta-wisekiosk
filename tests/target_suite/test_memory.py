"""Target suite: the appliance's memory use stays under its bounds over a long run."""

import math

import pytest
from board_base import BoardTest
from replay import CARDS4_LIVE, replaying

# the bound of TST014 Memory over a long run on memory in use, as a share of usable memory
USE_LIMIT = 0.80


class TestMemory(BoardTest):
    """The appliance's memory use stays under its bounds over a long run."""

    @replaying(CARDS4_LIVE)
    @pytest.mark.parametrize(
        ("period_s", "growth_limit_mb"),
        [
            pytest.param(60 * 60, 100, id="TST014", marks=pytest.mark.periodic),
            # `--soak` adds a day's run on top, whose growth is not judged
            pytest.param(24 * 3600, math.inf, id="TST014-soak", marks=pytest.mark.soak),
        ],
    )
    def test_memory_over_a_long_run(self, period_s: int, growth_limit_mb: float) -> None:
        """TST014: run with the replayed page on the panel; memory in use stays bounded, and nothing is killed for it.

        A breach is judged before anything is invalid, except that the growth is only judged on a steady run.

        Args:
            period_s: how long the run lasts.
            growth_limit_mb: the most memory in use may grow over the run, in MB.
        """
        self.record(requirement="TST014")
        replay = self.board.app.run_behind_replay()
        self.board.app.turn_the_inspector_on()
        self.board.seconds_until(self.board.app.all_cards_live)

        use = self.board.system.memory.use_over(period_s)

        self.record(
            period_s=period_s,
            peak_use=use.peak_use,
            peak_use_max=USE_LIMIT,
            growth_mb=use.growth_mb,
            growth_mb_max=growth_limit_mb,
            memory_kills=use.kills,
        )
        assert not use.kills, f"a process was killed for memory at uptime {use.kills[0]:.0f} s"
        peak_use = use.confirm_readable()
        assert peak_use < USE_LIMIT, f"memory in use reached {peak_use:.1%} of usable; TST014's bound is {USE_LIMIT:.0%}"
        growth_mb = use.confirm_steady(replay)
        assert growth_mb <= growth_limit_mb, (
            f"memory in use grew {growth_mb:.0f} MB over the run; TST014's bound is {growth_limit_mb} MB"
        )
