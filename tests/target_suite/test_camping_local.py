"""Local, not for merge: TST009's and TST014's methods and bounds on the live camping page, and its photo sizes."""

import time
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from board.app import _HISTOGRAM_EDGES_MS, STALL_CUTOFF_MS
from board_base import BoardTest

if TYPE_CHECKING:
    from board import Board
    from board.app import App

_CONFIG = Path(__file__).resolve().parent / "camping_local" / "config.json"
# the bench runs this file from its own worktree, where the gitignored key is absent
_KEY_HOST = Path.home() / "meta-wisekiosk" / "local" / "nps-api-key"
_KEY_BOARD = "/run/camping-nps-api-key"
_USE_LIMIT = 0.80
# the camping module's state as the page draws it: complete once its shown photo has loaded
_CAMPING_STATE = """(() => {
  const c = document.querySelector('[data-camping]');
  if (!c) return 'absent';
  if (c.querySelector('[data-module-unavailable]')) return 'unavailable';
  if (c.querySelector('[data-module-loading]')) return 'loading';
  const photos = c.querySelectorAll('[data-camping-photo]');
  if (!photos.length) return 'no-photo';
  for (const p of photos) { if (!(p.complete && p.naturalWidth > 0)) return 'photo-loading'; }
  return 'complete';
})()"""
# every photo the page loads, with the box it is drawn in, in device pixels
_SIZES = """(() => {
  const img = document.querySelector('[data-camping-photo]');
  if (!window.__sizes) {
    window.__sizes = [];
    img.addEventListener('load', () => window.__sizes.push(
      [img.naturalWidth, img.naturalHeight,
       Math.round(img.clientWidth * devicePixelRatio), Math.round(img.clientHeight * devicePixelRatio)]));
  }
  return window.__sizes;
})()"""


def _give_the_backend_the_key(board: "Board") -> None:
    """Put the NPS key in `/run` and point the backend at it by a runtime drop-in, until the test ends.

    The next `config.use` restarts the backend onto it.

    Args:
        board: the board.
    """
    assert _KEY_HOST.is_file(), f"no NPS key at {_KEY_HOST}"
    board.cleanup.callback(board.run, f"rm -f {_KEY_BOARD}", check=True)
    board.put(str(_KEY_HOST), _KEY_BOARD)
    board.run(f"chown kiosk:kiosk {_KEY_BOARD} && chmod 0400 {_KEY_BOARD}", check=True)
    board.app.backend.drop_in(f"[Service]\\nEnvironment=NPS_API_KEY_FILE={_KEY_BOARD}\\n")


def _run_camping_page_to_complete(board: "Board", app: "App") -> float:
    """Give the backend its key, swap the app onto the camping config, and wait until the shown photo has loaded.

    Args:
        board: the board.
        app: its app; its `complete_report` is replaced by the camping page's.

    Returns:
        Seconds from the config swap to the page's complete report: the cold read.
    """
    _give_the_backend_the_key(board)
    started = time.monotonic()
    app.config.use(_CONFIG)
    app.turn_the_inspector_on()

    def complete() -> dict[str, str] | None:
        report = app.on_panel_report()
        if report is None:
            return None
        state = app.inspector.evaluate(_CAMPING_STATE)
        assert state != "unavailable", "the camping module reports itself unavailable"
        return report if state == "complete" else None

    app.complete_report = complete  # type: ignore[method-assign]
    board.wait_for(complete)
    return time.monotonic() - started


def _window(app: "App") -> dict[str, object]:
    """TST009's window on the current page: 320 s opening 40 s after the page is complete.

    Args:
        app: the board's app, its page complete.

    Returns:
        The window's stalls, histogram, frames, mean frame, motion share, and whether page and state held.
    """
    complete = app.complete_report()
    assert complete is not None, "the camping page was not complete when the window was to be timed"
    start = app._page_time_reached(complete, 40)
    time.sleep(320)
    end = app._page_time_reached(start, 320)
    delta = {key: int(end[key]) - int(start[key]) for key in ("ticks", "moving", "frames", "isum")}
    hist = [int(e) - int(s) for s, e in zip(start["hist"].split(","), end["hist"].split(","), strict=True)]
    return {
        "stalls": sum(hist[_HISTOGRAM_EDGES_MS.index(STALL_CUTOFF_MS) + 1 :]),
        "hist": hist,
        "frames": delta["frames"],
        "mean_frame_ms": delta["isum"] / max(delta["frames"], 1),
        "motion_share": delta["moving"] / max(delta["ticks"], 1),
        "same_page": end["load"] == start["load"] == complete["load"],
        "same_state": end["changes"] == start["changes"] == complete["changes"],
    }


