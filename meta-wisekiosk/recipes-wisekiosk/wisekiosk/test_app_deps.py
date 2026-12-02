"""Behaviour of app-deps.py, the WiseKiosk build-input writer beside this file.

app-deps.py takes no arguments. It reads the pin from the wisekiosk-src.inc beside it, then writes
two gitignored build inputs, also beside it: the Go part writes wisekiosk-backend-go-mods.inc (the
checksummed Go module closure oapi-codegen needs), and the npm part writes
wisekiosk-frontend/npm-shrinkwrap.json with its `.srcrev` stamp. The Go part runs first. Any
failure exits nonzero.

Every case runs a copy of the script in a scratch directory as a subprocess, from a different
working directory, so a path derived from the working directory shows up as a failure. The network
and the toolchain are stand-ins: `git` and `go` are scripts first on PATH, and a sitecustomize on
PYTHONPATH replaces `urllib.request.urlopen` and, on request, makes `os.replace` fail. Nothing
reaches the real network, a real clone or a real Go toolchain.
"""
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

APP_DEPS = Path(__file__).resolve().parent / "app-deps.py"

SRCREV = "a" * 40
OTHER_SRCREV = "f" * 40
CLONE_URL = "https://github.com/example-org/WiseKiosk.git"
RAW_URL = (f"https://raw.githubusercontent.com/example-org/WiseKiosk/{SRCREV}"
           "/frontend/package-lock.json")
CODEGEN_TOOL = "github.com/oapi-codegen/oapi-codegen/v2/cmd/oapi-codegen"
CODEGEN_MODULE = ("github.com/oapi-codegen/oapi-codegen/v2", "v2.4.1")
LOCKFILE = b'{"lockfileVersion": 3, "packages": {}}'
HOST_GOMODCACHE = "/nonexistent/host/gomodcache"
HOST_GOCACHE = "/nonexistent/host/go-build"

SRC_INC = (
    "HOMEPAGE = \"https://github.com/example-org/WiseKiosk\"\n"
    "\n"
    f'SRC_URI = "git://github.com/example-org/WiseKiosk.git;protocol=https;branch=main"\n'
    f'SRCREV = "{SRCREV}"\n'
)

GO_INC = "wisekiosk-backend-go-mods.inc"
SHRINKWRAP = "wisekiosk-frontend/npm-shrinkwrap.json"
STAMP = "wisekiosk-frontend/npm-shrinkwrap.json.srcrev"

SITECUSTOMIZE = '''
import json, os, urllib.error, urllib.request


def _record(event):
    log = os.environ.get("FAKE_LOG")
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
    status = os.environ.get("FAKE_HTTP_STATUS")
    if status:
        raise urllib.error.HTTPError(requested, int(status), "Not Found", None, None)
    with open(os.environ["FAKE_LOCK_BODY"], "rb") as f:
        return _Response(f.read())


urllib.request.urlopen = _urlopen

_real_replace = os.replace


def _replace(src, dst, *a, **k):
    if os.path.basename(os.fspath(dst)) == os.environ.get("FAKE_FAIL_REPLACE"):
        raise OSError("simulated crash mid-replace")
    return _real_replace(src, dst, *a, **k)


os.replace = _replace
'''

FAKE_GIT = '''#!{py}
import json, os, subprocess, sys
argv = sys.argv[1:]


def record(event):
    with open(os.environ["FAKE_LOG"], "a") as f:
        f.write(json.dumps(event) + "\\n")


if argv[:1] == ["clone"]:
    record({{"tool": "git", "op": "clone", "argv": argv}})
    if os.environ.get("FAKE_GIT_FAIL"):
        sys.exit(128)
    repo = argv[-1]
    os.makedirs(os.path.join(repo, "backend"))
    with open(os.path.join(repo, "backend", "go.mod"), "w") as f:
        f.write("module example.com/fixture\\n\\ngo 1.27\\n")
    sys.exit(0)
if "checkout" in argv:
    record({{"tool": "git", "op": "checkout", "argv": argv}})
    sys.exit(0)
os.execv(os.environ["REAL_GIT"], [os.environ["REAL_GIT"]] + argv)
'''

