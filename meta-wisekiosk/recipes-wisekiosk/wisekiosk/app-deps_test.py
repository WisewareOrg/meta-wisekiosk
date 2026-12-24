"""Behaviour of app-deps.py, the WiseKiosk build-input writer beside this file.

app-deps.py takes no arguments. It reads the pin from the wisekiosk-src.inc beside it, then writes
two gitignored build inputs, also beside it: the Go part writes wisekiosk-backend-go-mods.inc (the
checksummed Go module closure oapi-codegen needs), and the npm part writes
wisekiosk-frontend/npm-shrinkwrap.json with its `.srcrev` stamp. The Go part runs first. Any
failure exits nonzero.

Every case runs the script, as if it sat in a scratch directory, as a subprocess from a different
working directory, so a path derived from the working directory shows up as a failure. `git` is the
real one: a git config's `insteadOf` redirects the GitHub clone URL to a local bare repository whose
history holds the pinned commit and a later tip. The network and the Go toolchain are mocks:
`go` is a script first on PATH, and a sitecustomize on PYTHONPATH replaces
`urllib.request.urlopen` and, on request, makes `os.replace` fail. Nothing reaches the real network
or a real Go toolchain.
"""

import hashlib
import importlib.util
import json
import os
import re
import stat
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

import pytest

APP_DEPS = Path(__file__).resolve().parent / "app-deps.py"

OTHER_SRCREV = "f" * 40
GITHUB_ORG_URL = "https://github.com/example-org/"
REPO_NAME = "WiseKiosk"
CODEGEN_TOOL = "github.com/oapi-codegen/oapi-codegen/v2/cmd/oapi-codegen"
CODEGEN_MODULE = ("github.com/oapi-codegen/oapi-codegen/v2", "v2.4.1")
CODEGEN_ZIP = "codegen zip payload"
LOCKFILE = b'{"lockfileVersion": 3, "packages": {}}'
OLD_LOCKFILE = b'{"old": true}'
NOT_JSON = b"not json at all"
HOST_GOMODCACHE = "/nonexistent/host/gomodcache"
HOST_GOCACHE = "/nonexistent/host/go-build"
PINNED_GO_MOD = "module example.com/pinned\n\ngo 1.27\n"
TIP_GO_MOD = "module example.com/tip\n\ngo 1.27\n"

# What every Go call must see however the host is set: app-deps.py's GO_ENV, which keeps the module closure
# the same on every host.
GO_PINS = {
    "GOPROXY": "https://proxy.golang.org",
    "GOSUMDB": "sum.golang.org",
    "GOFLAGS": "-modcacherw",
    "GOENV": "off",
    "GOWORK": "off",
    "GOOS": "linux",
    "GOARCH": "amd64",
    "GOPRIVATE": "",
    "GONOPROXY": "",
    "GONOSUMDB": "",
}
# A host that disagrees with every pin.
HOST_GO_ENV = {
    "GOPROXY": "https://host.invalid/proxy",
    "GOSUMDB": "off",
    "GOFLAGS": "-mod=mod",
    "GOENV": "/host/go.env",
    "GOWORK": "/host/go.work",
    "GOOS": "darwin",
    "GOARCH": "arm64",
    "GOPRIVATE": "host.invalid",
    "GONOPROXY": "host.invalid",
    "GONOSUMDB": "host.invalid",
}

# Runs the real script's code, so coverage records the real path, as if it sat in the scratch directory: its
# `__file__` is a path in the scratch directory, which is where it reads and writes its inputs and outputs. The
# name differs from the script's, or coverage prefers `__file__` to the real path and measures nothing.
LAUNCHER = """
import sys
real, shown = sys.argv[1:3]
sys.argv = [shown, *sys.argv[3:]]
with open(real) as f:
    code = compile(f.read(), real, "exec")
exec(code, {"__name__": "__main__", "__file__": shown})
"""

GO_INC = "wisekiosk-backend-go-mods.inc"
SHRINKWRAP = "wisekiosk-frontend/npm-shrinkwrap.json"
STAMP = "wisekiosk-frontend/npm-shrinkwrap.json.srcrev"

SITECUSTOMIZE = """
import json, os, urllib.error, urllib.request


def _record(event):
    log = os.environ.get("MOCK_LOG")
    if log:
        with open(log, "a") as f:
            f.write(json.dumps(event) + "\\n")


class _Response:
    def __init__(self, data):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, *a):
        return self.data


def _urlopen(url, *a, **k):
    requested = getattr(url, "full_url", url)
    _record({"tool": "urlopen", "url": requested})
    status = os.environ.get("MOCK_HTTP_STATUS")
    if status:
        raise urllib.error.HTTPError(requested, int(status), "Not Found", None, None)
    with open(os.environ["MOCK_LOCK_BODY"], "rb") as f:
        return _Response(f.read())


urllib.request.urlopen = _urlopen

_real_replace = os.replace


def _replace(src, dst, *a, **k):
    if os.path.basename(os.fspath(dst)) == os.environ.get("MOCK_FAIL_REPLACE"):
        raise OSError("simulated crash mid-replace")
    return _real_replace(src, dst, *a, **k)


os.replace = _replace
"""

MOCK_GO = """#!{py}
import json, os, sys
argv = sys.argv[1:]


def record(event):
    with open(os.environ["MOCK_LOG"], "a") as f:
        f.write(json.dumps(event) + "\\n")


def go_mod():
    try:
        with open("go.mod") as f:
            return f.read()
    except OSError:
        return None


GO_VARIABLES = ("GOTOOLCHAIN", "GOMODCACHE", "GOCACHE", "GOPROXY", "GOSUMDB", "GOFLAGS", "GOENV", "GOWORK",
                "GOOS", "GOARCH", "GOPRIVATE", "GONOPROXY", "GONOSUMDB")
seen_env = {{k: os.environ.get(k) for k in GO_VARIABLES}}
if argv == ["env", "GOROOT"]:
    record({{"tool": "go", "op": "env", "exe": sys.argv[0], "cwd": os.getcwd(),
            "go_mod": go_mod(), "env": seen_env}})
    print(os.environ["MOCK_GOROOT"])
    sys.exit(0)
if argv[:1] == ["list"]:
    record({{"tool": "go", "op": "list", "exe": sys.argv[0], "argv": argv,
            "cwd": os.getcwd(), "go_mod": go_mod(), "env": seen_env}})
    with open(os.environ["MOCK_GO_SCENARIO"]) as f:
        scenario = json.load(f)
    for rel, text in scenario["files"].items():
        path = os.path.join(os.environ["GOMODCACHE"], rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
    sys.stdout.write(scenario["stream"])
    sys.exit(0)
record({{"tool": "go", "op": "unexpected", "argv": argv}})
sys.exit(99)
"""


