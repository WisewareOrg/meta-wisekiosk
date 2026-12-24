"""The boot-profile analyzer: the windows it derives, the figures it computes and what it prints."""

import importlib.util
import runpy
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).with_name("analyze-boot-cpu-io.py")

JOURNAL = """\
[    1.000000] kernel: boot
[    2.000000] systemd[1]: Expecting device /sys/subsystem/net/devices/wlan0
[    3.000000] systemd[1]: Reached target Local File Systems.
[    4.000000] systemd[1]: Reached target Basic System.
[    9.000000] systemd[1]: Found device /sys/subsystem/net/devices/wlan0.
[   12.000000] systemd[1]: Reached target Network is Online.
"""


def _load() -> ModuleType:
    """Load `analyze-boot-cpu-io.py` from beside this file.

    Returns:
        The module.
    """
    spec = importlib.util.spec_from_file_location("analyze_boot_cpu_io", SCRIPT)
    assert spec is not None and spec.loader is not None, f"cannot load {SCRIPT}"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


analyzer = _load()


def sample(up: float, **fields: int) -> dict[str, float]:
    """Build one sample row, every counter zero unless given.

    Args:
        up: The uptime, in seconds.
        **fields: Counters set on the row.

    Returns:
        The row.
    """
    row: dict[str, float] = dict.fromkeys(analyzer.FIELDS, 0)
    row["up"] = up
    row.update(fields)
    return row


def line(row: dict[str, float]) -> str:
    """Format a row as the sampler writes it.

    Args:
        row: The row.

    Returns:
        The line.
    """
    return " ".join(str(row[k]) for k in analyzer.FIELDS)


def write_samples(path: Path, rows: list[dict[str, float]], header: str = "# self_cpu_us=2500 late=1") -> None:
    """Write a sample file: a header, a blank line, a short line and the rows.

    Args:
        path: Where to write it.
        rows: The samples.
        header: The header line.
    """
    body = [header, "", "1 2 3", *(line(r) for r in rows)]
    path.write_text("\n".join(body) + "\n")


def boot_rows() -> list[dict[str, float]]:
    """Give samples every second to 70 s, with the CPU busy 1/4 of each second.

    Returns:
        The rows.
    """
    return [
        sample(float(t), user=25 * t, idle=75 * t, iowait=0, nrun=1 + (t % 4), rd_ios=t, rd_ms=2 * t, wr_ios=t)
        for t in range(0, 71)
    ]


class TestJournalWindows:
    """The phase edges come from the journal beside the sample file."""

    def test_no_journal_gives_no_windows_and_no_marks(self, tmp_path: Path) -> None:
        """A sample file with no journal beside it has nothing to derive.

        Args:
            tmp_path: the directory holding a sample file with no journal beside it.
        """
        assert analyzer.journal_windows(str(tmp_path / "boot.txt")) == ([], None)

    def test_the_journal_milestones_become_windows(self, tmp_path: Path) -> None:
        """Each phase whose two edges are in the journal is a window, from its edge times.

        Args:
            tmp_path: the directory the sample file and its journal are written in.
        """
        (tmp_path / "boot.journal.txt").write_text(JOURNAL)

        windows, marks = analyzer.journal_windows(str(tmp_path / "boot.txt"))

        assert marks == {"t_expect": 2.0, "t_fs": 3.0, "t_basic": 4.0, "t_wlan": 9.0, "t_online": 12.0}
        assert windows == [
            ("kernel + early systemd", 0.0, 2.0),
            ("local filesystems", 2.0, 3.0),
            ("sysinit -> basic", 3.0, 4.0),
            ("waiting for wlan0", 4.0, 9.0),
            ("assoc + DHCP", 9.0, 12.0),
        ]

    def test_a_phase_missing_an_edge_or_out_of_order_is_left_out(self, tmp_path: Path) -> None:
        """A phase with an edge absent, or ending no later than it starts, makes no window.

        Args:
            tmp_path: the directory the sample file and its incomplete journal are written in.
        """
        (tmp_path / "boot.journal.txt").write_text(
            "[    5.000000] x: Expecting device /sys/subsystem/net/devices/wlan0\n"
            "[    3.000000] x: Reached target Local File Systems.\n"
        )

        windows, marks = analyzer.journal_windows(str(tmp_path / "boot.txt"))

        assert marks == {"t_expect": 5.0, "t_fs": 3.0}
        assert windows == [("kernel + early systemd", 0.0, 5.0)]


