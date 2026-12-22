"""The shipped slot library holds the one definition of a good slot and of an image that reached the network."""

from pathlib import Path
from typing import NamedTuple

import pytest
from slot_library import Slot, SlotLibrary

READ_SLOTS = """read_rauc
find_slots
printf '%s\\n' "$booted_name" "$booted_hash" "$booted_status" "$fallback" "$fallback_hash"
"""


class Slots(NamedTuple):
    """What `find_slots` sets.

    Attributes:
        booted_name: the booted slot's bootname.
        booted_hash: its bundle hash.
        booted_status: its boot status.
        fallback: the bootname of a good slot other than the booted one.
        fallback_hash: that slot's bundle hash.
    """

    booted_name: str
    booted_hash: str
    booted_status: str
    fallback: str
    fallback_hash: str


class TestKioskSlots:
    """kiosk-slots.sh, sourced as both of its users source it."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Place the library at its installed path under `tmp_path`, with `rauc` mocked.

        Args:
            tmp_path: the stand-in board root.
        """
        self.slots = SlotLibrary(tmp_path)
        assert not self.slots.left, f"the library names board paths the rewrite does not move: {self.slots.left}"

    @pytest.mark.parametrize(
        ("listed", "expected"),
        [
            pytest.param(
                [Slot("A", "booted", "good", "hA"), Slot("B", "inactive", "good", "hB")],
                Slots("A", "hA", "good", "B", "hB"),
                id="booted-good-other-good",
            ),
            pytest.param(
                [Slot("A", "booted", "good", "hA"), Slot("B", "inactive", "bad", "hB")],
                Slots("A", "hA", "good", "", ""),
                id="booted-good-other-bad",
            ),
            pytest.param(
                [Slot("A", "booted", "bad", "hA"), Slot("B", "inactive", "good", "hB")],
                Slots("A", "hA", "bad", "B", "hB"),
                id="booted-bad-other-good",
            ),
            pytest.param(
                [Slot("A", "booted", "good", "hA"), Slot("B", "inactive", "good", None)],
                Slots("A", "hA", "good", "B", ""),
                id="missing-hash-not-inherited",
            ),
        ],
    )
    def test_the_slots_are_read(self, listed: list[Slot], expected: Slots) -> None:
        """The booted slot and the good fallback are read from RAUC's status, each field from its own slot.

        Args:
            listed: the slots `rauc status` lists.
            expected: what `find_slots` must set from them.
        """
        self.slots.write_status(listed)

        read = Slots(*self.slots.source(READ_SLOTS))

        assert read == expected, f"find_slots set {read}; RAUC lists {listed}"

    def test_rauc_unreadable_is_told(self) -> None:
        """A failed `rauc status` is reported, and none of its output reaches the shell."""
        self.slots.write_status(None)

        returned, slot_list = self.slots.source('read_rauc\necho $?\necho "${RAUC_SLOTS-unset}"')

        assert returned != "0", "read_rauc returned 0 with rauc failing"
        assert slot_list == "unset", f"read_rauc set RAUC_SLOTS to {slot_list!r} from a failed rauc"

    @pytest.mark.parametrize(
        ("proof", "slot_hash", "expected"),
        [
            pytest.param("hA", "hA", True, id="proof-holds-the-hash"),
            pytest.param("old", "hA", False, id="stale-proof"),
            pytest.param(None, "hA", False, id="no-proof"),
            pytest.param("", "", False, id="flashed-slot-empty-hash"),
        ],
    )
    def test_a_slot_is_proven(self, proof: str | None, slot_hash: str, expected: bool) -> None:
        """A slot is proven only when its proof holds its own, non-empty bundle hash.

        Args:
            proof: the hash slot A's proof holds; `None` for no proof.
            slot_hash: slot A's bundle hash.
            expected: whether slot A is proven.
        """
        if proof is not None:
            self.slots.prove("A", proof)

        proven = self.slots.source(f'proven A "{slot_hash}"\necho $?') == ["0"]

        assert proven == expected, f"proven A {slot_hash!r} with proof {proof!r} is {proven}, want {expected}"

    @pytest.mark.parametrize(
        ("slot_hash", "written", "expected_proven"),
        [
            pytest.param("hA", b"hA\n", True, id="hash-recorded"),
            pytest.param("", None, False, id="empty-hash-records-nothing"),
        ],
    )
    def test_the_proof_is_written_where_it_is_read(
        self, slot_hash: str, written: bytes | None, expected_proven: bool
    ) -> None:
        """The proof's path and format on /data, which persist across image updates, are the ones `proven` reads.

        Args:
            slot_hash: the bundle hash recorded for slot A.
            written: the bytes slot A's proof file must hold; `None` for no file.
            expected_proven: whether slot A is proven afterwards.
        """
        proof = self.slots.proof_dir / "reached.A"

        returned, proven = self.slots.source(
            f'record_reached A "{slot_hash}"\necho $?\nproven A "{slot_hash}"\necho $?'
        )
        recorded = proof.read_bytes() if proof.exists() else None

        assert returned == "0", f"record_reached A {slot_hash!r} returned {returned}"
        assert recorded == written, f"record_reached A {slot_hash!r} left reached.A as {recorded!r}, want {written!r}"
        assert (proven == "0") == expected_proven, f"proven A {slot_hash!r} after recording it returned {proven}"