FAKE_GO = '''#!{py}
import json, os, sys
argv = sys.argv[1:]


def record(event):
    with open(os.environ["FAKE_LOG"], "a") as f:
        f.write(json.dumps(event) + "\\n")


seen_env = {{k: os.environ.get(k) for k in ("GOTOOLCHAIN", "GOMODCACHE", "GOCACHE")}}
if argv == ["env", "GOROOT"]:
    record({{"tool": "go", "op": "env", "exe": sys.argv[0], "cwd": os.getcwd(), "env": seen_env}})
    print(os.environ["FAKE_GOROOT"])
    sys.exit(0)
if argv[:1] == ["list"]:
    record({{"tool": "go", "op": "list", "exe": sys.argv[0], "argv": argv,
            "cwd": os.getcwd(), "env": seen_env}})
    with open(os.environ["FAKE_GO_SCENARIO"]) as f:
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
'''


def cache_path(escaped, version, ext):
    return f"cache/download/{escaped}/@v/{version}.{ext}"


def module_object(path, version, main=False):
    module = {"Path": path, "Version": version}
    if main:
        module["Main"] = True
    return {"Dir": "/x", "Module": module}


def deps_stream(*objects):
    """`go list -json -deps` output: concatenated pretty-printed objects."""
    return "\n".join(json.dumps(o, indent=2) for o in objects)


def scenario_of(stream, files):
    return {"stream": stream, "files": files}


def default_scenario():
    path, version = CODEGEN_MODULE
    return scenario_of(
        deps_stream(module_object(path, version)),
        {cache_path(path, version, "zip"): "codegen zip payload"})


def entry_lines(escaped, version, ext, content):
    """The SRC_URI pair bitbake reads for one module file."""
    digest = hashlib.sha256(f"{escaped}@{version}.{ext}".encode()).hexdigest()
    ident = f"gomod_{digest[:16]}"
    sha256hex = hashlib.sha256(content.encode()).hexdigest()
    return [
        f'SRC_URI += "https://proxy.golang.org/{escaped}/@v/{version}.{ext};'
        f'downloadfilename=gomod/{escaped}/@v/{version}.{ext};'
        f'subdir=goproxy/{escaped}/@v;unpack=0;name={ident}"',
        f'SRC_URI[{ident}.sha256sum] = "{sha256hex}"',
    ]


def src_uri_lines(text):
    return [ln for ln in text.splitlines() if ln.startswith("SRC_URI")]


@pytest.fixture
def sandbox(tmp_path):
    root = tmp_path / "sb"
    bin_dir = root / "bin"
    goroot_bin = root / "goroot" / "bin"
    stub_dir = root / "stub"
    pkg = root / "wisekiosk"
    elsewhere = root / "elsewhere"
    for d in (bin_dir, goroot_bin, stub_dir, pkg, elsewhere):
        d.mkdir(parents=True)

    for target, template in ((bin_dir / "git", FAKE_GIT), (bin_dir / "go", FAKE_GO),
                             (goroot_bin / "go", FAKE_GO)):
        target.write_text(template.format(py=sys.executable))
        target.chmod(target.stat().st_mode | stat.S_IXUSR)
    (stub_dir / "sitecustomize.py").write_text(SITECUSTOMIZE)
    (pkg / "wisekiosk-src.inc").write_text(SRC_INC)
    (root / "lock.json").write_bytes(LOCKFILE)

    return SimpleNamespace(root=root, bin=bin_dir, stub=stub_dir, pkg=pkg,
                           elsewhere=elsewhere, log=root / "log.jsonl",
                           real_git=shutil.which("git"))


