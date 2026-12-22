"""A shipped script copied under a scratch root, with its board paths moved there."""

import re
from collections.abc import Iterable
from pathlib import Path
from typing import NamedTuple

# A path the script names on the board's own filesystems.
BOARD_PATH = re.compile(r"(?<![\w./-])/(?:boot|data|etc|proc|run|sys)\b[\w./-]*")


class Rewrite(NamedTuple):
    """The copy, and what the rewrite missed.

    Attributes:
        path: the copy, at `root` plus its installed path.
        left: each board path left unmoved and each mocked tool named by absolute path, as `line N: text`.
    """

    path: Path
    left: list[str]


def rewrite(source: Path, installed_at: str, root: Path, board_paths: re.Pattern[str], tools: Iterable[str]) -> Rewrite:
    """Copy a shipped script to its installed path under `root`, each match of `board_paths` moved under `root`.

    Args:
        source: the shipped script.
        installed_at: its absolute path on the board.
        root: the scratch board root.
        board_paths: the caller's pattern for the paths to move; each whole match is prefixed with `root`.
        tools: the commands the caller mocks on `PATH`, which the script must not name by absolute path.

    Returns:
        The copy, and what it still names on the board.
    """
    text = board_paths.sub(lambda m: f"{root}{m.group(0)}", source.read_text())
    path = root / installed_at.lstrip("/")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    named_absolute = [re.compile(rf"(?<![\w.-])/(?:usr/)?s?bin/{re.escape(tool)}\b") for tool in tools]
    left = [
        f"line {number}: {match.group(0)}"
        for number, line in enumerate(text.replace(str(root), "ROOT").splitlines(), start=1)
        for pattern in (BOARD_PATH, *named_absolute)
        for match in pattern.finditer(line)
    ]
    return Rewrite(path, left)
