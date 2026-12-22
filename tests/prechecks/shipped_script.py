"""A shipped script copied under a scratch root, with its board paths moved there."""

import re
from collections.abc import Iterable
from pathlib import Path

# A path the script names on the board's own filesystems.
UNMOVED_BOARD_PATH = re.compile(r"(?<![\w./-])/(?:boot|data|etc|proc|run|sys)\b[\w./-]*")


def rewrite_or_fail(source: Path, root: Path, board_paths: re.Pattern[str], tools: Iterable[str]) -> Path:
    """Copy a shipped script under `root`, each match of `board_paths` moved under `root`.

    Args:
        source: the shipped script.
        root: the scratch board root.
        board_paths: the caller's pattern for the paths to move; each whole match is prefixed with `root`.
        tools: the commands the caller mocks on `PATH`, which the script must not name by absolute path.

    Returns:
        The copy.

    Raises:
        AssertionError: the copy still names a board path the pattern did not move, or a mocked tool by
            absolute path, which would run the host's own; the message lists each as `line N: text`.
    """
    text = board_paths.sub(lambda m: f"{root}{m.group(0)}", source.read_text())
    path = root / source.name
    path.write_text(text)
    named_absolute = [re.compile(rf"(?<![\w.-])/(?:usr/)?s?bin/{re.escape(tool)}\b") for tool in tools]
    left = [
        f"line {number}: {match.group(0)}"
        for number, line in enumerate(text.replace(str(root), "ROOT").splitlines(), start=1)
        for pattern in (UNMOVED_BOARD_PATH, *named_absolute)
        for match in pattern.finditer(line)
    ]
    if left:
        raise AssertionError(f"the script names board paths or tools the rewrite does not move: {left}")
    return path
