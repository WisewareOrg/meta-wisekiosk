"""Diagnostics setup: a run handed a build is refused before any test.

The board's commit is printed, and each diagnostic gets a board.
"""

from collections.abc import Iterator

import pytest
from board import Board
from labgrid import Target


def pytest_addoption(parser: pytest.Parser) -> None:
    """Add `--wifi-soak-restarts N`, which also runs the tests marked `wifi_soak`, over N restarts.

    Args:
        parser: pytest's option parser.
    """
    parser.addoption(
        "--wifi-soak-restarts",
        type=int,
        default=None,
        help="also run the WiFi fault soak, over this many restarts",
    )


def pytest_configure(config: pytest.Config) -> None:
    """Register the `wifi_soak` marker.

    Args:
        config: the run's config.
    """
    config.addinivalue_line("markers", "wifi_soak: a soak of restarts, run only under `--wifi-soak-restarts`")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Deselect each test marked `wifi_soak` unless `--wifi-soak-restarts` is given.

    Args:
        config: the run's config.
        items: the collected tests, filtered in place.
    """
    if config.getoption("--wifi-soak-restarts") is not None:
        return
    deselected = [item for item in items if item.get_closest_marker("wifi_soak")]
    if deselected:
        config.hook.pytest_deselected(items=deselected)
        items[:] = [item for item in items if item not in deselected]


def pytest_collection_finish(session: pytest.Session) -> None:
    """Refuse a session handed a build.

    Runs once collection ends and before any fixture, so it comes ahead of the target suite's install,
    which the runner puts first. Reads the option with no default, so a renamed option raises instead of
    reading as "no build".

    Args:
        session: the pytest session.

    Raises:
        pytest.UsageError: the runner handed this session a candidate build.
    """
    if session.config.getoption("--bench-candidate") is not None:
        raise pytest.UsageError(
            "the diagnostics run against the board as it is, never on a build: "
            "run them with `just kiosk-diagnose <board>`"
        )


@pytest.fixture(scope="session", autouse=True)
def _board_commit(target: Target) -> None:
    """Print the board's commit as `board_commit=<sha>`, installing and clearing nothing.

    Args:
        target: the board's labgrid target.
    """
    with Board(target) as board:
        print(f"board_commit={board.updates.build_commit()}")


@pytest.fixture
def board(target: Target, request: pytest.FixtureRequest) -> Iterator[Board]:
    """The board under test, for one diagnostic, reaching the run's fixtures, the replay proxy among them, on demand.

    Args:
        target: the board's labgrid target.
        request: the pytest request, which reaches the run's fixtures.

    Yields:
        Board: the board; what the diagnostic registered on its cleanup is undone once it ends.
    """
    with Board(target, fixtures=request.getfixturevalue) as board:
        yield board