def run(sb, scenario=None, http_status=None, fail_replace=None, git_fail=False,
        lock_body=None):
    """Run the sandbox copy of app-deps.py from another directory. Returns the
    process, the recorded events and the scenario in force."""
    assert APP_DEPS.is_file(), f"{APP_DEPS} does not exist"
    shutil.copy(APP_DEPS, sb.pkg / "app-deps.py")
    scenario = scenario or default_scenario()
    scenario_file = sb.root / "scenario.json"
    scenario_file.write_text(json.dumps(scenario))
    if lock_body is not None:
        (sb.root / "lock.json").write_bytes(lock_body)
    env = {
        **os.environ,
        "PATH": f"{sb.bin}{os.pathsep}{os.environ['PATH']}",
        "PYTHONPATH": str(sb.stub),
        "PYTHONDONTWRITEBYTECODE": "1",
        "REAL_GIT": sb.real_git,
        "FAKE_LOG": str(sb.log),
        "FAKE_GO_SCENARIO": str(scenario_file),
        "FAKE_GOROOT": str(sb.root / "goroot"),
        "FAKE_LOCK_BODY": str(sb.root / "lock.json"),
        "GOMODCACHE": HOST_GOMODCACHE,
        "GOCACHE": HOST_GOCACHE,
    }
    for name, value in (("FAKE_HTTP_STATUS", http_status),
                        ("FAKE_FAIL_REPLACE", fail_replace),
                        ("FAKE_GIT_FAIL", "1" if git_fail else None)):
        if value:
            env[name] = value
        else:
            env.pop(name, None)
    proc = subprocess.run([sys.executable, str(sb.pkg / "app-deps.py")],
                          cwd=sb.elsewhere, env=env, capture_output=True, text=True)
    events = []
    if sb.log.exists():
        events = [json.loads(ln) for ln in sb.log.read_text().splitlines()]
    sb.log.unlink(missing_ok=True)
    return SimpleNamespace(proc=proc, events=events, rc=proc.returncode,
                           err=proc.stderr)


def ops(result, tool):
    return [e for e in result.events if e["tool"] == tool]


def seed_current_go_inc(sb, srcrev=SRCREV, text=None):
    path = sb.pkg / GO_INC
    path.write_text(text if text is not None else
                    f'WISEKIOSK_GOMODS_SRCREV = "{srcrev}"\nSENTINEL = "kept"\n')
    return path


def seed_shrinkwrap(sb, content=b'{"old": true}', stamp=OTHER_SRCREV):
    path = sb.pkg / SHRINKWRAP
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(content)
    if stamp is not None:
        (sb.pkg / STAMP).write_text(stamp)
    return path


# ---- paths: inputs and outputs are the script's siblings ---------------------------------------

def test_outputs_land_beside_the_script_not_in_the_working_directory(sandbox):
    result = run(sandbox)
    assert result.rc == 0, result.err
    assert (sandbox.pkg / GO_INC).is_file()
    assert (sandbox.pkg / SHRINKWRAP).is_file()
    assert list(sandbox.elsewhere.iterdir()) == []


def test_the_go_part_runs_before_the_npm_part(sandbox):
    result = run(sandbox)
    assert result.rc == 0, result.err
    tools = [e["tool"] for e in result.events]
    assert "git" in tools and "urlopen" in tools
    assert tools.index("git") < tools.index("urlopen")


# ---- the Go part: the pin, the clone, the toolchain ---------------------------------------------

def test_clones_the_pinned_commit_of_the_url_the_src_inc_names(sandbox):
    result = run(sandbox)
    assert result.rc == 0, result.err
    clone = ops(result, "git")[0]
    assert clone["op"] == "clone"
    assert CLONE_URL in clone["argv"]
    checkout = [e for e in ops(result, "git") if e["op"] == "checkout"]
    assert len(checkout) == 1 and SRCREV in checkout[0]["argv"]


def test_a_src_uri_without_a_protocol_parameter_clones_over_https(sandbox):
    (sandbox.pkg / "wisekiosk-src.inc").write_text(
        f'SRCREV = "{SRCREV}"\n'
        'SRC_URI = "git://github.com/example-org/WiseKiosk.git"\n')
    result = run(sandbox)
    assert result.rc == 0, result.err
    assert CLONE_URL in ops(result, "git")[0]["argv"]


