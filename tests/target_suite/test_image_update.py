"""Target suite: image updates the board falls back from, each starting and ending with the board on the candidate.

The bundles are copies of the candidate, edited and re-signed by the operator key. Each carries an
install-check hook that refuses unless this run's nonce is in the board's `/tmp`.
"""

import operator
from collections.abc import Callable
from pathlib import Path

import pytest
from board_base import NEEDS_POWER_SWITCH, BoardTest
from candidate_bundles import CandidateBundles


@pytest.mark.periodic
@pytest.mark.sends_update
class TestImageUpdate(BoardTest):
    """An update that cannot start, or cannot join the network, is fallen back from."""

    @pytest.mark.parametrize(
        "update",
        [
            # a board that does not restart itself after these two stays dark until its power is cut
            pytest.param(operator.attrgetter("no_kernel"), id="no_kernel", marks=NEEDS_POWER_SWITCH),
            pytest.param(operator.attrgetter("dead_kernel"), id="dead_kernel", marks=NEEDS_POWER_SWITCH),
            pytest.param(operator.attrgetter("no_init"), id="no_init"),
        ],
    )
    def test_undoes_an_update_that_cannot_start(self, update: Callable[[CandidateBundles], Path]) -> None:
        """TST023: install an update that cannot start; the board falls back to its previous build.

        That the update cannot start is shown when it is built, by `update_bundles.sh`'s checks of what it
        removed or patched.

        Args:
            update: the run's bundle whose image cannot start.
        """
        self.record(requirement="TST023")
        previous = self.board.updates.running_bundle()

        failed_attempts = self.board.updates.install_and_fall_back(update(self.board.updates.bundles), starts=False)
        fell_back_to = self.board.updates.running_bundle()

        self.record(failed_attempts=failed_attempts, fell_back_to=fell_back_to, reset_cause=self.board.reset_cause())
        assert failed_attempts <= 3, f"{failed_attempts} failed attempts to start the update; the bound is 3"
        assert fell_back_to == previous, f"the board runs bundle {fell_back_to}, not its previous {previous}"

    def test_falls_back(self) -> None:
        """TST024: install an update that cannot join the network; the board falls back, then takes a valid update."""
        self.record(requirement="TST024")
        bundles = self.board.updates.bundles
        previous = self.board.updates.running_bundle()

        failed_attempts = self.board.updates.install_and_fall_back(bundles.no_network, starts=True)
        fell_back_to = self.board.updates.running_bundle()

        self.record(failed_attempts=failed_attempts, fell_back_to=fell_back_to)
        assert failed_attempts <= 3, f"{failed_attempts} failed attempts to start the update; the bound is 3"
        assert fell_back_to == previous, f"the board runs bundle {fell_back_to}, not its previous {previous}"

        valid = self.board.updates.install_and_restart(bundles.candidate)

        self.record(valid_install_rc=valid.returncode)
        assert valid.returncode == 0, f"the valid update's install returned {valid.returncode}: {valid.output}"
        assert valid.booted_after != valid.booted_before, "the board did not restart into the valid update"