class TestLoad:
    """The sample file's header and rows are read, and a malformed line is skipped."""

    def test_the_header_pairs_stop_at_the_first_non_header_line(self, tmp_path: Path) -> None:
        """Only the leading `#` lines are read, and a token with no `=` is ignored.

        Args:
            tmp_path: the directory the sample file is written in.
        """
        path = tmp_path / "boot.txt"
        path.write_text("# self_cpu_us=2500 note\n# late=1\n# after=blank-line-not-read\n")
        assert analyzer.load_meta(str(path)) == {"self_cpu_us": "2500", "late": "1", "after": "blank-line-not-read"}
        path.write_text("# a=1\nrow\n# b=2\n")
        assert analyzer.load_meta(str(path)) == {"a": "1"}

    def test_rows_are_typed_and_malformed_lines_skipped(self, tmp_path: Path) -> None:
        """Uptime is a float, counters are integers, and comment, blank and short lines are dropped.

        Args:
            tmp_path: the directory the sample file is written in.
        """
        path = tmp_path / "boot.txt"
        write_samples(path, [sample(1.5, user=7)])

        rows = analyzer.load(str(path))

        assert len(rows) == 1
        assert rows[0]["up"] == 1.5 and rows[0]["user"] == 7 and isinstance(rows[0]["user"], int)


class TestFigures:
    """The counters between two samples become the window's figures."""

    def test_delta_is_the_later_less_the_earlier(self) -> None:
        """A counter's movement is the difference of the two samples."""
        assert analyzer.delta(sample(0, user=3), sample(1, user=10), "user") == 7

    def test_summarize_gives_fractions_of_wall_time(self) -> None:
        """Busy, idle and I/O figures are shares of the CPU time that passed."""
        a = sample(10.0)
        b = sample(12.0, user=40, sys=10, idle=40, iowait=10, rd_ios=5, rd_ms=6, wr_ios=7, wr_ms=8)

        figures = analyzer.summarize(a, b)

        assert figures == {
            "wall": 2.0,
            "busy_pct": 50.0,
            "idle_pct": 40.0,
            "iowait_pct": 10.0,
            "user_pct": 40.0,
            "sys_pct": 10.0,
            "idle_s": 0.4,
            "rd_ios": 5,
            "rd_ms": 6,
            "wr_ios": 7,
            "wr_ms": 8,
        }

    def test_no_wall_time_gives_none(self) -> None:
        """Two samples at one uptime span nothing."""
        assert analyzer.summarize(sample(5.0), sample(5.0, user=1)) is None

    def test_no_cpu_time_gives_none(self) -> None:
        """Two samples whose CPU counters did not move span no CPU time."""
        assert analyzer.summarize(sample(5.0), sample(6.0)) is None


class TestBracket:
    """The samples straddling a window are chosen, and a window the samples do not span has none.

    Attributes:
        ROWS: three samples, at 1, 3 and 5 seconds, that the windows are bracketed against.
    """

    ROWS = [sample(1.0), sample(3.0), sample(5.0)]

    def test_the_samples_either_side_of_the_window_are_chosen(self) -> None:
        """The latest sample at or before the start and the earliest at or after the end."""
        assert analyzer.bracket(self.ROWS, 2.0, 4.0) == (self.ROWS[0], self.ROWS[2])

    def test_a_window_starting_before_the_first_sample_starts_at_it(self) -> None:
        """With no sample at or before the start, the first sample stands in."""
        assert analyzer.bracket(self.ROWS, 0.0, 4.0) == (self.ROWS[0], self.ROWS[2])

    def test_a_window_ending_after_the_last_sample_ends_at_it(self) -> None:
        """With no sample at or after the end, the last sample stands in."""
        assert analyzer.bracket(self.ROWS, 2.0, 9.0) == (self.ROWS[0], self.ROWS[2])

    def test_a_window_the_samples_do_not_span_has_none(self) -> None:
        """A window past the last sample brackets one sample twice, which spans nothing."""
        assert analyzer.bracket(self.ROWS, 7.0, 9.0) is None