def test_the_toolchain_is_resolved_in_the_app_module_and_go_list_runs_that_binary(sandbox):
    result = run(sandbox)
    assert result.rc == 0, result.err
    clone = ops(result, "git")[0]
    repo = clone["argv"][-1]
    resolve = [e for e in ops(result, "go") if e["op"] == "env"][0]
    listing = [e for e in ops(result, "go") if e["op"] == "list"][0]

    assert os.path.realpath(resolve["cwd"]) == os.path.realpath(os.path.join(repo, "backend"))
    assert resolve["env"]["GOTOOLCHAIN"] == "auto"
    assert resolve["env"]["GOMODCACHE"] == HOST_GOMODCACHE
    assert listing["exe"] == str(sandbox.root / "goroot" / "bin" / "go")
    assert listing["env"]["GOTOOLCHAIN"] == "local"
    assert CODEGEN_TOOL in listing["argv"]


def test_go_list_gets_scratch_caches_under_one_temp_root(sandbox):
    result = run(sandbox)
    assert result.rc == 0, result.err
    listing = [e for e in ops(result, "go") if e["op"] == "list"][0]
    gomodcache, gocache = listing["env"]["GOMODCACHE"], listing["env"]["GOCACHE"]
    assert gomodcache != HOST_GOMODCACHE
    assert gocache != HOST_GOCACHE
    assert Path(gocache).parent == Path(gomodcache).parent


# ---- the Go part: the rendered .inc -------------------------------------------------------------

def test_the_inc_records_the_pin_the_go_part_was_rendered_from(sandbox):
    result = run(sandbox)
    assert result.rc == 0, result.err
    lines = (sandbox.pkg / GO_INC).read_text().splitlines()
    assert f'WISEKIOSK_GOMODS_SRCREV = "{SRCREV}"' in lines


def test_a_module_with_both_files_gets_the_exact_entry_pair_zip_then_mod(sandbox):
    codegen_path, codegen_version = CODEGEN_MODULE
    zip_text, mod_text = "a fixture zip payload", "module example.com/a\n\ngo 1.24\n"
    scenario = scenario_of(
        deps_stream(module_object(codegen_path, codegen_version),
                    module_object("example.com/a", "v1.0.0")),
        {cache_path(codegen_path, codegen_version, "zip"): "codegen zip payload",
         cache_path("example.com/a", "v1.0.0", "zip"): zip_text,
         cache_path("example.com/a", "v1.0.0", "mod"): mod_text})
    result = run(sandbox, scenario)
    assert result.rc == 0, result.err
    want = (entry_lines("example.com/a", "v1.0.0", "zip", zip_text)
            + entry_lines("example.com/a", "v1.0.0", "mod", mod_text)
            + entry_lines(codegen_path, codegen_version, "zip", "codegen zip payload"))
    assert src_uri_lines((sandbox.pkg / GO_INC).read_text()) == want


def test_a_version_with_only_a_mod_emits_the_mod_entry_alone(sandbox):
    codegen_path, codegen_version = CODEGEN_MODULE
    mod_text = "module example.com/modonly\n\ngo 1.24\n"
    scenario = default_scenario()
    scenario["files"][cache_path("example.com/modonly", "v0.1.0", "mod")] = mod_text
    result = run(sandbox, scenario)
    assert result.rc == 0, result.err
    lines = src_uri_lines((sandbox.pkg / GO_INC).read_text())
    assert lines[:2] == entry_lines("example.com/modonly", "v0.1.0", "mod", mod_text)
    assert len(lines) == 4
    assert not any("modonly" in ln and ".zip" in ln for ln in lines)


def test_entries_sort_by_escaped_path_then_version_with_zip_before_mod(sandbox):
    codegen_path, codegen_version = CODEGEN_MODULE
    files = {
        ("example.com/b", "v1.0.0", "zip"): "b-zip",
        ("example.com/b", "v1.0.0", "mod"): "b-mod",
        ("example.com/!foo", "v1.0.0", "zip"): "foo-zip",
        ("example.com/!foo", "v1.0.0", "mod"): "foo-mod",
        ("example.com/a", "v2.0.0", "mod"): "a-v2-mod",
        ("example.com/a", "v1.0.0", "zip"): "a-v1-zip",
        ("example.com/a", "v1.0.0", "mod"): "a-v1-mod",
        (codegen_path, codegen_version, "zip"): "codegen zip payload",
    }
    scenario = scenario_of(
        deps_stream(module_object("example.com/b", "v1.0.0"),
                    module_object("example.com/Foo", "v1.0.0"),
                    module_object("example.com/a", "v1.0.0"),
                    module_object(codegen_path, codegen_version)),
        {cache_path(*key): text for key, text in files.items()})
    result = run(sandbox, scenario)
    assert result.rc == 0, result.err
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
    assert src_uri_lines((sandbox.pkg / GO_INC).read_text()) == want


