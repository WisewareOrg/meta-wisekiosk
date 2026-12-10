"""Diagnostics: when the page's long frames fall, against when its DOM changes and what changed.

Runs the replayed page as TST009 does. Through the inspector it installs a frame loop that keeps each frame
interval of TST009's cutoff or longer with its page time, and a `MutationObserver` that keeps each DOM change batch
with its page time and the element that changed. After TST009's window it reads both back; they span the
page time before the window opens as well. It judges nothing; it records the two timelines so a stall can
be matched to the update that preceded it. The window's stall count is taken with this instrumentation running
and its overhead unmeasured, so it is not comparable to TST009's bound.

Outside the regression suite: it puts the board behind the replay and turns the inspector on for the run, as
TST009 does, and its cleanup undoes both, so it runs by hand on a running board, through the bench driver:

    bench test --board <board> --skip-build <ref> -- tests/diagnostics -k stall_timeline -rP
"""

import json
from collections.abc import Callable

from board import Board
from board.app import STALL_CUTOFF_MS
from replay import CARDS4_LIVE, replaying

# the most DOM change batches kept, the latest, so the record stays a size a property carries
_BATCHES_KEPT = 600
_INSTALL = """(cutoffMs) => {
    window.__long = [];
    window.__dom = [];
    let last = performance.now();
    const frame = (t) => {
        if (t - last >= cutoffMs) window.__long.push([Math.round(last), Math.round(t - last)]);
        last = t;
        requestAnimationFrame(frame);
    };
    requestAnimationFrame(frame);
    const label = (n) => {
        const e = n.nodeType === 1 ? n : n.parentElement;
        if (!e) return '?';
        const c = e.closest('[data-pwt-card], [data-clock], [data-weather], [data-region]');
        const at = c ? [...c.attributes].map((a) => a.name).filter((a) => a.startsWith('data-')).join(' ') : 'body';
        const cls = typeof e.className === 'string' && e.className ? '.' + e.className.split(' ')[0] : '';
        return at + '>' + e.nodeName.toLowerCase() + cls;
    };
    new MutationObserver((records) => {
        const t = Math.round(performance.now());
        const seen = new Map();
        for (const r of records) {
            const k = label(r.target) + ':' + r.type + (r.attributeName ? '=' + r.attributeName : '');
            seen.set(k, (seen.get(k) || 0) + 1);
        }
        window.__dom.push([t, Object.fromEntries(seen)]);
    }).observe(document.body, { subtree: true, childList: true, attributes: true, characterData: true });
    return Math.round(performance.now());
}"""
_READ = f"""({{
    now: Math.round(performance.now()),
    long: window.__long,
    dom_total: window.__dom.length,
    dom: window.__dom.slice(-{_BATCHES_KEPT}),
}})"""


@replaying(CARDS4_LIVE)
def test_stall_timeline(board: Board, record_property: Callable[[str, object], None]) -> None:
    """Long frames and DOM changes from page-complete to the window's end, each with its page time.

    Args:
        board: the board under test.
        record_property: records the window's stall count, the long frames, and the last 600 DOM change batches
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
    assert isinstance(timeline["dom"], list), (
        f"the instrumentation did not survive the window: dom reads {timeline['dom']!r}, not a list"
    )
    record_property("stalls", stalls)
    record_property("read_at", timeline["now"])
    record_property("long", json.dumps(timeline["long"]))
    record_property("dom_total", timeline["dom_total"])
    record_property("dom", json.dumps(timeline["dom"]))