class _Live:
    """Stands in for the replay proxy: a live run has no replay to kill a request."""

    def killed(self) -> list[object]:
        """No request is killed by a replay.

        Returns:
            Nothing.
        """
        return []


class TestCampingLocal(BoardTest):
    """The live camping page against TST009's and TST014's bounds."""

    def test_camping_motion_stutter(self) -> None:
        """TST009's method and bound on the live camping page; records each loaded photo against its box."""
        self.record(requirement="TST009-camping-local")
        cold_s = _run_camping_page_to_complete(self.board, self.board.app)
        self.board.app.inspector.evaluate(_SIZES)

        window = _window(self.board.app)

        self.record(cold_read_s=cold_s, photo_sizes=self.board.app.inspector.evaluate(_SIZES), **window)
        assert window["same_page"] and window["same_state"], "INVALID: the page reloaded or changed state"
        assert window["stalls"] <= 24, (
            f"{window['stalls']} frame intervals of {STALL_CUTOFF_MS} ms or longer; TST009's bound is 24"
        )

    @pytest.mark.parametrize("period_s", [60 * 60], ids=["TST014-camping-local"])
    def test_camping_memory_over_a_long_run(self, period_s: int) -> None:
        """TST014's method and bounds on the live camping page: under 80% of usable, growth at most 100 MB, no kill."""
        self.record(requirement="TST014-camping-local")
        _run_camping_page_to_complete(self.board, self.board.app)

        use = self.board.system.memory.use_over(period_s)

        self.record(period_s=period_s, peak_use=use.peak_use, growth_mb=use.growth_mb, memory_kills=use.kills)
        assert not use.kills, f"a process was killed for memory at uptime {use.kills[0]:.0f} s"
        peak_use = use.confirm_readable()
        assert peak_use < _USE_LIMIT, f"memory in use reached {peak_use:.1%} of usable; TST014's bound is 80%"
        growth_mb = use.confirm_steady(_Live())  # type: ignore[arg-type]
        assert growth_mb <= 100, f"memory in use grew {growth_mb:.0f} MB over the run; TST014's bound is 100 MB"


# each card asked of the backend from the page, as the page asks it, timed, with each photo's type, bytes and size
_PROBE_START = """(() => {
  const r = document.querySelector('[data-camping-photo]').getBoundingClientRect();
  const width = Math.floor(r.width * devicePixelRatio), height = Math.floor(r.height * devicePixelRatio);
  window.__probe = {box: [width, height], cards: [], done: false, error: null};
  (async () => {
    for (let position = 1; position <= %(count)d; position++) {
      const t0 = performance.now();
      const res = await fetch('/api/camping', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({position, photos: %(photos)d, width, height})});
      const text = await res.text();
      const card = {position, status: res.status, ms: Math.round(performance.now() - t0), json_bytes: text.length};
      if (res.ok) {
        const p = JSON.parse(text);
        card.mediaType = p.mediaType;
        card.photos = [];
        for (const b64 of p.photos ?? []) {
          const bytes = Uint8Array.fromBase64(b64);
          const bm = await createImageBitmap(new Blob([bytes], {type: p.mediaType}));
          card.photos.push([bm.width, bm.height, bytes.length]);
          bm.close();
        }
      }
      window.__probe.cards.push(card);
    }
  })().catch((e) => { window.__probe.error = String(e); }).finally(() => { window.__probe.done = true; });
  return window.__probe.box;
})()"""


class TestCampingPhotoSizesLocal(BoardTest):
    """What the camping backend hands the page: answer time, bytes, and each photo's size against the box."""

    def test_camping_photo_sizes(self) -> None:
        """Asks every card once, warm, from the page, after the cold read the page made. Judges nothing."""
        self.record(requirement="diagnostic-local:camping-photo-sizes")
        app = self.board.app
        cold_s = _run_camping_page_to_complete(self.board, app)

        box = app.inspector.evaluate(_PROBE_START % {"count": 8, "photos": 6})

        deadline = time.monotonic() + 15 * 60
        probe = app.inspector.evaluate("window.__probe")
        while not probe["done"] and time.monotonic() < deadline:
            time.sleep(5)
            probe = app.inspector.evaluate("window.__probe")
        assert probe["done"], f"the probe had not finished after 15 min: {probe}"
        self.record(cold_read_s=cold_s, box=box, cards=probe["cards"], error=probe["error"])
        assert probe["error"] is None, f"the probe threw: {probe['error']}"
