"""Local, not for merge: TST009's and TST014's methods and bounds on the live crafting page."""

import importlib.util
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from board.app import _HISTOGRAM_EDGES_MS, STALL_CUTOFF_MS
from board_base import BoardTest
from replay import CARDS4_LIVE, replaying

if TYPE_CHECKING:
    from board import Board
    from board.app import App

_CONFIG = Path(__file__).resolve().parent / "crafting_local" / "config.json"
_USE_LIMIT = 0.80
# the crafting module's state as the page draws it: complete once every photo it shows has loaded
_CRAFTING_STATE = """(() => {
  const c = document.querySelector('[data-crafting]');
  if (!c) return 'absent';
  if (c.querySelector('[data-module-unavailable]')) return 'unavailable';
  if (c.querySelector('[data-module-loading]')) return 'loading';
  const photos = c.querySelectorAll('[data-crafting-photo]');
  if (!photos.length) return 'no-photo';
  for (const p of photos) { if (!(p.complete && p.naturalWidth > 0)) return 'photo-loading'; }
  return 'complete';
})()"""


def _run_crafting_page_to_complete(board: "Board", app: "App") -> None:
    """Swap the app onto the crafting config, turn the inspector on, and wait until every shown photo has loaded.

    Args:
        board: the board.
        app: its app; its `complete_report` is replaced by the crafting page's.
    """
    app.config.use(_CONFIG)
    app.turn_the_inspector_on()

    def complete() -> dict[str, str] | None:
        report = app.on_panel_report()
        if report is None:
            return None
        state = app.inspector.evaluate(_CRAFTING_STATE)
        assert state != "unavailable", "the crafting module reports its feeds unavailable"
        return report if state == "complete" else None

    app.complete_report = complete  # type: ignore[method-assign]
    board.wait_for(complete)


class _Live:
    """Stands in for the replay proxy: a live run has no replay to kill a request."""

    def killed(self) -> list[object]:
        """No request is killed by a replay.

        Returns:
            Nothing.
        """
        return []


class TestCraftingLocal(BoardTest):
    """The live crafting page against TST009's and TST014's bounds."""

    def _run_crafting_page_to_complete(self) -> None:
        _run_crafting_page_to_complete(self.board, self.board.app)

    def test_crafting_motion_stutter(self) -> None:
        """TST009's method and bound on the live crafting page: at most 24 frames of 250 ms or more."""
        self.record(requirement="TST009-crafting-local")
        self._run_crafting_page_to_complete()

        app = self.board.app
        complete = app.complete_report()
        assert complete is not None, "the crafting page was not complete when the window was to be timed"
        start = app._page_time_reached(complete, 40)
        time.sleep(320)
        end = app._page_time_reached(start, 320)

        delta = {key: int(end[key]) - int(start[key]) for key in ("ticks", "moving", "frames", "isum")}
        hist = [int(e) - int(s) for s, e in zip(start["hist"].split(","), end["hist"].split(","), strict=True)]
        stalls = sum(hist[_HISTOGRAM_EDGES_MS.index(STALL_CUTOFF_MS) + 1 :])
        same_page = end["load"] == start["load"] == complete["load"]
        same_state = end["changes"] == start["changes"] == complete["changes"]
        self.record(
            stalls=stalls,
            hist=hist,
            frames=delta["frames"],
            mean_frame_ms=delta["isum"] / max(delta["frames"], 1),
            motion_share=delta["moving"] / max(delta["ticks"], 1),
            same_page=same_page,
            same_state=same_state,
        )
        assert same_page and same_state, "INVALID: the page reloaded or changed state around the window"
        assert stalls <= 24, f"{stalls} frame intervals of {STALL_CUTOFF_MS} ms or longer; TST009's bound is 24"

    @pytest.mark.parametrize("period_s", [60 * 60], ids=["TST014-crafting-local"])
    def test_crafting_memory_over_a_long_run(self, period_s: int) -> None:
        """TST014's method and bounds on the live crafting page: under 80% of usable, growth at most 100 MB, no kill."""
        self.record(requirement="TST014-crafting-local")
        self._run_crafting_page_to_complete()

        use = self.board.system.memory.use_over(period_s)

        self.record(period_s=period_s, peak_use=use.peak_use, growth_mb=use.growth_mb, memory_kills=use.kills)
        assert not use.kills, f"a process was killed for memory at uptime {use.kills[0]:.0f} s"
        peak_use = use.confirm_readable()
        assert peak_use < _USE_LIMIT, f"memory in use reached {peak_use:.1%} of usable; TST014's bound is 80%"
        growth_mb = use.confirm_steady(_Live())  # type: ignore[arg-type]
        assert growth_mb <= 100, f"memory in use grew {growth_mb:.0f} MB over the run; TST014's bound is 100 MB"


def _diagnostic(name: str) -> Callable[..., None]:
    """Load a diagnostics-bank test function by its module's name, outside the bank's own session guard.

    Args:
        name: the module, e.g. `test_update_cost`.

    Returns:
        Its test function, unmarked by pytest's parametrization when called directly.
    """
    path = Path(__file__).resolve().parents[1] / "diagnostics" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"crafting_local_{name}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return getattr(module, name)


def _window_stalls_without_motion_floor(app: "App") -> int:
    """TST009's window on the current page, judging reload and state change but not the marquee floor.

    Args:
        app: the board's app, its page complete.

    Returns:
        The window's intervals of `STALL_CUTOFF_MS` or longer.
    """
    complete = app.complete_report()
    assert complete is not None, "the page was not complete when the window was to be timed"
    start = app._page_time_reached(complete, 40)
    time.sleep(320)
    end = app._page_time_reached(start, 320)
    assert end["load"] == start["load"] == complete["load"], "INVALID: the page reloaded around the window"
    assert end["changes"] == start["changes"] == complete["changes"], "INVALID: the page changed state"
    cut = _HISTOGRAM_EDGES_MS.index(STALL_CUTOFF_MS) + 1
    return sum(int(c) for c in end["hist"].split(",")[cut:]) - sum(int(c) for c in start["hist"].split(",")[cut:])


class TestCraftingDiagnosticsLocal(BoardTest):
    """The diagnostics bank's three window diagnostics, on the live crafting page and the replayed park page in turn."""

    @replaying(CARDS4_LIVE)
    @pytest.mark.parametrize("page", ["crafting", "park"])
    @pytest.mark.parametrize("diagnostic", ["test_update_cost", "test_stall_timeline", "test_frame_cpu_profile"])
    def test_crafting_diagnostic(self, diagnostic: str, page: str) -> None:
        """Run one window diagnostic on one page; it records what it measures and judges nothing.

        Args:
            diagnostic: the diagnostics-bank module whose test runs.
            page: `crafting` runs the live crafting config; `park` the replayed cards4-live page, as the bank does.
        """
        self.record(requirement=f"diagnostic-local:{diagnostic}:{page}")
        app = self.board.app
        if page == "crafting":
            app.run_replayed_page_to_complete = lambda: _run_crafting_page_to_complete(  # type: ignore[method-assign]
                self.board, app
            )
            app.motion_window_stalls = lambda: _window_stalls_without_motion_floor(app)  # type: ignore[method-assign]
        test = _diagnostic(diagnostic)
        kwargs = {"repeat": 0} if diagnostic == "test_frame_cpu_profile" else {}

        test(board=self.board, record_property=lambda name, value: self.record(**{name: value}), **kwargs)