class TestReport:
    """What a sample file's report prints."""

    def test_a_journal_gives_windows_marks_and_the_boot_totals(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """The report names the instrument cost, the milestones, each window and the boot totals.

        Args:
            tmp_path: the directory the sample file and its journal are written in.
            capsys: the fixture that captures the report printed on stdout.
        """
        path = tmp_path / "boot.txt"
        rows = boot_rows()
        write_samples(path, rows)
        (tmp_path / "boot.journal.txt").write_text(JOURNAL)

        analyzer.report(str(path), rows)
        out = capsys.readouterr().out

        assert "edges from journal" in out
        assert "instrument: self_cpu=2.5ms  late_samples=1  first_sample=?s" in out
        assert "t_expect=2.0" in out
        assert "assoc + DHCP" in out and "BOOT (to 60s)" in out
        assert "CPU work in boot: 15.0s of 60.0s wall" in out
        assert "scheduling headroom (idle + iowait): 45.00s" in out
        assert "run queue during boot (excluding the sampler): max 3, mean 1.48, 30/61 samples" in out

    def test_a_window_the_samples_do_not_cover_or_span_no_cpu_in_is_left_out(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A phase past the last sample, and one with no CPU time in it, print no row.

        Args:
            tmp_path: the directory the sample file and its journal are written in.
            capsys: the fixture that captures the report printed on stdout.
        """
        path = tmp_path / "boot.txt"
        rows = [sample(0.0, user=1, idle=1), sample(2.0, user=2, idle=2), sample(4.0, user=2, idle=2)] + [
            sample(float(t), user=t, idle=t) for t in range(5, 61)
        ]
        write_samples(path, rows, header="# late=0")
        (tmp_path / "boot.journal.txt").write_text(
            JOURNAL.replace("[    9.000000]", "[  100.000000]").replace("[   12.000000]", "[  300.000000]")
        )

        analyzer.report(str(path), rows)
        out = capsys.readouterr().out

        assert "assoc + DHCP" not in out and "local filesystems" not in out
        assert "waiting for wlan0" in out and "BOOT (to 60s)" in out

    def test_no_journal_is_said_so(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        """With no journal the report names the file that does not exist.

        Args:
            tmp_path: the directory holding a sample file with no journal.
            capsys: the fixture that captures the report printed on stdout.
        """
        path = tmp_path / "boot.txt"
        rows = boot_rows()
        write_samples(path, rows, header="# late=0")

        analyzer.report(str(path), rows)
        out = capsys.readouterr().out

        assert "edges from none" in out
        assert "no phases: boot.journal.txt does not exist" in out

    def test_a_journal_with_no_milestone_pair_is_said_so(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A journal holding no pair of milestones is told apart from a missing one.

        Args:
            tmp_path: the directory the sample file and its milestone-free journal are written in.
            capsys: the fixture that captures the report printed on stdout.
        """
        path = tmp_path / "boot.txt"
        rows = boot_rows()
        write_samples(path, rows, header="# late=0")
        (tmp_path / "boot.journal.txt").write_text("[    1.000000] kernel: boot\n")

        analyzer.report(str(path), rows)

        assert "no phases: the journal holds no pair of boot milestones" in capsys.readouterr().out

    def test_a_boot_with_no_cpu_time_has_no_totals(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        """When the CPU counters never move the report says so on stderr and prints no totals.

        Args:
            tmp_path: the directory the sample file is written in.
            capsys: the fixture that captures the report on stdout and the notice on stderr.
        """
        path = tmp_path / "boot.txt"
        rows = [sample(float(t)) for t in range(0, 5)]
        write_samples(path, rows, header="# late=0")

        analyzer.report(str(path), rows)
        captured = capsys.readouterr()

        assert "no boot totals" in captured.err
        assert "CPU work in boot" not in captured.out


class TestMain:
    """The command line names sample files, and one with too few samples is skipped."""

    def test_each_file_is_reported_and_a_short_one_skipped(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A file of three or more samples is reported; a shorter one is named on stderr.

        Args:
            tmp_path: the directory the good and the short sample files are written in.
            monkeypatch: the fixture that sets the command-line arguments.
            capsys: the fixture that captures stdout and stderr.
        """
        good, short = tmp_path / "good.txt", tmp_path / "short.txt"
        write_samples(good, boot_rows())
        write_samples(short, boot_rows()[:2])
        monkeypatch.setattr(sys, "argv", ["analyze-boot-cpu-io.py", str(short), str(good)])

        analyzer.main()
        captured = capsys.readouterr()

        assert f"{short}: too few samples" in captured.err
        assert "=== good.txt" in captured.out and "=== short.txt" not in captured.out

    def test_started_by_its_path_it_runs_main(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Run as a script it reports the files named on its command line.

        Args:
            tmp_path: the directory the sample file is written in.
            monkeypatch: the fixture that sets the command-line arguments.
            capsys: the fixture that captures stdout.
        """
        good = tmp_path / "good.txt"
        write_samples(good, boot_rows())
        monkeypatch.setattr(sys, "argv", [str(SCRIPT), str(good)])

        runpy.run_path(str(SCRIPT), run_name="__main__")

        assert "=== good.txt" in capsys.readouterr().out
