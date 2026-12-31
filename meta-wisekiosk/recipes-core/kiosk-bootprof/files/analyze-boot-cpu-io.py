#!/usr/bin/env python3
"""Turn kiosk-bootprof output into per-window CPU and disk-I/O figures.

Reports, for each boot phase, whether the single core is busy, idle, or blocked on I/O.

Usage: analyze-boot-cpu-io.py <sample-file> [<sample-file> ...]
"""

import sys
from pathlib import Path

HZ = 100  # /proc/stat ticks per second

FIELDS = [
    "up",
    "user",
    "nice",
    "sys",
    "idle",
    "iowait",
    "irq",
    "softirq",
    "rd_ios",
    "rd_ms",
    "wr_ios",
    "wr_ms",
    "inflight",
    "io_ticks",
    "nrun",
    "nproc",
]

# Boot phase edges, keyed on journal milestones read with `-o short-monotonic`;
# the [    7.628196] prefix is the anchor.
MILESTONES = [
    ("t_expect", r"Expecting device /sys/subsystem/net/devices/wlan0"),
    ("t_fs", r"Reached target Local File Systems\."),
    ("t_basic", r"Reached target Basic System\."),
    ("t_wlan", r"Found device /sys/subsystem/net/devices/wlan0\."),
    ("t_online", r"Reached target Network is Online\."),
    ("t_kiosk", r"Started Kiosk browser"),
]

PHASES = [
    ("kernel + early systemd", None, "t_expect"),
    ("local filesystems", "t_expect", "t_fs"),
    ("sysinit -> basic", "t_fs", "t_basic"),
    ("waiting for wlan0", "t_basic", "t_wlan"),
    ("assoc + DHCP", "t_wlan", "t_online"),
]


def journal_windows(sample_path: str) -> tuple[list[tuple[str, float, float]], dict[str, float] | None]:
    """Derive per-boot phase edges from the matching -o short-monotonic journal.

    Args:
        sample_path: the sample file; the journal sits beside it.

    Returns:
        (the (label, start, end) windows, the milestone times by name), or ([], None) with no journal.
    """
    jpath = Path(str(sample_path).replace(".txt", ".journal.txt"))
    if not jpath.exists():
        return [], None
    import re

    text = jpath.read_text(errors="replace")
    marks = {}
    for name, pat in MILESTONES:
        m = re.search(r"^\[\s*([0-9.]+)\].*" + pat, text, re.M)
        if m:
            marks[name] = float(m.group(1))
    windows = []
    for label, a, b in PHASES:
        t0 = 0.0 if a is None else marks.get(a)
        t1 = marks.get(b)
        if t0 is None or t1 is None or t1 <= t0:
            continue
        windows.append((label, t0, t1))
    return windows, marks


def load_meta(path: str) -> dict[str, str]:
    """Header key=value pairs.

    kiosk-bootprof emits its own CPU cost here, so the instrument's overhead is always visible rather
    than inferred.

    Args:
        path: the sample file.

    Returns:
        The pairs.
    """
    meta = {}
    for line in Path(path).read_text().splitlines():
        if not line.startswith("#"):
            break
        for tok in line.lstrip("#").split():
            if "=" in tok:
                k, _, v = tok.partition("=")
                meta[k] = v
    return meta


def load(path: str) -> list[dict[str, float]]:
    """The sample file's rows, as FIELDS-keyed dicts.

    Args:
        path: the sample file.

    Returns:
        The rows; a line with the wrong number of fields is skipped.
    """
    rows = []
    for line in Path(path).read_text().splitlines():
        if line.startswith("#") or not line.strip():
            continue
        parts = line.split()
        if len(parts) != len(FIELDS):
            continue
        r = {}
        for k, v in zip(FIELDS, parts, strict=True):
            r[k] = float(v) if k == "up" else int(v)
        rows.append(r)
    return rows


def delta(a: dict[str, float], b: dict[str, float], key: str) -> float:
    """How much one counter moved between two samples.

    Args:
        a: the earlier sample.
        b: the later sample.
        key: the counter.

    Returns:
        The later value less the earlier.
    """
    return b[key] - a[key]


def summarize(a: dict[str, float], b: dict[str, float]) -> dict[str, float] | None:
    """CPU and I/O between two samples, as fractions of wall time.

    Args:
        a: the earlier sample.
        b: the later sample.

    Returns:
        The figures, or None when no wall or CPU time passed between them.
    """
    wall = b["up"] - a["up"]
    if wall <= 0:
        return None
    jiff = {k: delta(a, b, k) for k in ("user", "nice", "sys", "idle", "iowait", "irq", "softirq")}
    total = sum(jiff.values())
    if total <= 0:
        return None
    busy = jiff["user"] + jiff["nice"] + jiff["sys"] + jiff["irq"] + jiff["softirq"]
    return {
        "wall": wall,
        "busy_pct": 100.0 * busy / total,
        "idle_pct": 100.0 * jiff["idle"] / total,
        "iowait_pct": 100.0 * jiff["iowait"] / total,
        "user_pct": 100.0 * jiff["user"] / total,
        "sys_pct": 100.0 * jiff["sys"] / total,
        "idle_s": jiff["idle"] / HZ,
        "rd_ios": delta(a, b, "rd_ios"),
        "rd_ms": delta(a, b, "rd_ms"),
        "wr_ios": delta(a, b, "wr_ios"),
        "wr_ms": delta(a, b, "wr_ms"),
    }


