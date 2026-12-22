"""The shipped slot library holds the one definition of a good slot and of an image that reached the network."""

from pathlib import Path
from types import EllipsisType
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

    @pytest.mark.parametrize(
        ("listed", "proofs", "expected"),
        [
            pytest.param(
                [Slot("A", "booted", None, "hA"), Slot("B", "inactive", "good", "hB")],
                (("A", "hA"), ("B", "hB")),
                True,
                id="every-slot-proven-one-good",
            ),
            pytest.param(
                [Slot("A", "booted", None, "hA"), Slot("B", "inactive", "good", "hB")],
                (("A", "hA"),),
                False,
                id="a-slot-unproven",
            ),
            pytest.param(
                [Slot("A", "booted", "bad", "hA"), Slot("B", "inactive", "bad", "hB")],
                (("A", "hA"), ("B", "hB")),
                False,
                id="every-slot-proven-none-good",
            ),
            pytest.param([], (), False, id="no-slot-listed"),
        ],
    )
    def test_all_slots_are_proven(
        self, listed: list[Slot], proofs: tuple[tuple[str, str], ...], expected: bool
    ) -> None:
        """Wherever U-Boot boots next is proven only when RAUC lists a slot, one is good, and every one is proven.

        Args:
            listed: the slots `rauc status` lists.
            proofs: each slot's bootname and the hash its proof holds.
            expected: whether `all_slots_proven` succeeds.
        """
        self.slots.write_status(listed)
        for bootname, bundle_hash in proofs:
            self.slots.prove(bootname, bundle_hash)

        succeeded = self.slots.source("read_rauc\nfind_slots\nall_slots_proven\necho $?") == ["0"]

        assert succeeded == expected, f"all_slots_proven is {succeeded} for {listed} with proofs {proofs}"

    @pytest.mark.parametrize(
        ("count", "call", "succeeds", "printed", "left"),
        [
            pytest.param(None, "restart_count", True, "0", ..., id="read-no-file"),
            pytest.param(3, "restart_count", True, "3", ..., id="read-a-count"),
            pytest.param("unreadable", "restart_count", False, ..., ..., id="read-a-directory"),
            pytest.param("", "restart_count", False, ..., ..., id="read-an-empty-file"),
            pytest.param(None, "count_restart", True, ..., "1", id="add-to-no-file"),
            pytest.param(4, "count_restart", True, ..., "5", id="add-to-a-count"),
            pytest.param("unwritable", "count_restart", False, ..., ..., id="add-with-the-directory-a-file"),
            pytest.param(3, "clear_restarts", True, ..., None, id="clear-a-count"),
            pytest.param(None, "clear_restarts", True, ..., ..., id="clear-no-file"),
        ],
    )
    def test_the_restart_count(
        self,
        count: int | str | None,
        call: str,
        succeeds: bool,
        printed: str | EllipsisType,
        left: str | None | EllipsisType,
    ) -> None:
        """The restart count reads a missing file as 0 and a count it cannot tell as an error, and is kept on /data.

        Args:
            count: the count arranged on /data before the call, as `SlotLibrary.set_count` takes it.
            call: the library function run.
            succeeds: whether it returns 0.
            printed: what it prints; `...` when its output is not part of the row.
            left: the count file's text afterwards, `None` for no file; `...` when it is not part of the row.
        """
        self.slots.set_count(count)
        count_file = self.slots.proof_dir / "wifi-restarts"

        returned, *output = self.slots.source(f'out=$({call})\necho $?\nprintf "%s\\n" "$out"')

        assert (returned == "0") == succeeds, f"{call} with count {count!r} returned {returned}"
        if printed is not ...:
            assert output == [printed], f"{call} with count {count!r} printed {output}, want {printed!r}"
        if left is not ...:
            recorded = count_file.read_text().strip() if count_file.exists() else None
            assert recorded == left, f"{call} with count {count!r} left the count as {recorded!r}, want {left!r}"