def test_the_main_module_a_std_package_and_repeats_are_not_demanded_from_the_cache(sandbox):
    codegen_path, codegen_version = CODEGEN_MODULE
    scenario = scenario_of(
        deps_stream(module_object("example.com/mainmod", "", main=True),
                    {"Dir": "/goroot/src/fmt"},
                    module_object(codegen_path, codegen_version),
                    module_object(codegen_path, codegen_version)),
        {cache_path(codegen_path, codegen_version, "zip"): "codegen zip payload"})
    result = run(sandbox, scenario)
    assert result.rc == 0, result.err
    assert "mainmod" not in (sandbox.pkg / GO_INC).read_text()


def test_the_inc_is_written_whole_with_no_tmp_sibling(sandbox):
    result = run(sandbox)
    assert result.rc == 0, result.err
    assert list(sandbox.pkg.glob("*.tmp")) == []


# ---- the Go part: refusals ----------------------------------------------------------------------

def assert_go_refused_without_output(sandbox, result):
    assert result.rc != 0
    assert not (sandbox.pkg / GO_INC).exists()
    assert list(sandbox.pkg.glob("*.tmp")) == []


def test_empty_go_list_output_is_refused_naming_the_codegen_tool(sandbox):
    result = run(sandbox, scenario_of("", {}))
    assert_go_refused_without_output(sandbox, result)
    assert CODEGEN_TOOL in result.err


def test_a_deps_list_without_the_codegen_module_is_refused_even_when_complete(sandbox):
    scenario = scenario_of(
        deps_stream(module_object("gopkg.in/yaml.v3", "v3.0.1")),
        {cache_path("gopkg.in/yaml.v3", "v3.0.1", "zip"): "yaml zip payload"})
    result = run(sandbox, scenario)
    assert_go_refused_without_output(sandbox, result)
    assert CODEGEN_TOOL in result.err


def test_a_module_that_is_only_a_string_prefix_of_the_codegen_path_is_not_the_codegen_module(sandbox):
    scenario = scenario_of(
        deps_stream(module_object("github.com/oapi-codegen/oapi", "v1.0.0")),
        {cache_path("github.com/oapi-codegen/oapi", "v1.0.0", "zip"): "near miss payload"})
    result = run(sandbox, scenario)
    assert_go_refused_without_output(sandbox, result)
    assert CODEGEN_TOOL in result.err


def test_a_module_whose_zip_never_reached_the_cache_is_refused_by_name(sandbox):
    codegen_path, codegen_version = CODEGEN_MODULE
    scenario = scenario_of(
        deps_stream(module_object(codegen_path, codegen_version),
                    module_object("example.com/needed", "v1.0.0")),
        {cache_path(codegen_path, codegen_version, "zip"): "codegen zip payload",
         cache_path("example.com/needed", "v1.0.0", "mod"): "module example.com/needed\n"})
    result = run(sandbox, scenario)
    assert_go_refused_without_output(sandbox, result)
    assert "example.com/needed@v1.0.0" in result.err
    assert f"{codegen_path}@{codegen_version}" not in result.err


def test_an_uppercase_module_path_is_looked_up_under_its_escaped_directory(sandbox):
    codegen_path, codegen_version = CODEGEN_MODULE
    scenario = scenario_of(
        deps_stream(module_object(codegen_path, codegen_version),
                    module_object("example.com/Foo", "v1.0.0")),
        {cache_path(codegen_path, codegen_version, "zip"): "codegen zip payload",
         cache_path("example.com/!foo", "v1.0.0", "zip"): "foo zip payload"})
    result = run(sandbox, scenario)
    assert result.rc == 0, result.err


