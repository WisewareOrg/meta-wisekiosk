"""Where the recorded replay sets sit on the test host, and the mark that replays one."""

from collections.abc import Callable
from pathlib import Path

import pytest

CARDS4_LIVE = Path(__file__).resolve().parent / "sets" / "cards4-live"


def replaying(recording: Path) -> Callable[[Callable], Callable]:
    """Mark a test to replay `recording` through wisebench's `proxy` fixture, which its board reaches on demand.

    Args:
        recording: the replay set's directory, holding `flows.har` and `config.json`.

    Returns:
        What marks the test.
    """

    def mark(test: Callable) -> Callable:
        """Mark `test` to replay the recording.

        Args:
            test: the test.

        Returns:
            The test, marked.
        """
        test = pytest.mark.parametrize("proxy", [str(recording / "flows.har")], indirect=True, ids=[recording.name])(
            test
        )
        return pytest.mark.usefixtures("proxy")(test)

    return mark
