"""Every board part's base, how a stimulus that did not take fails a test, and the error a part raises."""

import contextlib
from collections.abc import Generator
from typing import TYPE_CHECKING, Protocol, cast

from labgrid.driver import exception as labgrid_exception

if TYPE_CHECKING:
    from board import Board


class _ExecutionErrorConstructor(Protocol):
    """labgrid's `ExecutionError` constructor, which attrs' legacy `attr.s` builds where ty cannot read it.

    Raise through `ExecutionError`; catch `labgrid_exception.ExecutionError`, because this name is typed as a
    constructor, not a class.
    """

    def __call__(
        self, msg: str, stdout: list[str] | None = None, stderr: list[str] | None = None
    ) -> labgrid_exception.ExecutionError:
        """Build the error.

        Args:
            msg: what failed.
            stdout: the command's stdout lines, if a command failed.
            stderr: the command's stderr lines, if a command failed.

        Returns:
            The error.
        """
        ...


ExecutionError = cast(_ExecutionErrorConstructor, labgrid_exception.ExecutionError)


class Part:
    """One sub-part of the board, which reaches the board through `self._board`."""

    def __init__(self, board: "Board") -> None:
        """Bind to the board.

        Args:
            board: the board under test.
        """
        self._board = board


@contextlib.contextmanager
def invalid_if(what: str) -> Generator[None]:
    """Fail an assertion inside as an invalid check, not an appliance failure: the stimulus did not take.

    Args:
        what: how the stimulus did not take.

    Yields:
        None: the checks that the stimulus took run.

    Raises:
        AssertionError: a check inside failed; the message says the check is invalid, and why.
    """
    try:
        yield
    except AssertionError as error:
        why = f" ({error})" if str(error) else ""
        raise AssertionError(f"INVALID CHECK, not an appliance failure: {what}{why}") from None
