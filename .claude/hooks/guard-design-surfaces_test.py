"""The design-surface hook: which edited paths draw a reminder, and that it never blocks."""

import importlib.util
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest


def _load() -> ModuleType:
    """Load `guard-design-surfaces.py` from beside this file.

    Returns:
        The module.
    """
    path = Path(__file__).with_name("guard-design-surfaces.py")
    spec = importlib.util.spec_from_file_location("guard_design_surfaces", path)
    assert spec is not None and spec.loader is not None, f"cannot load {path}"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


hook = _load()


class TestRelative:
    """The edited path is made relative to the project directory when there is one."""

    def test_a_path_is_unchanged_without_a_project_dir(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """No `CLAUDE_PROJECT_DIR` leaves the path as passed.

        Args:
            monkeypatch: the fixture that removes `CLAUDE_PROJECT_DIR` from the environment.
        """
        monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
        assert hook.relative("/anywhere/file.txt") == "/anywhere/file.txt"

    def test_a_path_under_the_project_dir_is_made_relative(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """An absolute path inside the project is reduced to its repo-relative form.

        Args:
            monkeypatch: the fixture that sets `CLAUDE_PROJECT_DIR` to the project root.
        """
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", "/project")
        assert hook.relative("/project/includes/base.yaml") == "includes/base.yaml"

    def test_a_path_that_cannot_be_made_relative_is_unchanged(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A `ValueError` from the path library leaves the path as passed.

        Args:
            monkeypatch: the fixture that sets the project directory and replaces `os.path.relpath` with a
                function that raises.
        """

        def refuse(*_args: str) -> str:
            """Raise as the path library does for paths with no common base.

            Args:
                *_args: the arguments `os.path.relpath` is called with, ignored.

            Returns:
                Nothing; the call always raises.

            Raises:
                ValueError: always.
            """
            raise ValueError("no common base")

        monkeypatch.setenv("CLAUDE_PROJECT_DIR", "/project")
        monkeypatch.setattr(os.path, "relpath", refuse)
        assert hook.relative("/other/file.txt") == "/other/file.txt"


class TestReminder:
    """Each class of path draws its own reminder, and an ordinary path none."""

    @pytest.mark.parametrize(
        ("path", "needle"),
        [
            ("build/tmp/x", "GENERATED"),
            ("meta-wisekiosk/conf/build-rev.inc", "GENERATED"),
            ("local/notes.md", "gitignored `local/`"),
            ("includes/rauc.yaml", "RAUC signing/keyring"),
            ("meta-wisekiosk/recipes-core/rauc/rauc_%.bbappend", "RAUC signing/keyring"),
            ("kiosk-raspberrypi3-64.yaml", "DESIGN/DECISION"),
            ("patches/x.patch", "DESIGN/DECISION"),
        ],
    )
    def test_a_guarded_path_draws_a_reminder(self, path: str, needle: str) -> None:
        """A generated, local, RAUC or design path is named in a self-check reminder.

        Args:
            path: the edited path under test, from the parametrized cases.
            needle: the text the reminder for that path must contain.
        """
        note = hook.reminder(path)
        assert note is not None and note.startswith(f"SELF-CHECK — {path} ") and needle in note

    def test_an_ordinary_path_draws_none(self) -> None:
        """A path no pattern names is silent."""
        assert hook.reminder("docs/README.md") is None


class TestMain:
    """The hook reads the tool call on stdin, says its piece and always exits 0."""

    @staticmethod
    def _run(monkeypatch: pytest.MonkeyPatch, stdin: str) -> int:
        """Run `main` with `stdin` as the hook input.

        Args:
            monkeypatch: the fixture that swaps standard input.
            stdin: the text the harness would pipe in.

        Returns:
            The exit status `main` returns.
        """
        monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
        monkeypatch.setattr(sys, "stdin", io.StringIO(stdin))
        return hook.main()

    def test_a_guarded_edit_injects_the_reminder_on_stdout_and_stderr(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """The reminder reaches the model through stdout JSON and the transcript through stderr.

        Args:
            monkeypatch: the fixture passed on to `_run` to swap standard input.
            capsys: the fixture that captures what the hook prints on stdout and stderr.
        """
        status = self._run(monkeypatch, json.dumps({"tool_input": {"file_path": "includes/base.yaml"}}))
        captured = capsys.readouterr()
        output = json.loads(captured.out)["hookSpecificOutput"]
        assert (status, output["hookEventName"]) == (0, "PreToolUse")
        assert output["additionalContext"] == captured.err.strip()
        assert "includes/base.yaml" in output["additionalContext"]

    def test_an_ordinary_edit_is_silent(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A path no pattern names prints nothing.

        Args:
            monkeypatch: the fixture passed on to `_run` to swap standard input.
            capsys: the fixture that captures what the hook prints, which must be nothing.
        """
        status = self._run(monkeypatch, json.dumps({"tool_input": {"file_path": "docs/README.md"}}))
        captured = capsys.readouterr()
        assert (status, captured.out, captured.err) == (0, "", "")

    def test_a_call_with_no_path_is_silent(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A call without `tool_input` is read as the empty path.

        Args:
            monkeypatch: the fixture passed on to `_run` to swap standard input.
            capsys: the fixture that captures the standard output, which must be empty.
        """
        status = self._run(monkeypatch, json.dumps({}))
        assert (status, capsys.readouterr().out) == (0, "")

    def test_input_that_is_not_json_never_blocks(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A parse error exits 0 with nothing printed.

        Args:
            monkeypatch: the fixture passed on to `_run` to swap standard input.
            capsys: the fixture that captures the standard output, which must be empty.
        """
        status = self._run(monkeypatch, "not json")
        assert (status, capsys.readouterr().out) == (0, "")


def test_started_by_its_path_it_reads_the_tool_call_from_stdin() -> None:
    """Run as the harness runs it, a guarded edit prints the reminder and the exit status is 0."""
    call = json.dumps({"tool_input": {"file_path": "patches/x.patch"}})
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}

    result = subprocess.run(
        [sys.executable, str(Path(__file__).with_name("guard-design-surfaces.py"))],
        input=call,
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )

    assert result.returncode == 0
    assert "patches/x.patch" in json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