def test_a_failed_clone_exits_nonzero_and_writes_no_inc(sandbox):
    result = run(sandbox, git_fail=True)
    assert_go_refused_without_output(sandbox, result)


# ---- the Go part: skip when current -------------------------------------------------------------

def test_a_current_inc_is_left_alone_and_nothing_is_cloned(sandbox):
    inc = seed_current_go_inc(sandbox)
    before = inc.read_bytes()
    result = run(sandbox)
    assert result.rc == 0, result.err
    assert inc.read_bytes() == before
    assert ops(result, "git") == []
    assert ops(result, "go") == []


@pytest.mark.parametrize("text", [
    f'WISEKIOSK_GOMODS_SRCREV = "{OTHER_SRCREV}"\n',
    'SRC_URI += "https://example.invalid/x.zip"\n',
], ids=["stamp-for-another-commit", "no-stamp-variable"])
def test_an_inc_that_is_not_current_is_regenerated(sandbox, text):
    inc = seed_current_go_inc(sandbox, text=text)
    result = run(sandbox)
    assert result.rc == 0, result.err
    assert f'WISEKIOSK_GOMODS_SRCREV = "{SRCREV}"' in inc.read_text().splitlines()
    assert len(ops(result, "git")) >= 1


# ---- the npm part: the fetch --------------------------------------------------------------------

def test_the_lockfile_is_fetched_from_the_raw_url_for_the_pinned_commit(sandbox):
    result = run(sandbox)
    assert result.rc == 0, result.err
    assert [e["url"] for e in ops(result, "urlopen")] == [RAW_URL]


def test_the_shrinkwrap_is_the_fetched_bytes_verbatim_with_the_exact_srcrev_stamp(sandbox):
    result = run(sandbox)
    assert result.rc == 0, result.err
    assert (sandbox.pkg / SHRINKWRAP).read_bytes() == LOCKFILE
    assert (sandbox.pkg / STAMP).read_text() == SRCREV


def test_a_missing_wisekiosk_frontend_directory_is_created(sandbox):
    assert not (sandbox.pkg / "wisekiosk-frontend").exists()
    result = run(sandbox)
    assert result.rc == 0, result.err
    assert (sandbox.pkg / SHRINKWRAP).read_bytes() == LOCKFILE


def test_the_dot_git_suffix_of_the_clone_url_is_dropped_from_the_raw_url(sandbox):
    (sandbox.pkg / "wisekiosk-src.inc").write_text(
        f'SRCREV = "{SRCREV}"\n'
        'SRC_URI = "git://github.com/example-org/WiseKiosk;protocol=https"\n')
    result = run(sandbox)
    assert result.rc == 0, result.err
    assert [e["url"] for e in ops(result, "urlopen")] == [RAW_URL]


def test_a_clone_url_that_is_not_github_com_exits_nonzero_and_writes_no_shrinkwrap(sandbox):
    (sandbox.pkg / "wisekiosk-src.inc").write_text(
        f'SRCREV = "{SRCREV}"\n'
        'SRC_URI = "git://example.invalid/WiseKiosk.git;protocol=https"\n')
    result = run(sandbox)
    assert result.rc != 0
    assert not (sandbox.pkg / SHRINKWRAP).exists()
    assert not (sandbox.pkg / STAMP).exists()


def test_an_http_error_exits_nonzero_naming_the_status_and_writes_nothing(sandbox):
    result = run(sandbox, http_status="404")
    assert result.rc != 0
    assert "404" in result.err
    assert not (sandbox.pkg / SHRINKWRAP).exists()
    assert not (sandbox.pkg / STAMP).exists()


# ---- the npm part: skip when current ------------------------------------------------------------

def test_a_shrinkwrap_with_a_matching_stamp_is_current_and_not_fetched(sandbox):
    path = seed_shrinkwrap(sandbox, stamp=SRCREV)
    result = run(sandbox)
    assert result.rc == 0, result.err
    assert ops(result, "urlopen") == []
    assert path.read_bytes() == b'{"old": true}'
    assert (sandbox.pkg / STAMP).read_text() == SRCREV