def bracket(rows: list[dict[str, float]], t0: float, t1: float) -> tuple[dict[str, float], dict[str, float]] | None:
    """Samples straddling [t0, t1); None if the window is not covered.

    Args:
        rows: the samples.
        t0: the window's start, in uptime seconds.
        t1: the window's end, in uptime seconds.

    Returns:
        The (earlier, later) samples, or None.
    """
    lo = max((r for r in rows if r["up"] <= t0), key=lambda r: r["up"], default=None)
    hi = min((r for r in rows if r["up"] >= t1), key=lambda r: r["up"], default=None)
    if lo is None:
        lo = min(rows, key=lambda r: r["up"])
    if hi is None:
        hi = max(rows, key=lambda r: r["up"])
    return (lo, hi) if hi["up"] > lo["up"] else None


def report(path: str, rows: list[dict[str, float]]) -> None:
    """Print one sample file's per-window figures and its boot totals.

    Args:
        path: the sample file.
        rows: its samples.
    """
    windows, marks = journal_windows(path)
    src = "journal" if windows else "none"
    meta = load_meta(path)
    print(
        f"\n=== {Path(path).name}   {len(rows)} samples, "
        f"uptime {rows[0]['up']:.1f}-{rows[-1]['up']:.1f}s   (edges from {src})"
    )
    if "self_cpu_us" in meta:
        self_s = int(meta["self_cpu_us"]) / 1e6
        print(
            f"    instrument: self_cpu={self_s * 1000:.1f}ms  "
            f"late_samples={meta.get('late', '?')}  first_sample={meta.get('first_sample_s', '?')}s"
        )
    if marks:
        print("    " + "  ".join(f"{k}={v:.1f}" for k, v in sorted(marks.items(), key=lambda kv: kv[1])))
    print(
        f"{'window':<22}{'wall':>7}{'busy%':>8}{'idle%':>8}{'iowait%':>9}"
        f"{'idle_s':>8}{'rd_ios':>8}{'rd_ms':>8}{'wr_ios':>8}"
    )
    for name, t0, t1 in windows:
        edges = bracket(rows, t0, t1)
        if edges is None:
            continue
        s = summarize(*edges)
        if not s:
            continue
        print(
            f"{name:<22}{s['wall']:>7.1f}{s['busy_pct']:>8.1f}{s['idle_pct']:>8.2f}"
            f"{s['iowait_pct']:>9.2f}{s['idle_s']:>8.2f}"
            f"{s['rd_ios']:>8}{s['rd_ms']:>8}{s['wr_ios']:>8}"
        )
    if not windows:
        if marks is None:
            print(f"no phases: {Path(str(path).replace('.txt', '.journal.txt')).name} does not exist")
        else:
            print("no phases: the journal holds no pair of boot milestones")

    first, last = rows[0], rows[-1]
    boot_end = min((r for r in rows if r["up"] >= 60.0), key=lambda r: r["up"], default=last)
    s = summarize(first, boot_end)
    if s is None:
        print("no boot totals: no wall or CPU time passed between the first sample and the 60 s mark", file=sys.stderr)
        return
    print(f"{'-' * 77}")
    print(
        f"{'BOOT (to 60s)':<22}{s['wall']:>7.1f}{s['busy_pct']:>8.1f}"
        f"{s['idle_pct']:>8.2f}{s['iowait_pct']:>9.2f}{s['idle_s']:>8.2f}"
        f"{s['rd_ios']:>8}{s['rd_ms']:>8}{s['wr_ios']:>8}"
    )

    # Headroom is idle plus iowait time: the most that reordering work on one core can reclaim.
    headroom = s["idle_s"] + s["iowait_pct"] / 100.0 * s["wall"]
    cpu_work = s["busy_pct"] / 100.0 * s["wall"]
    print(f"\nCPU work in boot: {cpu_work:.1f}s of {s['wall']:.1f}s wall")
    print(f"scheduling headroom (idle + iowait): {headroom:.2f}s <- ceiling on any parallelise/reorder change")

    # nrun counts the sampler itself, so "others" = nrun - 1.
    boot_rows = [r for r in rows if r["up"] <= 60.0]
    others = [max(0, r["nrun"] - 1) for r in boot_rows]
    deep = sum(1 for o in others if o >= 2)
    print(
        "run queue during boot (excluding the sampler): "
        f"max {max(others)}, mean {sum(others) / len(others):.2f}, {deep}/{len(others)} samples with >=2 other runnable"
    )


def main() -> None:
    """Report each sample file named on the command line; one with fewer than three samples is skipped."""
    for path in sys.argv[1:]:
        rows = load(path)
        if len(rows) < 3:
            print(f"{path}: too few samples", file=sys.stderr)
            continue
        report(path, rows)


if __name__ == "__main__":
    main()
