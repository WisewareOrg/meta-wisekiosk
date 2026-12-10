"""Diagnostics: how much of each long frame is the page's own script, and how much is the engine.

Runs the replayed page as TST009 does. Through the inspector it wraps the page's `queueMicrotask`, where
Svelte flushes its updates, and `requestAnimationFrame`, where the marquee measures its columns, so each
callback of 2 ms or longer is kept with its page time and duration. A frame loop keeps each frame interval of
TST009's cutoff or longer. After TST009's window it reads all three back; they span the page time before the
window opens as well. It judges nothing; a long frame's time outside the callbacks inside it is the engine's
own style, layout and paint. The window's stall count is taken with the wrapped callbacks and the frame loop
running and their overhead unmeasured, so it is not comparable to TST009's bound.

Outside the regression suite: it puts the board behind the replay and turns the inspector on for the run, as
TST009 does, and its cleanup undoes both, so it runs by hand on a running board, through the bench driver:

    bench test --board <board> --skip-build <ref> -- tests/diagnostics -k update_cost -rP
"""

import json
from collections.abc import Callable

from board import Board
from board.app import STALL_CUTOFF_MS
from replay import CARDS4_LIVE, replaying

# the most timed callbacks kept, the latest, so the record stays a size a property carries
_CALLS_KEPT = 1500
_INSTALL = """(cutoffMs) => {
    window.__long = [];
    window.__calls = [];
    let last = performance.now();
    const timed = (kind, fn) => function (...args) {
        const s = performance.now();
        try {
            return fn.apply(this, args);
        } finally {
            const d = performance.now() - s;
            if (d >= 2) window.__calls.push([Math.round(s), Math.round(d), kind]);
        }
    };
    const qm = window.queueMicrotask.bind(window);
    window.queueMicrotask = (fn) => qm(timed('micro', fn));
    const raf = window.requestAnimationFrame.bind(window);
    window.requestAnimationFrame = (fn) => raf(timed('raf', fn));
    const frame = (t) => {
        if (t - last >= cutoffMs) window.__long.push([Math.round(last), Math.round(t - last)]);
        last = t;
        raf(frame);
    };
    raf(frame);
    return Math.round(performance.now());
}"""
_READ = f"""({{
    now: Math.round(performance.now()),
    long: window.__long,
    calls_total: window.__calls.length,
    calls: window.__calls.slice(-{_CALLS_KEPT}),
}})"""


@replaying(CARDS4_LIVE)
def test_update_cost(board: Board, record_property: Callable[[str, object], None]) -> None:
    """Long frames, and the page's callbacks of 2 ms or longer, from page-complete to the window's end.

    Args:
        board: the board under test.
        record_property: records the window's stall count, the long frames, and the last 1500 timed callbacks
            with their total.
    """
    board.app.run_replayed_page_to_complete()
    record_property("installed_at", board.app.inspector.evaluate(f"({_INSTALL})({STALL_CUTOFF_MS})"))
    stalls = board.app.motion_window_stalls()
    timeline = board.app.inspector.evaluate(_READ)
    assert isinstance(timeline, dict)
    assert isinstance(timeline["long"], list), (
        f"the instrumentation did not survive the window: long reads {timeline['long']!r}, not a list"
    )
    assert isinstance(timeline["calls"], list), (
        f"the instrumentation did not survive the window: calls reads {timeline['calls']!r}, not a list"
    )
    record_property("stalls", stalls)
    record_property("read_at", timeline["now"])
    record_property("long", json.dumps(timeline["long"]))
    record_property("calls_total", timeline["calls_total"])
    record_property("calls", json.dumps(timeline["calls"]))