def cache_path(escaped: str, version: str, ext: str) -> str:
    """Name the path `go mod download` leaves a module file at, under the module cache.

    Args:
        escaped: the module path as Go escapes it on disk.
        version: the module version.
        ext: `zip` or `mod`.

    Returns:
        The path relative to the module cache.
    """
    return f"cache/download/{escaped}/@v/{version}.{ext}"


def module_object(path: str, version: str, main: bool = False) -> dict:
    """Build one package record of `go list -json=Dir,Module -deps`.

    Args:
        path: the providing module's path.
        version: the providing module's version.
        main: whether the module is the main module.

    Returns:
        The record.
    """
    module = {"Path": path, "Version": version}
    if main:
        module["Main"] = True
    return {"Dir": "/x", "Module": module}


def deps_stream(*objects: dict) -> str:
    """Render `go list -json -deps` output: concatenated pretty-printed objects.

    Args:
        *objects: the package records.

    Returns:
        The stream.
    """
    return "\n".join(json.dumps(o, indent=2) for o in objects)


def scenario_of(stream: str, files: dict) -> dict:
    """Describe what the mock `go list` prints and the module-cache files it leaves behind.

    Args:
        stream: the stdout `go list` prints.
        files: module-cache path to file text.

    Returns:
        The scenario.
    """
    return {"stream": stream, "files": files}


def default_scenario() -> dict:
    """Describe a closure of the codegen module alone.

    Returns:
        The scenario.
    """
    path, version = CODEGEN_MODULE
    return scenario_of(deps_stream(module_object(path, version)), {cache_path(path, version, "zip"): CODEGEN_ZIP})


def entry_lines(escaped: str, version: str, ext: str, content: str) -> list[str]:
    """Build the SRC_URI pair bitbake reads for one module file.

    Args:
        escaped: the module path as Go escapes it on disk.
        version: the module version.
        ext: `zip` or `mod`.
        content: the file's text, which the checksum covers.

    Returns:
        The SRC_URI line and the checksum line.
    """
    digest = hashlib.sha256(f"{escaped}@{version}.{ext}".encode()).hexdigest()
    ident = f"gomod_{digest[:16]}"
    sha256hex = hashlib.sha256(content.encode()).hexdigest()
    return [
        f'SRC_URI += "https://proxy.golang.org/{escaped}/@v/{version}.{ext};'
        f"downloadfilename=gomod/{escaped}/@v/{version}.{ext};"
        f'subdir=goproxy/{escaped}/@v;unpack=0;name={ident}"',
        f'SRC_URI[{ident}.sha256sum] = "{sha256hex}"',
    ]


def src_uri_lines(text: str) -> list[str]:
    """Pick the SRC_URI lines of a rendered .inc, in order.

    Args:
        text: the .inc text.

    Returns:
        The lines that start with SRC_URI.
    """
    return [ln for ln in text.splitlines() if ln.startswith("SRC_URI")]


def git(repo: Path, *args: str) -> None:
    """Run real git in `repo`, free of the repo-local variables a hook run exports.

    Args:
        repo: the repository to run in.
        *args: the git arguments.
    """
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=test",
            "-c",
            "user.email=test@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "-C",
            str(repo),
            *args,
        ],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )


@dataclass
class Result:
    """One run of app-deps.py: the process outcome and what the mocks recorded.

    Attributes:
        rc: the exit status.
        err: the standard error text.
        events: what the mocks recorded, in order.
    """

    rc: int
    err: str
    events: list

    def of(self, tool: str, op: str | None = None) -> list[dict]:
        """Pick the recorded events of `tool`, narrowed to `op` when given.

        Args:
            tool: `go` or `urlopen`.
            op: the call kind, when narrowing.

        Returns:
            The matching events.
        """
        return [e for e in self.events if e["tool"] == tool and (op is None or e["op"] == op)]

    @property
    def go_resolve(self) -> dict | None:
        """The `go env GOROOT` call, or None when it never ran."""
        found = self.of("go", "env")
        return found[0] if found else None

    @property
    def go_list(self) -> dict | None:
        """The `go list -deps` call, or None when it never ran."""
        found = self.of("go", "list")
        return found[0] if found else None

    @property
    def go_calls(self) -> list[dict]:
        """Every call the mock `go` received."""
        return self.of("go")

    @property
    def requested_urls(self) -> list[str]:
        """The URLs the mock urlopen was asked for."""
        return [e["url"] for e in self.of("urlopen")]


def _load_app_deps() -> ModuleType:
    """Load `app-deps.py` by its path, as a module that is not `__main__`.

    Returns:
        The module.
    """
    spec = importlib.util.spec_from_file_location("app_deps", APP_DEPS)
    assert spec is not None and spec.loader is not None, f"cannot load {APP_DEPS}"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestSeams:
    """The pure helpers app-deps.py exposes, called in this process on what the Go part leaves behind."""

    def test_importing_the_script_runs_nothing(self) -> None:
        """Loaded as a module, the script only defines its functions."""
        assert callable(_load_app_deps().main)

    def test_a_cache_without_a_download_directory_holds_no_modules(self, tmp_path: Path) -> None:
        """A scratch GOMODCACHE that `go` never filled lists no module.

        Args:
            tmp_path: the scratch module cache, left empty.
        """
        assert list(_load_app_deps()._escaped_modules(tmp_path)) == []

    def test_only_zip_and_mod_files_of_a_version_directory_are_listed(self, tmp_path: Path) -> None:
        """A file named `@v`, and a version directory's `.info` and `list` files, are not modules.

        Args:
            tmp_path: the scratch module cache the version directory is built in.
        """
        version_dir = tmp_path / "cache" / "download" / "example.com" / "mod" / "@v"
        version_dir.mkdir(parents=True)
        (version_dir.parent.parent / "@v").write_text("not a directory")
        for name in ("v1.0.0.zip", "v1.0.0.mod", "v1.0.0.info", "list"):
            (version_dir / name).write_text(name)

        listed = sorted((e, v, x) for e, v, x, _ in _load_app_deps()._escaped_modules(tmp_path))

        assert listed == [("example.com/mod", "v1.0.0", "mod"), ("example.com/mod", "v1.0.0", "zip")]

    def test_trailing_whitespace_after_the_last_object_ends_the_stream(self) -> None:
        """The `go list` output may end in blank lines; they hold no further object."""
        stream = '{"Module": {"Path": "example.com/a", "Version": "v1.0.0"}}\n\n  \n'

        assert _load_app_deps()._deps_modules(stream) == [("example.com/a", "v1.0.0")]


