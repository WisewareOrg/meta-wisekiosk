"""Shared setup: the build under test, getting the board onto it at the start of a run, and the replay proxy."""

import contextlib
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from board import Board
from board.updates import Installed
from labgrid import Target
from replay.proxy import Proxy


def pytest_addoption(parser: pytest.Parser) -> None:
    """Add `--bench-candidate` and `--bench-image`, which name the build under test.

    Args:
        parser: pytest's option parser.
    """
    parser.addoption("--bench-candidate", help="the commit the build under test was made from")
    parser.addoption("--bench-image", type=Path, help="the update bundle of that build")


@pytest.fixture(scope="session")
def bench_candidate(request: pytest.FixtureRequest) -> str | None:
    """The commit under test, which `--bench-candidate` names.

    Args:
        request: the run's request, which reaches its options.

    Returns:
        The commit; None outside a build.
    """
    return request.config.getoption("--bench-candidate")


@pytest.fixture(scope="session")
def bench_image(request: pytest.FixtureRequest) -> Path | None:
    """The candidate image, which `--bench-image` names.

    Args:
        request: the run's request, which reaches its options.

    Returns:
        The image's update bundle; None outside a build.
    """
    return request.config.getoption("--bench-image")


@pytest.fixture
def proxy(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Proxy]:
    """Run the replay proxy on the recording `@replaying` names, until the test ends.

    The run exits if the proxy does not start.

    Args:
        request: the test's request, whose `param` is the recording.
        tmp_path_factory: makes the directory the proxy writes in, named for the test.

    Yields:
        Proxy: the running proxy.
    """
    proxy = Proxy(request.param, tmp_path_factory.mktemp(request.node.originalname))
    try:
        proxy.start()
    except OSError as error:
        log = proxy.log.read_text() if proxy.log.exists() else ""
        pytest.exit(f"the replay proxy did not start: {error}\n{log}", returncode=2)
    yield proxy
    proxy.stop()


@pytest.fixture(scope="session")
def install_candidate(bench_candidate: str | None, bench_image: Path | None, target: Target) -> Installed | None:
    """Clear what a dead run left, install `bench_candidate` on the board if there is one, and print its commit.

    Works through a board of its own. What a dead run can leave goes first: in `/run`, a bind mount over
    the live config, and the backend's runtime drop-ins and mask; then a config
    `Config.boot_without_config` set aside is put back (`Config.restore_set_aside`); the early-marker unit
    and journal snapshot of `System.restart_logging_marker` and `System.cleanup_order` are removed
    (`System.remove_start_marker_files`); the log `System.restart_with_log_storage_late` set aside is put back
    (`System.restore_log`); and the unit, script and record of `FailingStart` are removed
    (`FailingStart.remove_files`).
    Before the install, it reads the live config's sha256 and writes a uuid marker line to the board's log, then
    reads the log until the line is there, for as long as `Board.seconds_until` waits. It installs `bench_image` with
    `just kiosk-install`, restarts the board (`Board.restart`), and reads the live config's sha256 again, and the
    new image's default's. Either way, it prints the board's meta-wisekiosk commit as `board_commit=<sha>`.

    Args:
        bench_candidate: the commit under test, or None outside a build.
        bench_image: the candidate image for that commit, or None outside a build.
        target: the board's labgrid target.

    Returns:
        The install; None outside a build.
    """
    installed = None
    with Board(target) as board:
        board.unmount_if_mounted(board.app.config.LIVE_PATH)
        board.app.backend.clear_runtime_changes()
        board.app.config.restore_set_aside()
        board.system.remove_start_marker_files()
        board.system.restore_log()
        board.system.failing_start.remove_files()
        if bench_candidate is not None:
            config_before = board.app.config.sha256()
            marker = str(uuid.uuid4())
            board.system.mark_log(marker)
            marker_logged = False
            with contextlib.suppress(AssertionError):
                board.seconds_until(lambda: marker in board.system.log_markers())
                marker_logged = True
            assert bench_image is not None, "a build gives the candidate image with its candidate"
            board.updates.install_bench_image(bench_image)
            board.restart()
            config = board.app.config
            installed = Installed(
                bench_candidate, marker, marker_logged, config_before, config.sha256(), config.default_sha256()
            )
        print(f"board_commit={board.updates.build_commit()}")
    return installed
