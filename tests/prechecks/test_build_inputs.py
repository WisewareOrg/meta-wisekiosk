"""The kas files parse, and no `*_COMMAND` glues `;` to a function name."""

import pytest
import yaml
from repo_tree import KAS_ENTRY_POINTS, ROOT, Repo

KAS_FILES = (*KAS_ENTRY_POINTS, "includes/*.yaml")
COMMAND_SCOPE = ("meta-wisekiosk", "kiosk-*.yaml", "includes", "patches", ":!*.md")
GLUED_SEMICOLON = (
    r"^[+]?[[:space:]]*[A-Z][A-Z0-9_]*_(PRE|POST)[A-Z_]*COMMANDS?([:_][A-Za-z0-9._:+-]+)?"
    r"[[:space:]]*[?:+.]*=.*[A-Za-z0-9_}" + "\"'" + r"];"
)


class TestBuildInputs:
    """What bitbake and kas read must parse and must hash what it runs."""

    @pytest.fixture(autouse=True)
    def setup(self) -> None:
        """Open the repository the prechecks run in."""
        self.repo = Repo(ROOT)

    def test_every_kas_file_is_valid_yaml(self) -> None:
        """A kas file that does not parse fails every build before it starts."""
        files = self.repo.tracked(*KAS_FILES)

        broken = {}
        for name in files:
            try:
                yaml.safe_load((self.repo.root / name).read_text())
            except yaml.YAMLError as exc:
                broken[name] = str(exc).splitlines()[0]

        assert files, f"no tracked file matches {KAS_FILES}; a rename would read as clean"
        assert broken == {}, f"kas files that do not parse: {broken}"

    def test_no_command_variable_glues_a_semicolon_to_a_function_name(self) -> None:
        """`func;` is stripped by bitbake, so the function's body never reaches the task hash; `func ;` is not."""
        self.repo.assert_pathspec_matches(*COMMAND_SCOPE)

        hits = self.repo.grep(GLUED_SEMICOLON, *COMMAND_SCOPE)

        assert hits == [], "a *_COMMAND glues `;` to a function name:\n" + "\n".join(hits)
