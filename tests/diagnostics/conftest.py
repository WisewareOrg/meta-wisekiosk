"""Diagnostics setup: a run handed a build is refused before any test.

The board's commit is printed, and each diagnostic gets a board.
"""

from collections.abc import Iterator

import pytest
from board import Board
from labgrid import Target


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
