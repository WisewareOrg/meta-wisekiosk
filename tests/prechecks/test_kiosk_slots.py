"""The shipped slot library holds the one definition of a good slot and of an image that reached the network."""

from collections.abc import Sequence
from pathlib import Path

import pytest
from slot_library import BOTH_BAD, Slot, SlotLibrary


class TestKioskSlots:
    """kiosk-slots.sh, sourced as both of its users source it."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Place the library at its installed path under `tmp_path`, with `rauc` mocked.

        Args:
            tmp_path: the scratch board root.
        """
        self.slots = SlotLibrary(tmp_path)
        assert not self.slots.left, f"the library names board paths the rewrite does not move: {self.slots.left}"

    @pytest.mark.parametrize(
        ("listed", "proofs", "snippet", "expected"),
        [
            pytest.param(
                [Slot("A", "booted", "good", "hA"), Slot("B", "inactive", "good", None)],
                (),
                'read_rauc\nfind_slots\nprintf "%s\\n" "$fallback" "$fallback_hash"',
                ["B", ""],
                id="missing-hash-not-inherited",
            ),
            pytest.param([], (("A", ""),), 'proven A ""\necho $?', ["1"], id="flashed-slot-empty-hash"),
            pytest.param(
                BOTH_BAD,
                (("A", "hA"), ("B", "hB")),
                "read_rauc\nfind_slots\nall_slots_proven\necho $?",
                ["1"],
                id="every-slot-proven-none-good",
            ),
        ],
    )
    def test_the_slot_rules_hold_where_no_consumer_runs_them(
        self, listed: Sequence[Slot], proofs: tuple[tuple[str, str], ...], snippet: str, expected: list[str]
    ) -> None:
        """A slot's fields are its own, a slot with no bundle hash is never proven, and proof needs a good slot.

        Args:
            listed: the slots `rauc status` lists.
            proofs: each slot's bootname and the hash its proof holds.
            snippet: the library calls run, ending in the output asserted.
            expected: the exact lines the snippet prints.
        """
        self.slots.write_status(listed)
        for bootname, bundle_hash in proofs:
            self.slots.prove(bootname, bundle_hash)

        printed = self.slots.source(snippet)

        assert printed == expected, f"{snippet!r} printed {printed}, want {expected}; RAUC lists {listed}"
