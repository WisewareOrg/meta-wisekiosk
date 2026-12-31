"""The kas files parse, no `*_COMMAND` glues `;` to a function name, and WebKit's job count evaluates."""

import importlib
import importlib.util
import re
import sys
from types import SimpleNamespace

import pytest
import yaml
from repo_tree import KAS_IMAGE_FILES, ROOT, Repo

KAS_FILES = (*KAS_IMAGE_FILES, "includes/*.yaml")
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

    @pytest.mark.parametrize(
        ("mirror", "expected"),
        [
            (None, {"INHERIT": "", "BB_GIT_SHALLOW": "0", "BB_GENERATE_SHALLOW_TARBALLS": "0"}),
            (
                "http://mirror.invalid/downloads",
                {"INHERIT": "own-mirrors", "BB_GIT_SHALLOW": "1", "BB_GENERATE_SHALLOW_TARBALLS": "1"},
            ),
        ],
        ids=["unset", "set"],
    )
    def test_a_source_mirror_is_used_only_where_the_site_names_one(
        self, mirror: str | None, expected: dict[str, str]
    ) -> None:
        """`includes/base.yaml` hands on SOURCE_MIRROR_URL, and only a site that sets it fetches through a mirror.

        The expressions are evaluated as bitbake's inline Python is.

        Args:
            mirror: SOURCE_MIRROR_URL as the environment sets it, or None.
            expected: Each variable's value.
        """
        base = yaml.safe_load((self.repo.root / "includes/base.yaml").read_text())
        block = base["local_conf_header"]["source-mirror"]
        expressions = dict(re.findall(r'^(\w+) \+?= "\$\{@(.*)\}"$', block, re.MULTILINE))
        datastore = SimpleNamespace(getVar={"SOURCE_MIRROR_URL": mirror}.get)

        values = {
            name: eval(text, {"d": datastore})  # noqa: S307 - the tracked expression
            for name, text in expressions.items()
        }

        assert base["env"]["SOURCE_MIRROR_URL"] is None
        assert values == expected

    def test_webkit_job_count_evaluates_on_this_layers_python(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """WebKit's `PARALLEL_MAKE` in `includes/kiosk.yaml` calls `wisekiosk.jobs` with `WEBKIT_RAM_PER_JOB`.

        The expression is evaluated as bitbake's inline Python is, against the package `addpylib` loads, so a
        misspelt module, function or variable name fails here rather than at a build host's parse.

        Args:
            monkeypatch: Restores `sys.modules` afterwards.
        """
        block = yaml.safe_load((self.repo.root / "includes/kiosk.yaml").read_text())["local_conf_header"]["parallel"]
        assignments = dict(re.findall(r'^(\S+) = "(.*)"$', block, re.MULTILINE))
        expression = re.fullmatch(r"-j \$\{@(.*)\}", assignments["PARALLEL_MAKE:pn-wpewebkit"])
        assert expression, f"WebKit's PARALLEL_MAKE is not one inline expression: {assignments}"

        lib = self.repo.root / "meta-wisekiosk/lib/wisekiosk"
        spec = importlib.util.spec_from_file_location(
            "wisekiosk", lib / "__init__.py", submodule_search_locations=[str(lib)]
        )
        assert spec is not None
        assert spec.loader is not None
        package = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, "wisekiosk", package)
        spec.loader.exec_module(package)
        importlib.import_module("wisekiosk.jobs")

        datastore = SimpleNamespace(getVar=lambda name: assignments[name])
        jobs = eval(expression.group(1), {"wisekiosk": package, "d": datastore})  # noqa: S307 - the tracked expression
        assert jobs == package.jobs.host_jobs(int(assignments["WEBKIT_RAM_PER_JOB"])), f"evaluated to {jobs}"
