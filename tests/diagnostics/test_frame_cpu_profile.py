"""Diagnostics: where the board's CPU goes across TST009's window, and how often the page's DOM changes.

Runs the replayed page as TST009 does. Once the page is complete it reads every process's CPU time from
`/proc` and, through the inspector, installs a `MutationObserver` that counts the page's DOM changes; it reads
both again after the window. What it records therefore spans the 40 s of page time before the window opens
as well as the 320 s window: each process name's CPU seconds, the DOM change count, and the window's stall
count. The stall count is taken with the observer running and its overhead unmeasured, so it is not
comparable to TST009's bound. It judges nothing, and the board is not read inside the window.

Outside the regression suite: it puts the board behind the replay and turns the inspector on for the run, as
TST009 does, and its cleanup undoes both, so it runs by hand on a running board, through the bench driver:

    bench test --board <board> --skip-build <ref> -- tests/diagnostics -k frame_cpu_profile -rP
"""

import json
from collections import Counter
from collections.abc import Callable
from pathlib import Path

import pytest
from board import Board
from labgrid import Target

_CARDS4_LIVE = Path(__file__).resolve().parent.parent / "replay" / "sets" / "cards4-live"

# /proc counts CPU time in USER_HZ, 100 on Linux
_HZ = 100
_CPU = "cat /proc/[0-9]*/stat 2>/dev/null; true"

# the most DOM change kinds kept, so the record stays a size a property carries
_KINDS_KEPT = 40
_OBSERVE = """(() => {
    window.__mutations = 0;
    window.__mutated = new Set();
    new MutationObserver((records) => {
        window.__mutations += records.length;
        for (const r of records) window.__mutated.add((r.target.nodeName || '') + '.' + r.type);
    }).observe(document.body, { subtree: true, childList: true, attributes: true, characterData: true });
    return true;
})()"""
_READ = f"""({{
    count: window.__mutations,
    kinds_total: window.__mutated.size,
    kinds: [...window.__mutated].slice(0, {_KINDS_KEPT}),
}})"""


def _cpu_by_name(board: Board) -> Counter:
    """Sum each process name's CPU ticks: fields 11 and 12 of its `/proc/<pid>/stat` are utime and stime.

    Args:
        board: the board.

    Returns:
        Ticks per process name.
    """
    ticks: Counter = Counter()
    for line in board.run(_CPU, check=True).stdout:
        name = line[line.index("(") + 1 : line.rindex(")")]
        fields = line[line.rindex(")") + 2 :].split()
        ticks[name] += int(fields[11]) + int(fields[12])
    return ticks


@pytest.mark.parametrize("repeat", [0, 1])
@pytest.mark.parametrize("proxy", [str(_CARDS4_LIVE / "flows.har")], indirect=True, ids=["cards4-live"])
@pytest.mark.usefixtures("proxy")
def test_frame_cpu_profile(
    target: Target, request: pytest.FixtureRequest, repeat: int, record_property: Callable[[str, object], None]
) -> None:
    """CPU per process and DOM changes from page-complete to the end of TST009's window.

    Args:
        target: the board's labgrid target.
        request: reaches the run's fixtures, the replay proxy among them.
        repeat: which repetition this is.
        record_property: records the CPU seconds per process, the DOM changes and the stall count.
    """
    with Board(target, fixtures=request.getfixturevalue) as board:
        board.app.run_behind_replay()
        board.app.turn_the_inspector_on()
        board.wait_for(board.app.complete_report)
        board.app.inspector.evaluate(_OBSERVE)
        ticks_before = _cpu_by_name(board)
        stalls = board.app.frame_stalls(cutoff_ms=250, window_s=320, after_s=40)
        ticks_after = _cpu_by_name(board)
        dom = board.app.inspector.evaluate(_READ)
        assert isinstance(dom, dict)
        spent = {name: round((ticks_after[name] - ticks_before.get(name, 0)) / _HZ, 1) for name in ticks_after}
        record_property("repeat", repeat)
        record_property("stalls", stalls)
        record_property("cpu_s", json.dumps(dict(Counter(spent).most_common(12))))
        record_property("dom_changes", dom["count"])
        record_property("dom_kinds_total", dom["kinds_total"])
        record_property("dom_kinds", json.dumps(dom["kinds"]))
