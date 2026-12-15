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


# each arm's injection on the crafting photo, and the read that proves it is in place
_ARMS = {
    "baseline": ("img.style.removeProperty('display'); img.removeAttribute('decoding')", "true"),
    "photo-hidden": (
        "img.removeAttribute('decoding'); img.style.setProperty('display', 'none', 'important')",
        "getComputedStyle(img).display === 'none'",
    ),
    "decoding-async": (
        "img.style.removeProperty('display'); img.setAttribute('decoding', 'async')",
        "img.decoding === 'async' && getComputedStyle(img).display !== 'none'",
    ),
}
_ARM_ORDER = ["baseline", "photo-hidden", "decoding-async", "baseline", "photo-hidden", "decoding-async"]
_ARM_SECONDS = 110
_SIZES = """(() => {
  const img = document.querySelector('[data-crafting-photo]');
  if (!window.__sizes) {
    window.__sizes = [];
    img.addEventListener('load', () => window.__sizes.push(
      [img.naturalWidth, img.naturalHeight, img.clientWidth, img.clientHeight]));
  }
  return [img.naturalWidth, img.naturalHeight, img.clientWidth, img.clientHeight];
})()"""


class TestCraftingSwapCostLocal(BoardTest):
    """Which part of crafting's rotation swap costs the long frames: the photo, its decode, or the rest."""

    def test_crafting_swap_cost(self) -> None:
        """Interleaved arms on one page load; each records its stall count and frame histogram. Judges nothing."""
        self.record(requirement="diagnostic-local:swap-cost")
        app = self.board.app
        _run_crafting_page_to_complete(self.board, app)
        self.record(photo_at_start=app.inspector.evaluate(_SIZES))
        before = app._page_time_reached(app.report(), 40)
        cut = _HISTOGRAM_EDGES_MS.index(STALL_CUTOFF_MS) + 1

        arms = []
        for arm in _ARM_ORDER:
            apply, landed = _ARMS[arm]
            check = f"(() => {{ const img = document.querySelector('[data-crafting-photo]'); return {landed}; }})()"
            app.inspector.evaluate(
                f"(() => {{ const img = document.querySelector('[data-crafting-photo]'); {apply}; }})()"
            )
            landed_at_start = app.inspector.evaluate(check)
            start = app._page_time_reached(app.report(), 2)
            time.sleep(_ARM_SECONDS)
            end = app._page_time_reached(start, _ARM_SECONDS)
            landed_at_end = app.inspector.evaluate(check)
            hist = [int(e) - int(s) for s, e in zip(start["hist"].split(","), end["hist"].split(","), strict=True)]
            arms.append(
                {
                    "arm": arm,
                    "landed": [landed_at_start, landed_at_end],
                    "same_page": end["load"] == start["load"] == before["load"],
                    "page_s": (int(end["el"]) - int(start["el"])) / 1000,
                    "stalls": sum(hist[cut:]),
                    "hist": hist,
                }
            )

        self.record(arms=arms, photo_sizes=app.inspector.evaluate("window.__sizes"))
        assert all(a["landed"] == [True, True] for a in arms), f"an injection did not hold: {arms}"
        assert all(a["same_page"] for a in arms), "INVALID: the page reloaded during the arms"


# during warm-up, each photo the page loads is redrawn once at the size its box covers and kept as a JPEG
# object URL; in a `small` arm a src swap to a kept photo is replaced by its small copy before it can paint
_SMALL_INSTALL = """(() => {
  const img = document.querySelector('[data-crafting-photo]');
  window.__small = new Map(); window.__smallOn = false; window.__swaps = {mapped: 0, unmapped: 0};
  const smalls = new Set();
  img.addEventListener('load', () => {
    const src = img.getAttribute('src');
    if (smalls.has(src) || window.__small.has(src) || !img.naturalWidth || !img.clientWidth) return;
    const dpr = window.devicePixelRatio || 1;
    const scale = Math.max(img.clientWidth * dpr / img.naturalWidth, img.clientHeight * dpr / img.naturalHeight);
    const c = document.createElement('canvas');
    c.width = Math.round(img.naturalWidth * scale); c.height = Math.round(img.naturalHeight * scale);
    c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
    window.__small.set(src, null);
    c.toBlob((b) => {
      const u = URL.createObjectURL(b); smalls.add(u); window.__small.set(src, u);
    }, 'image/jpeg', 0.85);
  });
  new MutationObserver(() => {
    const src = img.getAttribute('src');
    if (!window.__smallOn || smalls.has(src)) return;
    const u = window.__small.get(src);
    if (u) { window.__swaps.mapped++; img.setAttribute('src', u); } else { window.__swaps.unmapped++; }
  }).observe(img, {attributes: true, attributeFilter: ['src']});
  return true;
})()"""
_SMALL_STATE = """(() => {
  const img = document.querySelector('[data-crafting-photo]');
  return {kept: [...window.__small.values()].filter(Boolean).length, swaps: {...window.__swaps},
          now: [img.naturalWidth, img.naturalHeight, img.clientWidth, img.clientHeight]};
})()"""


class TestCraftingSmallPhotoLocal(BoardTest):
    """Does a photo sized to its box remove the rotation's stalls? Baseline and small-photo arms, interleaved."""

    def test_crafting_small_photo(self) -> None:
        """Three baseline and three small-photo arms on one page load; records each arm's stalls. Judges nothing."""
        self.record(requirement="diagnostic-local:small-photo")
        app = self.board.app
        _run_crafting_page_to_complete(self.board, app)
        app.inspector.evaluate(_SMALL_INSTALL)
        warm_start = app.report()
        time.sleep(200)
        warm = app._page_time_reached(warm_start, 200)
        self.record(warm_up=app.inspector.evaluate(_SMALL_STATE))
        cut = _HISTOGRAM_EDGES_MS.index(STALL_CUTOFF_MS) + 1

        arms = []
        for arm in ["baseline", "small", "baseline", "small", "baseline", "small"]:
            app.inspector.evaluate(f"window.__smallOn = {'true' if arm == 'small' else 'false'}; true")
            before = app.inspector.evaluate(_SMALL_STATE)
            start = app._page_time_reached(app.report(), 2)
            time.sleep(_ARM_SECONDS)
            end = app._page_time_reached(start, _ARM_SECONDS)
            after = app.inspector.evaluate(_SMALL_STATE)
            hist = [int(e) - int(s) for s, e in zip(start["hist"].split(","), end["hist"].split(","), strict=True)]
            arms.append(
                {
                    "arm": arm,
                    "stalls": sum(hist[cut:]),
                    "hist": hist,
                    "same_page": end["load"] == start["load"] == warm["load"],
                    "mapped": after["swaps"]["mapped"] - before["swaps"]["mapped"],
                    "unmapped": after["swaps"]["unmapped"] - before["swaps"]["unmapped"],
                    "photo_at_end": after["now"],
                }
            )

        self.record(arms=arms)
        assert all(a["same_page"] for a in arms), "INVALID: the page reloaded during the arms"
        small = [a for a in arms if a["arm"] == "small"]
        assert all(a["mapped"] > 0 for a in small), f"a small arm swapped in no small photo: {small}"
