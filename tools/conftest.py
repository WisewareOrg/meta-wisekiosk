"""Fixtures that put the command mocks in place."""

import subprocess

import pytest
import toolkit
from command_mocks import SubprocessMocks, ToolMocks


@pytest.fixture
def tool_mocks(monkeypatch: pytest.MonkeyPatch) -> ToolMocks:
    """Mock openssl and debugfs behind `toolkit.run_tool`.

    Args:
        monkeypatch: Replaces `toolkit.run_tool`.

    Returns:
        The mocks.
    """
    mocks = ToolMocks()
    monkeypatch.setattr(toolkit, "run_tool", mocks)
    return mocks


@pytest.fixture
def run_mocks(monkeypatch: pytest.MonkeyPatch) -> SubprocessMocks:
    """Mock `subprocess.run`.

    Args:
        monkeypatch: Replaces `subprocess.run`.

    Returns:
        The mocks.
    """
    mocks = SubprocessMocks()
    monkeypatch.setattr(subprocess, "run", mocks)
    return mocks
