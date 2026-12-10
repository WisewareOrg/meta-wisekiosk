"""Diagnostics: when the page's long frames fall, against when its DOM changes and what changed.

Runs the replayed page as TST009 does. Through the inspector it installs a frame loop that keeps each frame
interval of 250 ms or longer with its page time, and a `MutationObserver` that keeps each DOM change batch
with its page time and the element that changed. After TST009's window it reads both back; they span the 40 s
of page time before the window opens as well. It judges nothing; it records the two timelines so a stall can
be matched to the update that preceded it. The window's stall count is taken with this instrumentation running
and its overhead unmeasured, so it is not comparable to TST009's bound.

Outside the regression suite: it puts the board behind the replay and turns the inspector on for the run, as
TST009 does, and its cleanup undoes both, so it runs by hand on a running board, through the bench driver:

    bench test --board <board> --skip-build <ref> -- tests/diagnostics -k stall_timeline -rP
"""

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from board import Board
from labgrid import Target

_CARDS4_LIVE = Path(__file__).resolve().parent.parent / "replay" / "sets" / "cards4-live"

# the most DOM change batches kept, the latest, so the record stays a size a property carries
_BATCHES_KEPT = 600
_INSTALL = """(() => {
    window.__long = [];
    window.__dom = [];
    let last = performance.now();
    const frame = (t) => {
        if (t - last >= 250) window.__long.push([Math.round(last), Math.round(t - last)]);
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
})()"""
_READ = f"""({{
    now: Math.round(performance.now()),
    long: window.__long,
    dom_total: window.__dom.length,
    dom: window.__dom.slice(-{_BATCHES_KEPT}),
}})"""


@pytest.mark.parametrize("proxy", [str(_CARDS4_LIVE / "flows.har")], indirect=True, ids=["cards4-live"])
@pytest.mark.usefixtures("proxy")
def test_stall_timeline(
    target: Target, request: pytest.FixtureRequest, record_property: Callable[[str, object], None]
) -> None:
    """Long frames and DOM changes from page-complete to the window's end, each with its page time.

    Args:
        target: the board's labgrid target.
        request: reaches the run's fixtures, the replay proxy among them.
        record_property: records the window's stall count, the long frames, and the last 600 DOM change batches
            with their total.
    """
    with Board(target, fixtures=request.getfixturevalue) as board:
        board.app.run_behind_replay()
        board.app.turn_the_inspector_on()
        board.wait_for(board.app.complete_report)
        record_property("installed_at", board.app.inspector.evaluate(_INSTALL))
        stalls = board.app.frame_stalls(cutoff_ms=250, window_s=320, after_s=40)
        timeline = board.app.inspector.evaluate(_READ)
        assert isinstance(timeline, dict)
        record_property("stalls", stalls)
        record_property("read_at", timeline["now"])
        record_property("long", json.dumps(timeline["long"]))
        record_property("dom_total", timeline["dom_total"])
        record_property("dom", json.dumps(timeline["dom"]))