class TestAppDeps:
    """app-deps.py run as if in a scratch directory, beside a real local git origin."""

    @pytest.fixture(autouse=True)
    def sandbox(self, tmp_path: Path) -> None:
        """Build the scratch tree, the origin repository and the mock `go`.

        Args:
            tmp_path: the test's own scratch directory.
        """
        self.root = tmp_path / "sb"
        self.bin = self.root / "bin"
        self.mock_site = self.root / "mock-site"
        self.pkg = self.root / "wisekiosk"
        self.elsewhere = self.root / "elsewhere"
        self.log = self.root / "log.jsonl"
        self.tmpdir = self.root / "tmp"
        self.tmpdir.mkdir(parents=True)
        goroot_bin = self.root / "goroot" / "bin"
        for directory in (self.bin, goroot_bin, self.mock_site, self.pkg, self.elsewhere):
            directory.mkdir(parents=True)
        for target in (self.bin / "go", goroot_bin / "go"):
            target.write_text(MOCK_GO.format(py=sys.executable))
            target.chmod(target.stat().st_mode | stat.S_IXUSR)
        (self.mock_site / "sitecustomize.py").write_text(SITECUSTOMIZE)
        (self.root / "lock.json").write_bytes(LOCKFILE)
        self.srcrev = self.make_origin()
        self.write_src_inc(
            f'SRCREV = "{self.srcrev}"\n'
            f'SRC_URI = "git://github.com/example-org/{REPO_NAME}.git'
            ';protocol=https;branch=main"\n'
        )

    def make_origin(self) -> str:
        """Create a bare repository holding the pinned commit and a later tip.

        Returns:
            The pinned commit.
        """
        work = self.root / "work"
        work.mkdir()
        git(work, "init", "--quiet", "--initial-branch=main")
        (work / "backend").mkdir()
        go_mod = work / "backend" / "go.mod"
        go_mod.write_text(PINNED_GO_MOD)
        git(work, "add", "backend/go.mod")
        git(work, "commit", "--quiet", "-m", "pinned")
        pinned = subprocess.run(
            ["git", "-C", str(work), "rev-parse", "HEAD"], check=True, capture_output=True, text=True
        ).stdout.strip()
        go_mod.write_text(TIP_GO_MOD)
        git(work, "commit", "--quiet", "-am", "tip")
        origin = self.root / "origin"
        origin.mkdir()
        git(origin, "clone", "--quiet", "--bare", str(work), str(origin / f"{REPO_NAME}.git"))
        return pinned

    @property
    def raw_url(self) -> str:
        """The raw.githubusercontent.com URL of the lockfile at the pinned commit."""
        return f"https://raw.githubusercontent.com/example-org/{REPO_NAME}/{self.srcrev}/frontend/package-lock.json"

    def write_src_inc(self, text: str) -> None:
        """Replace the wisekiosk-src.inc beside the script.

        Args:
            text: the new content.
        """
        (self.pkg / "wisekiosk-src.inc").write_text(text)

    def write_src_inc_for(self, src_uri: str) -> None:
        """Replace wisekiosk-src.inc with the pinned commit and `src_uri`.

        Args:
            src_uri: the SRC_URI value.
        """
        self.write_src_inc(f'SRCREV = "{self.srcrev}"\nSRC_URI = "{src_uri}"\n')

    def run(
        self,
        scenario: dict | None = None,
        http_status: str | None = None,
        fail_replace: str | None = None,
        origin_reachable: bool = True,
        lock_body: bytes | None = None,
        args: tuple[str, ...] = (),
        extra_env: dict[str, str] | None = None,
    ) -> Result:
        """Run app-deps.py as if it sat in the sandbox, from another directory.

        Args:
            scenario: what the mock `go list` does; the codegen closure when None.
            http_status: an HTTP status the mock urlopen fails with.
            fail_replace: a file name `os.replace` fails on.
            origin_reachable: whether the redirected clone URL resolves.
            lock_body: the lockfile body the mock urlopen serves.
            args: command-line arguments for app-deps.py.
            extra_env: variables the host sets on top of the sandbox's.

        Returns:
            The outcome and what the mocks recorded.
        """
        scenario_file = self.root / "scenario.json"
        scenario_file.write_text(json.dumps(scenario or default_scenario()))
        if lock_body is not None:
            (self.root / "lock.json").write_bytes(lock_body)
        origin = self.root / ("origin" if origin_reachable else "no-such-origin")
        gitconfig = self.root / "gitconfig"
        gitconfig.write_text(
            f'[url "file://{origin}/"]\n\tinsteadOf = {GITHUB_ORG_URL}\n'
            f'[url "file://{self.root}/no-such-protocol/"]\n'
            "\tinsteadOf = http://github.com/\n\tinsteadOf = git://github.com/\n"
            "\tinsteadOf = ssh://git@github.com/\n"
        )
        env = {
            **os.environ,
            "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            "PYTHONPATH": str(self.mock_site),
            "PYTHONDONTWRITEBYTECODE": "1",
            "GIT_CONFIG_GLOBAL": str(gitconfig),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "MOCK_LOG": str(self.log),
            "MOCK_GO_SCENARIO": str(scenario_file),
            "MOCK_GOROOT": str(self.root / "goroot"),
            "MOCK_LOCK_BODY": str(self.root / "lock.json"),
            "GOMODCACHE": HOST_GOMODCACHE,
            "GOCACHE": HOST_GOCACHE,
            "TMPDIR": str(self.tmpdir),
            **HOST_GO_ENV,
            **(extra_env or {}),
        }
        for name, value in (("MOCK_HTTP_STATUS", http_status), ("MOCK_FAIL_REPLACE", fail_replace)):
            if value:
                env[name] = value
            else:
                env.pop(name, None)

        proc = subprocess.run(
            [sys.executable, "-c", LAUNCHER, str(APP_DEPS), str(self.pkg / "run-app-deps.py"), *args],
            cwd=self.elsewhere,
            env=env,
            capture_output=True,
            text=True,
        )

        events = []
        if self.log.exists():
            events = [json.loads(ln) for ln in self.log.read_text().splitlines()]
        self.log.unlink(missing_ok=True)
        return Result(rc=proc.returncode, err=proc.stderr, events=events)

    def seed_current_go_inc(self, srcrev: str | None = None, text: str | None = None) -> Path:
        """Write a .inc beside the script: stamped for `srcrev` unless `text` is given.

        Args:
            srcrev: the commit to stamp; the pin when None.
            text: the whole content, replacing the stamp.

        Returns:
            The .inc path.
        """
        path = self.pkg / GO_INC
        stamp = srcrev or self.srcrev
        path.write_text(text if text is not None else f'WISEKIOSK_GOMODS_SRCREV = "{stamp}"\nSENTINEL = "kept"\n')
        return path

    def seed_shrinkwrap(self, content: bytes = OLD_LOCKFILE, stamp: str | None = OTHER_SRCREV) -> Path:
        """Write a shrinkwrap beside the script, with a stamp file unless `stamp` is None.

        Args:
            content: the shrinkwrap bytes.
            stamp: the commit the stamp names, or None for no stamp file.

        Returns:
            The shrinkwrap path.
        """
        path = self.pkg / SHRINKWRAP
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(content)
        if stamp is not None:
            (self.pkg / STAMP).write_text(stamp)
        return path

    def assert_succeeded(self, result: Result) -> None:
        """Fail unless the run exited 0, showing its stderr.

        Args:
            result: the run.
        """
        assert result.rc == 0, f"app-deps.py exited {result.rc}; stderr was: {result.err}"

    def assert_go_refused_without_output(self, result: Result) -> None:
        """Fail unless the run exited nonzero and left no .inc and no .tmp file.

        Args:
            result: the run.
        """
        assert result.rc != 0, "the Go part should refuse and exit nonzero, but exited 0"
        assert not (self.pkg / GO_INC).exists(), "a refused Go part must write no .inc"
        assert list(self.pkg.glob("*.tmp")) == [], "a refused Go part must leave no .tmp file"

    def assert_no_shrinkwrap(self) -> None:
        """Fail if a shrinkwrap or its stamp exists beside the script."""
        assert not (self.pkg / SHRINKWRAP).exists(), "a refused npm part must write no shrinkwrap"
        assert not (self.pkg / STAMP).exists(), "a refused npm part must write no stamp"

    # ---- arguments -----------------------------------------------------------------------------

    @pytest.mark.parametrize("args", [("stray",), ("--help",), ("a", "b")], ids=["word", "flag", "two-words"])
    def test_any_argument_is_refused_before_anything_runs(self, args: tuple[str, ...]) -> None:
        """app-deps.py takes no arguments: it exits nonzero, says why, and touches nothing.

        Args:
            args: the command-line arguments.
        """
        result = self.run(args=args)

        assert result.rc != 0, "an argument should fail the run"
        assert result.err.strip() != "", "the refusal printed nothing to say why"
        assert result.events == [], f"a refused run still called a tool: {result.events}"
        assert not (self.pkg / GO_INC).exists(), "a refused run wrote the .inc"
        assert not (self.pkg / SHRINKWRAP).exists(), "a refused run wrote the shrinkwrap"

    # ---- paths: inputs and outputs are the script's siblings -----------------------------------

    def test_outputs_land_beside_the_script_not_in_the_working_directory(self) -> None:
        """Both outputs are written beside the script; the working directory stays empty."""
        result = self.run()

        self.assert_succeeded(result)
        assert (self.pkg / GO_INC).is_file(), "the .inc was not written beside the script"
        assert (self.pkg / SHRINKWRAP).is_file(), "the shrinkwrap was not written beside the script"
        assert list(self.elsewhere.iterdir()) == [], "a path was derived from the working directory"

    def test_the_go_part_runs_before_the_npm_part(self) -> None:
        """The Go closure is built before the lockfile is fetched."""
        result = self.run()
        tools = [e["tool"] for e in result.events]

        self.assert_succeeded(result)
        assert "go" in tools and "urlopen" in tools, f"the Go and npm parts did not both run: {tools}"
        assert tools.index("go") < tools.index("urlopen"), f"npm ran before Go: {tools}"

    # ---- the Go part: the pin, the clone, the toolchain ----------------------------------------

    def test_go_list_runs_in_a_clone_checked_out_at_the_pinned_commit_not_the_tip(self) -> None:
        """The clone is checked out at SRCREV even though the origin has a later commit."""
        result = self.run()

        self.assert_succeeded(result)
        assert result.go_list is not None, "go list never ran"
        assert result.go_list["go_mod"] == PINNED_GO_MOD, (
            f"go list saw {result.go_list['go_mod']!r}, not the pinned commit's go.mod"
        )

    def test_a_src_uri_without_a_protocol_parameter_clones_over_https(self) -> None:
        """A SRC_URI with no protocol= parameter clones the https URL."""
        self.write_src_inc_for(f"git://github.com/example-org/{REPO_NAME}.git")

        result = self.run()

        self.assert_succeeded(result)
        assert result.go_list is not None, "the https clone did not happen, so go list never ran"

    def test_the_toolchain_is_resolved_inside_the_apps_own_module(self) -> None:
        """`go env GOROOT` runs in the clone's backend directory, where go.mod names the toolchain."""
        result = self.run()

        self.assert_succeeded(result)
        assert result.go_resolve is not None, "go env GOROOT never ran"
        assert Path(result.go_resolve["cwd"]).name == "backend", (
            f"resolve ran in {result.go_resolve['cwd']}, not the backend directory"
        )
        assert result.go_resolve["go_mod"] == PINNED_GO_MOD, "resolve ran in a directory without the app's go.mod"

    def test_the_resolve_may_switch_toolchains(self) -> None:
        """The resolve runs with GOTOOLCHAIN=auto so the Go named by go.mod can be fetched."""
        result = self.run()
        assert result.go_resolve is not None, "go env GOROOT never ran"

        assert result.go_resolve["env"]["GOTOOLCHAIN"] == "auto", (
            f"resolve ran with GOTOOLCHAIN={result.go_resolve['env']['GOTOOLCHAIN']}"
        )

    def test_the_toolchain_download_lands_in_the_host_module_cache_not_the_scratch_one(self) -> None:
        """The resolve keeps the host GOMODCACHE, whose toolchain zips the .inc must not capture."""
        result = self.run()
        assert result.go_resolve is not None, "go env GOROOT never ran"

        assert result.go_resolve["env"]["GOMODCACHE"] == HOST_GOMODCACHE, (
            f"resolve used GOMODCACHE={result.go_resolve['env']['GOMODCACHE']}"
        )

    def test_go_list_runs_the_binary_the_resolve_selected(self) -> None:
        """`go list` is the `go` under the GOROOT the resolve printed, not the one on PATH."""
        result = self.run()
        assert result.go_list is not None, "go list never ran"
        goroot_go = str(self.root / "goroot" / "bin" / "go")

        assert result.go_list["exe"] == goroot_go, f"go list ran {result.go_list['exe']}, not {goroot_go}"

    def test_go_list_never_switches_toolchains_again(self) -> None:
        """`go list` runs with GOTOOLCHAIN=local so it cannot download a second toolchain."""
        result = self.run()
        assert result.go_list is not None, "go list never ran"

        assert result.go_list["env"]["GOTOOLCHAIN"] == "local", (
            f"go list ran with GOTOOLCHAIN={result.go_list['env']['GOTOOLCHAIN']}"
        )

    def test_go_list_walks_the_codegen_tools_dependencies(self) -> None:
        """`go list -deps` is asked about the codegen tool's own import path."""
        result = self.run()
        assert result.go_list is not None, "go list never ran"

        assert CODEGEN_TOOL in result.go_list["argv"], f"go list was run as {result.go_list['argv']}"

    def test_go_list_walks_the_package_the_backend_recipe_installs(self) -> None:
        """`go list -deps` is also asked about the recipe's GO_INSTALL package, so the backend's own modules land."""
        recipe = (APP_DEPS.parent / "wisekiosk-backend_git.bb").read_text()
        go_install = re.search(r'^GO_INSTALL = "\$\{GO_IMPORT\}/backend/(.+)"$', recipe, re.M)
        assert go_install, "wisekiosk-backend_git.bb has no GO_INSTALL under backend/"
        result = self.run()
        assert result.go_list is not None, "go list never ran"

        assert f"./{go_install.group(1)}" in result.go_list["argv"], f"go list was run as {result.go_list['argv']}"

    def test_go_list_gets_scratch_caches_under_one_temp_root(self) -> None:
        """GOMODCACHE and GOCACHE are scratch directories, siblings, never the host's."""
        result = self.run()
        assert result.go_list is not None, "go list never ran"
        env = result.go_list["env"]

        assert env["GOMODCACHE"] != HOST_GOMODCACHE, "go list used the host GOMODCACHE"
        assert env["GOCACHE"] != HOST_GOCACHE, "go list used the host GOCACHE"
        assert Path(env["GOCACHE"]).parent == Path(env["GOMODCACHE"]).parent, (
            f"the caches are not under one root: {env['GOCACHE']}, {env['GOMODCACHE']}"
        )

    def test_the_resolve_runs_with_the_pinned_go_environment_whatever_the_host_sets(self) -> None:
        """Every pin except the toolchain reaches the resolve, so a host's Go settings cannot move the closure."""
        result = self.run()
        assert result.go_resolve is not None, "go env GOROOT never ran"
        seen = {name: result.go_resolve["env"][name] for name in GO_PINS}

        assert seen == GO_PINS, f"the resolve saw {seen}, expected {GO_PINS}"

    def test_go_list_runs_with_the_pinned_go_environment_whatever_the_host_sets(self) -> None:
        """Every pin reaches `go list`, so a host's Go settings cannot move the module closure."""
        result = self.run()
        assert result.go_list is not None, "go list never ran"
        seen = {name: result.go_list["env"][name] for name in GO_PINS}

        assert seen == GO_PINS, f"go list saw {seen}, expected {GO_PINS}"

    def test_a_host_git_dir_does_not_redirect_the_clone(self) -> None:
        """A hook run exports GIT_DIR and GIT_INDEX_FILE; the clone ignores them and the decoy stays empty."""
        decoy = self.root / "decoy"
        decoy.mkdir()
        host_git = {"GIT_DIR": str(decoy), "GIT_INDEX_FILE": str(decoy / "index"), "GIT_WORK_TREE": str(decoy)}

        result = self.run(extra_env=host_git)

        self.assert_succeeded(result)
        assert result.go_list is not None, "go list never ran"
        assert result.go_list["go_mod"] == PINNED_GO_MOD, "the clone was not checked out at the pinned commit"
        assert list(decoy.iterdir()) == [], f"git wrote into the host's GIT_DIR: {list(decoy.iterdir())}"

    # ---- the Go part: the scratch workdir ------------------------------------------------------

    def test_the_scratch_workdir_is_removed_after_a_successful_run(self) -> None:
        """The clone and the scratch module caches do not outlive the run."""
        result = self.run()

        self.assert_succeeded(result)
        assert list(self.tmpdir.iterdir()) == [], f"left in TMPDIR: {list(self.tmpdir.iterdir())}"

    def test_the_scratch_workdir_is_removed_after_a_refusal(self) -> None:
        """A refused closure leaves no clone and no module cache behind."""
        result = self.run(scenario_of("", {}))

        self.assert_go_refused_without_output(result)
        assert list(self.tmpdir.iterdir()) == [], f"left in TMPDIR: {list(self.tmpdir.iterdir())}"

    def test_the_scratch_workdir_is_removed_after_a_failed_clone(self) -> None:
        """A clone that fails after the workdir exists still removes it."""
        result = self.run(origin_reachable=False)

        self.assert_go_refused_without_output(result)
        assert list(self.tmpdir.iterdir()) == [], f"left in TMPDIR: {list(self.tmpdir.iterdir())}"

    # ---- the Go part: the rendered .inc --------------------------------------------------------

    def test_the_inc_records_the_pin_the_go_part_was_rendered_from(self) -> None:
        """The .inc carries the SRCREV it was rendered for."""
        result = self.run()
        lines = (self.pkg / GO_INC).read_text().splitlines()

        self.assert_succeeded(result)
        assert f'WISEKIOSK_GOMODS_SRCREV = "{self.srcrev}"' in lines, (
            f"no SRCREV stamp for {self.srcrev} in {lines[:4]}"
        )

    def test_a_module_with_both_files_gets_the_exact_entry_pair_zip_then_mod(self) -> None:
        """A module with a .zip and a .mod yields two exact SRC_URI pairs, zip first."""
        codegen_path, codegen_version = CODEGEN_MODULE
        zip_text, mod_text = "a fixture zip payload", "module example.com/a\n\ngo 1.24\n"
        scenario = scenario_of(
            deps_stream(module_object(codegen_path, codegen_version), module_object("example.com/a", "v1.0.0")),
            {
                cache_path(codegen_path, codegen_version, "zip"): CODEGEN_ZIP,
                cache_path("example.com/a", "v1.0.0", "zip"): zip_text,
                cache_path("example.com/a", "v1.0.0", "mod"): mod_text,
            },
        )

        result = self.run(scenario)
        want = (
            entry_lines("example.com/a", "v1.0.0", "zip", zip_text)
            + entry_lines("example.com/a", "v1.0.0", "mod", mod_text)
            + entry_lines(codegen_path, codegen_version, "zip", CODEGEN_ZIP)
        )

        self.assert_succeeded(result)
        assert src_uri_lines((self.pkg / GO_INC).read_text()) == want, (
            "the rendered SRC_URI lines differ from the exact pairs expected"
        )

    def test_a_version_with_only_a_mod_emits_the_mod_entry_alone(self) -> None:
        """A version that has a .mod and no .zip gets a .mod entry and no .zip entry."""
        mod_text = "module example.com/modonly\n\ngo 1.24\n"
        scenario = default_scenario()
        scenario["files"][cache_path("example.com/modonly", "v0.1.0", "mod")] = mod_text

        result = self.run(scenario)
        lines = src_uri_lines((self.pkg / GO_INC).read_text())

        self.assert_succeeded(result)
        assert lines[:2] == entry_lines("example.com/modonly", "v0.1.0", "mod", mod_text), (
            f"the mod-only entry is wrong: {lines[:2]}"
        )
        assert len(lines) == 4, f"expected the mod entry pair and the codegen pair, got {lines}"
        assert not any("modonly" in ln and ".zip" in ln for ln in lines), (
            "a .zip entry was emitted for a version that has none"
        )

    def test_entries_sort_by_escaped_path_then_version_with_zip_before_mod(self) -> None:
        """Entries order by escaped path, then version, then zip before mod."""
        codegen_path, codegen_version = CODEGEN_MODULE
        files = {
            ("example.com/b", "v1.0.0", "zip"): "b-zip",
            ("example.com/b", "v1.0.0", "mod"): "b-mod",
            ("example.com/!foo", "v1.0.0", "zip"): "foo-zip",
            ("example.com/!foo", "v1.0.0", "mod"): "foo-mod",
            ("example.com/a", "v2.0.0", "mod"): "a-v2-mod",
            ("example.com/a", "v1.0.0", "zip"): "a-v1-zip",
            ("example.com/a", "v1.0.0", "mod"): "a-v1-mod",
            (codegen_path, codegen_version, "zip"): CODEGEN_ZIP,
        }
        scenario = scenario_of(
            deps_stream(
                module_object("example.com/b", "v1.0.0"),
                module_object("example.com/Foo", "v1.0.0"),
                module_object("example.com/a", "v1.0.0"),
                module_object(codegen_path, codegen_version),
            ),
            {cache_path(*key): text for key, text in files.items()},
        )
        order = [
            ("example.com/!foo", "v1.0.0", "zip"),
            ("example.com/!foo", "v1.0.0", "mod"),
            ("example.com/a", "v1.0.0", "zip"),
            ("example.com/a", "v1.0.0", "mod"),
            ("example.com/a", "v2.0.0", "mod"),
            ("example.com/b", "v1.0.0", "zip"),
            ("example.com/b", "v1.0.0", "mod"),
            (codegen_path, codegen_version, "zip"),
        ]
        want = []
        for key in order:
            want += entry_lines(*key, files[key])

        result = self.run(scenario)

        self.assert_succeeded(result)
        assert src_uri_lines((self.pkg / GO_INC).read_text()) == want, (
            "the entries are not ordered by escaped path, version, then zip before mod"
        )

    def test_the_main_module_a_std_package_and_repeats_are_not_demanded_from_the_cache(self) -> None:
        """The main module, std packages and repeats need no cache file and add no entry."""
        codegen_path, codegen_version = CODEGEN_MODULE
        scenario = scenario_of(
            deps_stream(
                module_object("example.com/mainmod", "", main=True),
                {"Dir": "/goroot/src/fmt"},
                module_object(codegen_path, codegen_version),
                module_object(codegen_path, codegen_version),
            ),
            {cache_path(codegen_path, codegen_version, "zip"): CODEGEN_ZIP},
        )

        result = self.run(scenario)

        self.assert_succeeded(result)
        assert "mainmod" not in (self.pkg / GO_INC).read_text(), "the main module was rendered"

    def test_the_inc_is_written_whole_with_no_tmp_sibling(self) -> None:
        """The .inc is renamed into place; no .tmp file is left beside it."""
        result = self.run()

        self.assert_succeeded(result)
        assert list(self.pkg.glob("*.tmp")) == [], "a .tmp file was left beside the .inc"

    # ---- the Go part: refusals -----------------------------------------------------------------

    def test_empty_go_list_output_is_refused_naming_the_codegen_tool(self) -> None:
        """An empty `go list` output cannot be trusted and is refused, naming the tool."""
        result = self.run(scenario_of("", {}))

        self.assert_go_refused_without_output(result)
        assert CODEGEN_TOOL in result.err, f"the refusal does not name the tool: {result.err}"

    def test_a_deps_list_without_the_codegen_module_is_refused_even_when_complete(self) -> None:
        """A complete closure that lacks the codegen module is refused."""
        scenario = scenario_of(
            deps_stream(module_object("gopkg.in/yaml.v3", "v3.0.1")),
            {cache_path("gopkg.in/yaml.v3", "v3.0.1", "zip"): "yaml zip payload"},
        )

        result = self.run(scenario)

        self.assert_go_refused_without_output(result)
        assert CODEGEN_TOOL in result.err, f"the refusal does not name the tool: {result.err}"

    def test_a_module_that_is_only_a_string_prefix_of_the_codegen_path_is_not_the_codegen_module(self) -> None:
        """A module whose path is a prefix of the tool's path, short of a `/`, does not count."""
        scenario = scenario_of(
            deps_stream(module_object("github.com/oapi-codegen/oapi", "v1.0.0")),
            {cache_path("github.com/oapi-codegen/oapi", "v1.0.0", "zip"): "near miss payload"},
        )

        result = self.run(scenario)

        self.assert_go_refused_without_output(result)
        assert CODEGEN_TOOL in result.err, f"the refusal does not name the tool: {result.err}"

    def test_a_module_whose_zip_never_reached_the_cache_is_refused_by_name(self) -> None:
        """A reported module with no .zip in the cache is refused, and only it is named."""
        codegen_path, codegen_version = CODEGEN_MODULE
        scenario = scenario_of(
            deps_stream(module_object(codegen_path, codegen_version), module_object("example.com/needed", "v1.0.0")),
            {
                cache_path(codegen_path, codegen_version, "zip"): CODEGEN_ZIP,
                cache_path("example.com/needed", "v1.0.0", "mod"): "module example.com/needed\n",
            },
        )

        result = self.run(scenario)

        self.assert_go_refused_without_output(result)
        assert "example.com/needed@v1.0.0" in result.err, f"the missing module is not named: {result.err}"
        assert f"{codegen_path}@{codegen_version}" not in result.err, (
            f"a module whose zip is present was named as missing: {result.err}"
        )

    def test_an_uppercase_module_path_is_looked_up_under_its_escaped_directory(self) -> None:
        """A module path with an uppercase letter is found under Go's `!`-escaped directory."""
        codegen_path, codegen_version = CODEGEN_MODULE
        scenario = scenario_of(
            deps_stream(module_object(codegen_path, codegen_version), module_object("example.com/Foo", "v1.0.0")),
            {
                cache_path(codegen_path, codegen_version, "zip"): CODEGEN_ZIP,
                cache_path("example.com/!foo", "v1.0.0", "zip"): "foo zip payload",
            },
        )

        result = self.run(scenario)

        self.assert_succeeded(result)

    def test_a_failed_clone_exits_nonzero_and_writes_no_inc(self) -> None:
        """An unreachable origin fails the run and leaves no .inc."""
        result = self.run(origin_reachable=False)

        self.assert_go_refused_without_output(result)

    # ---- the Go part: skip when current --------------------------------------------------------

    def test_a_current_inc_is_left_alone_and_go_is_never_run(self) -> None:
        """An .inc already stamped for the pin is not rewritten and `go` is not called."""
        inc = self.seed_current_go_inc()
        before = inc.read_bytes()

        result = self.run()

        self.assert_succeeded(result)
        assert inc.read_bytes() == before, "a current .inc was rewritten"
        assert result.go_calls == [], f"go ran against a current .inc: {result.go_calls}"

    @pytest.mark.parametrize(
        "text",
        [
            'WISEKIOSK_GOMODS_SRCREV = "{other}"\n',
            'SRC_URI += "https://example.invalid/x.zip"\n',
        ],
        ids=["stamp-for-another-commit", "no-stamp-variable"],
    )
    def test_an_inc_that_is_not_current_is_regenerated(self, text: str) -> None:
        """An .inc stamped for another commit, or not stamped, is rebuilt for the pin.

        Args:
            text: the .inc content, with `{other}` for another commit.
        """
        inc = self.seed_current_go_inc(text=text.format(other=OTHER_SRCREV))

        result = self.run()

        self.assert_succeeded(result)
        assert f'WISEKIOSK_GOMODS_SRCREV = "{self.srcrev}"' in inc.read_text().splitlines(), (
            "the stale .inc was not regenerated for the pin"
        )
        assert result.go_list is not None, "go list never ran for the stale .inc"

    # ---- the npm part: the fetch ---------------------------------------------------------------

    def test_the_lockfile_is_fetched_from_the_raw_url_for_the_pinned_commit(self) -> None:
        """Exactly one URL is fetched: the lockfile at the pinned commit on raw.githubusercontent."""
        result = self.run()

        self.assert_succeeded(result)
        assert result.requested_urls == [self.raw_url], f"fetched {result.requested_urls}, expected {[self.raw_url]}"

    def test_the_shrinkwrap_is_the_fetched_bytes_verbatim_with_the_exact_srcrev_stamp(self) -> None:
        """The shrinkwrap is the fetched body byte for byte, and its stamp is the bare SRCREV."""
        result = self.run()

        self.assert_succeeded(result)
        assert (self.pkg / SHRINKWRAP).read_bytes() == LOCKFILE, "the shrinkwrap differs from the fetch"
        assert (self.pkg / STAMP).read_text() == self.srcrev, "the stamp is not exactly the SRCREV"

    def test_a_missing_wisekiosk_frontend_directory_is_created(self) -> None:
        """The shrinkwrap's directory is created when absent."""
        assert not (self.pkg / "wisekiosk-frontend").exists(), "the sandbox already has the directory"

        result = self.run()

        self.assert_succeeded(result)
        assert (self.pkg / SHRINKWRAP).read_bytes() == LOCKFILE, "the shrinkwrap was not written"

    def test_a_clone_url_without_a_dot_git_suffix_gives_the_same_raw_url(self) -> None:
        """A clone URL written without `.git` yields the same raw URL as one with it."""
        self.write_src_inc_for(f"git://github.com/example-org/{REPO_NAME};protocol=https")

        result = self.run()

        self.assert_succeeded(result)
        assert result.requested_urls == [self.raw_url], f"fetched {result.requested_urls}, expected {[self.raw_url]}"

    def test_a_clone_url_that_is_not_github_com_exits_nonzero_and_writes_no_shrinkwrap(self) -> None:
        """A non-github.com clone URL has no raw URL; the run fails and writes nothing."""
        self.write_src_inc_for(f"git://example.invalid/{REPO_NAME}.git;protocol=https")
        self.seed_current_go_inc()

        result = self.run()

        assert result.rc != 0, "a clone URL that is not github.com should fail the run"
        self.assert_no_shrinkwrap()

    def test_an_http_error_exits_nonzero_naming_the_status_and_writes_nothing(self) -> None:
        """A 404 on the lockfile fails the run, names the status and writes nothing."""
        result = self.run(http_status="404")

        assert result.rc != 0, "an HTTP 404 should fail the run"
        assert "404" in result.err, f"the status is not named: {result.err}"
        self.assert_no_shrinkwrap()

    # ---- the npm part: skip when current -------------------------------------------------------

    def test_a_shrinkwrap_with_a_matching_stamp_is_current_and_not_fetched(self) -> None:
        """A shrinkwrap whose stamp matches the pin is kept and nothing is fetched."""
        path = self.seed_shrinkwrap(stamp=self.srcrev)

        result = self.run()

        self.assert_succeeded(result)
        assert result.requested_urls == [], f"a current shrinkwrap was refetched: {result.requested_urls}"
        assert path.read_bytes() == OLD_LOCKFILE, "a current shrinkwrap was rewritten"
        assert (self.pkg / STAMP).read_text() == self.srcrev, "the stamp changed"

    def test_a_stamp_with_no_shrinkwrap_is_not_current(self) -> None:
        """A stamp file with no shrinkwrap beside it is stale: the lockfile is fetched."""
        (self.pkg / "wisekiosk-frontend").mkdir()
        (self.pkg / STAMP).write_text(self.srcrev)

        result = self.run()

        self.assert_succeeded(result)
        assert len(result.requested_urls) == 1, f"expected one fetch, got {result.requested_urls}"
        assert (self.pkg / SHRINKWRAP).read_bytes() == LOCKFILE, "the shrinkwrap was not written"

    def test_a_shrinkwrap_with_no_stamp_is_not_current(self) -> None:
        """A shrinkwrap with no stamp is stale: it is refetched and stamped."""
        self.seed_shrinkwrap(stamp=None)

        result = self.run()

        self.assert_succeeded(result)
        assert len(result.requested_urls) == 1, f"expected one fetch, got {result.requested_urls}"
        assert (self.pkg / SHRINKWRAP).read_bytes() == LOCKFILE, "the shrinkwrap was not replaced"
        assert (self.pkg / STAMP).read_text() == self.srcrev, "the shrinkwrap was not stamped"

    def test_a_stamp_naming_a_different_commit_is_not_current(self) -> None:
        """A shrinkwrap stamped for another commit is refetched and restamped."""
        self.seed_shrinkwrap(stamp=OTHER_SRCREV)

        result = self.run()

        self.assert_succeeded(result)
        assert len(result.requested_urls) == 1, f"expected one fetch, got {result.requested_urls}"
        assert (self.pkg / SHRINKWRAP).read_bytes() == LOCKFILE, "the shrinkwrap was not replaced"
        assert (self.pkg / STAMP).read_text() == self.srcrev, "the stamp was not updated"

    # ---- the npm part: refusals and interrupted writes -----------------------------------------

    def test_invalid_json_exits_nonzero_and_leaves_no_shrinkwrap_and_no_stamp(self) -> None:
        """A fetched body that is not JSON fails the run and writes nothing."""
        result = self.run(lock_body=NOT_JSON)

        assert result.rc != 0, "invalid JSON should fail the run"
        self.assert_no_shrinkwrap()

    def test_invalid_json_leaves_an_existing_shrinkwrap_and_its_stamp_untouched(self) -> None:
        """A bad fetch does not clobber the previous shrinkwrap or its stamp."""
        path = self.seed_shrinkwrap(content=LOCKFILE, stamp=OTHER_SRCREV)

        result = self.run(lock_body=NOT_JSON)

        assert result.rc != 0, "invalid JSON should fail the run"
        assert path.read_bytes() == LOCKFILE, "the previous shrinkwrap was overwritten"
        assert (self.pkg / STAMP).read_text() == OTHER_SRCREV, "the previous stamp was changed"

    def test_an_interrupted_replace_exits_nonzero_and_reads_as_stale_on_the_next_run(self) -> None:
        """A crash during the replace fails the run, leaves no stamp, and the next run recovers."""
        path = self.seed_shrinkwrap(content=OLD_LOCKFILE, stamp=OTHER_SRCREV)

        failed = self.run(fail_replace="npm-shrinkwrap.json")

        assert failed.rc != 0, "a crash mid-replace should fail the run"
        assert path.read_bytes() == OLD_LOCKFILE, "the old shrinkwrap was lost to the crash"
        assert not (self.pkg / STAMP).exists(), "the stale stamp survived, so the next run would skip"
        assert list((self.pkg / "wisekiosk-frontend").glob("*.tmp")) == [], "a .tmp file was left"

        retried = self.run()

        self.assert_succeeded(retried)
        assert len(retried.requested_urls) == 1, "the retry did not refetch the lockfile"
        assert path.read_bytes() == LOCKFILE, "the retry did not write the shrinkwrap"
        assert (self.pkg / STAMP).read_text() == self.srcrev, "the retry did not stamp it"

    # ---- both parts ----------------------------------------------------------------------------

    def test_a_failing_go_part_makes_the_whole_run_exit_nonzero(self) -> None:
        """A Go refusal is the run's exit status."""
        result = self.run(scenario_of("", {}))

        assert result.rc != 0, "a failing Go part should fail the run"

    def test_a_failing_npm_part_makes_the_whole_run_exit_nonzero_after_the_go_part_wrote_its_inc(self) -> None:
        """An npm failure fails the run, but the Go part's .inc is already written."""
        result = self.run(http_status="404")

        assert result.rc != 0, "a failing npm part should fail the run"
        assert f'WISEKIOSK_GOMODS_SRCREV = "{self.srcrev}"' in (self.pkg / GO_INC).read_text(), (
            "the Go part's .inc was not written"
        )

    def test_a_second_run_on_a_current_tree_succeeds_and_touches_neither_network(self) -> None:
        """Once both outputs are current, a rerun calls no tool and changes nothing."""
        first = self.run()
        inc = (self.pkg / GO_INC).read_bytes()

        second = self.run()

        self.assert_succeeded(first)
        self.assert_succeeded(second)
        assert second.events == [], f"a current tree still called a tool: {second.events}"
        assert (self.pkg / GO_INC).read_bytes() == inc, "the .inc changed on a no-op run"
        assert (self.pkg / SHRINKWRAP).read_bytes() == LOCKFILE, "the shrinkwrap changed"