def test_a_stamp_with_no_shrinkwrap_is_not_current(sandbox):
    (sandbox.pkg / "wisekiosk-frontend").mkdir()
    (sandbox.pkg / STAMP).write_text(SRCREV)
    result = run(sandbox)
    assert result.rc == 0, result.err
    assert len(ops(result, "urlopen")) == 1
    assert (sandbox.pkg / SHRINKWRAP).read_bytes() == LOCKFILE


def test_a_shrinkwrap_with_no_stamp_is_not_current(sandbox):
    seed_shrinkwrap(sandbox, stamp=None)
    result = run(sandbox)
    assert result.rc == 0, result.err
    assert len(ops(result, "urlopen")) == 1
    assert (sandbox.pkg / SHRINKWRAP).read_bytes() == LOCKFILE
    assert (sandbox.pkg / STAMP).read_text() == SRCREV


def test_a_stamp_naming_a_different_commit_is_not_current(sandbox):
    seed_shrinkwrap(sandbox, stamp=OTHER_SRCREV)
    result = run(sandbox)
    assert result.rc == 0, result.err
    assert len(ops(result, "urlopen")) == 1
    assert (sandbox.pkg / SHRINKWRAP).read_bytes() == LOCKFILE
    assert (sandbox.pkg / STAMP).read_text() == SRCREV


# ---- the npm part: refusals and interrupted writes ----------------------------------------------

def test_invalid_json_exits_nonzero_and_leaves_no_shrinkwrap_and_no_stamp(sandbox):
    result = run(sandbox, lock_body=b"not json at all")
    assert result.rc != 0
    assert not (sandbox.pkg / SHRINKWRAP).exists()
    assert not (sandbox.pkg / STAMP).exists()


def test_invalid_json_leaves_an_existing_shrinkwrap_and_its_stamp_untouched(sandbox):
    path = seed_shrinkwrap(sandbox, content=LOCKFILE, stamp=OTHER_SRCREV)
    result = run(sandbox, lock_body=b"not json at all")
    assert result.rc != 0
    assert path.read_bytes() == LOCKFILE
    assert (sandbox.pkg / STAMP).read_text() == OTHER_SRCREV


def test_an_interrupted_replace_exits_nonzero_and_reads_as_stale_on_the_next_run(sandbox):
    path = seed_shrinkwrap(sandbox, content=b'{"old": true}', stamp=OTHER_SRCREV)
    failed = run(sandbox, fail_replace="npm-shrinkwrap.json")
    assert failed.rc != 0
    assert path.read_bytes() == b'{"old": true}'
    assert not (sandbox.pkg / STAMP).exists()
    assert list((sandbox.pkg / "wisekiosk-frontend").glob("*.tmp")) == []

    retried = run(sandbox)
    assert retried.rc == 0, retried.err
    assert len(ops(retried, "urlopen")) == 1
    assert path.read_bytes() == LOCKFILE
    assert (sandbox.pkg / STAMP).read_text() == SRCREV


# ---- both parts ---------------------------------------------------------------------------------

def test_a_failing_go_part_makes_the_whole_run_exit_nonzero(sandbox):
    result = run(sandbox, scenario_of("", {}))
    assert result.rc != 0


def test_a_failing_npm_part_makes_the_whole_run_exit_nonzero_after_the_go_part_wrote_its_inc(sandbox):
    result = run(sandbox, http_status="404")
    assert result.rc != 0
    assert f'WISEKIOSK_GOMODS_SRCREV = "{SRCREV}"' in (sandbox.pkg / GO_INC).read_text()


def test_a_second_run_on_a_current_tree_succeeds_and_touches_neither_network(sandbox):
    first = run(sandbox)
    assert first.rc == 0, first.err
    inc = (sandbox.pkg / GO_INC).read_bytes()
    second = run(sandbox)
    assert second.rc == 0, second.err
    assert second.events == []
    assert (sandbox.pkg / GO_INC).read_bytes() == inc
    assert (sandbox.pkg / SHRINKWRAP).read_bytes() == LOCKFILE
