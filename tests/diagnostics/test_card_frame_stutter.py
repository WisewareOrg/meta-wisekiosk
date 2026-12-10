"""Diagnostics: TST009's frame stalls with the park cards' frame as built, and with it stripped.

Runs the replayed page as TST009 does, and before the window opens either leaves the page as built or
strips the `.card` frame (its border and rounded corners) through the inspector. The cases alternate, so
the board's drift falls on both alike. It records each window's stall count and judges nothing.

Outside the regression suite: it puts the board behind the replay and turns the inspector on for the run, as
TST009 does, and its cleanup undoes both, so it runs by hand on a running board, through the bench driver:

    bench test --board <board> --skip-build <ref> -- tests/diagnostics -k card_frame_stutter -rP
"""

from collections.abc import Callable

import pytest
from board import Board
from board.app import MOTION_WINDOW_AFTER_SECONDS, MOTION_WINDOW_SECONDS, STALL_CUTOFF_MS
from replay import CARDS4_LIVE, replaying

_STRIP_FRAME = (
    "(() => { const s = document.createElement('style');"
    " s.textContent = '.card { border: none !important; border-radius: 0 !important; }';"
    " document.head.appendChild(s); return document.querySelectorAll('.card').length; })()"
)


@pytest.mark.parametrize("frame", ["as-built", "stripped"] * 3)
@replaying(CARDS4_LIVE)
def test_card_frame_stutter(board: Board, frame: str, record_property: Callable[[str, object], None]) -> None:
    """TST009's window, with the card frame as built or stripped.

    Args:
        board: the board under test.
        frame: whether the card frame stays as built or is stripped before the window opens.
        record_property: records the case, the cards the strip reached, and the window's stall count.
    """
    board.app.run_behind_replay()
    board.app.turn_the_inspector_on()
    board.wait_for(board.app.complete_report)
    if frame == "stripped":
        record_property("cards_stripped", board.app.inspector.evaluate(_STRIP_FRAME))
    stalls = board.app.frame_stalls(
        cutoff_ms=STALL_CUTOFF_MS,
        window_s=MOTION_WINDOW_SECONDS,
        after_s=MOTION_WINDOW_AFTER_SECONDS,
    )
    record_property("frame", frame)
    record_property("stalls", stalls)
