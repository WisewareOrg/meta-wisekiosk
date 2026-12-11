#!/usr/bin/env python3
"""Check the pinned upstream repositories against the branch heads they track.

    layer-currency.py check          -- which `commit:` pins upstream has moved past
    layer-currency.py gap <repo> [--fetch]
                                     -- which unpatched CVEs bumping one pin
                                        would plausibly close

`check` reads the pins from includes/ and asks each remote directly: no build and
no checkout, network only. Where sources/ happens to hold a clone it says how far
behind as well, and never requires one. `gap` reads that clone and the newest CVE
manifest, offline; `--fetch` is the only thing here that writes to sources/.
Exit 0 with findings; nonzero only for a report that cannot be trusted.
See docs/security.md.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cve_manifest import CVE, LAYER, PACKAGE, STATUS, UNPATCHED, ManifestError, records, report_hijacks

try:
    import yaml
except ImportError:
    yaml = None

# Pins are scanned in includes/, not listed.
INCLUDES = "includes"
PIN_GLOBS = ("*.yaml", "*.yml")

# The keys asked of a repo entry.
PIN_KEYS = ("url", "commit", "branch")

# A full object name; a short or symbolic pin is not compared.
SHA = re.compile(r"^[0-9a-f]{40}$")

# Seconds allowed to `git ls-remote`.
LS_REMOTE_TIMEOUT = 30

BEHIND = "behind"
CURRENT = "current"

# Where kas checks the pins out; read opportunistically.
SOURCES = "sources"
ORIGIN = "origin"

# The CVE manifest an audit build leaves behind; its parser is shared with cve-report, cve-delta and cve-scan.
MANIFEST_GLOB = "build/tmp-*/deploy/images/*/*.cve"

# A CVE named in a commit subject or body.
CVE_ID = re.compile(r"CVE-\d{4}-\d{4,7}")

# A repo declaring no `layers:` block contributes its own directory as one layer named after the repo.
DEPENDENCY_ONLY = "contributes 0 (dependency only)"
UNKNOWN = "contribution unknown (no audit build)"

# Seconds allowed to a fetch.
FETCH_TIMEOUT = 300


def repo_top():
    """The repository root, or None outside a work tree.

    Returns:
        The root, or None.
    """
    run = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    return Path(run.stdout.strip()) if run.returncode == 0 else None


def refuse(message: str) -> int:
    """Print a refusal to stderr, so a report that could not be made never reads as a pass.

    Args:
        message: why the tool refuses.

    Returns:
        The exit status, 2.
    """
    print(f"{message} -- refusing to report a pass", file=sys.stderr)
    return 2


def tail(stream: str, lines: int = 3) -> str:
    """The last lines of a process's output, on one line.

    Args:
        stream: the output.
        lines: how many trailing lines to keep.

    Returns:
        The lines joined by ` / `, or `(no output)`.
    """
    return " / ".join(stream.strip().splitlines()[-lines:]) or "(no output)"


def nested(doc: object, *keys: str):
    """A value down a chain of mapping keys, or None if any hop is not one.

    Args:
        doc: the document to descend into.
        *keys: the keys to follow, in order.

    Returns:
        The value reached, or None.
    """
    for key in keys:
        doc = doc.get(key) if isinstance(doc, dict) else None
    return doc


def load_pins(top: Path):
    """Every repo entry under includes/, or a refusal message.

    The entries are merged by name, with the branch an entry declaring none
    inherits. Two files setting one repo's url, commit or branch to different
    values refuse; setting it in one file only, or to the same value, merges.
    An entry that is not a mapping is carried through unmerged.

    Args:
        top: the repository root.

    Returns:
        ((entries, the chain's default branch, the files read), None) when the pins read, else
        (None, the reason they do not).
    """
    assert yaml is not None, "the callers refuse before reading pins without PyYAML"
    root = top / INCLUDES
    files = sorted({p for g in PIN_GLOBS for p in root.rglob(g)}) if root.is_dir() else []
    if not files:
        return None, (f"{INCLUDES}/ holds no YAML file, so no pin could be read")

    repos, pin_files, defaults, pinned = {}, [], {}, {}
    for path in files:
        rel = path.relative_to(top).as_posix()
        try:
            doc = yaml.safe_load(path.read_text())
        except (yaml.YAMLError, OSError, UnicodeDecodeError) as exc:
            return None, f"{rel} could not be parsed ({exc})"

        branch = nested(doc, "defaults", "repos", "branch")
        if branch is not None:
            defaults[rel] = branch

        entries = doc.get("repos") if isinstance(doc, dict) else None
        if not isinstance(entries, dict):
            continue
        pin_files.append(rel)
        for repo, entry in entries.items():
            entry = {} if entry is None else entry
            # Keyed on the value's repr, so an unhashable value compares.
            for key in PIN_KEYS if isinstance(entry, dict) else ():
                if key in entry:
                    pinned.setdefault((repo, key), {})[repr(entry[key])] = rel
            was = repos.get(repo)
            repos[repo] = {**was, **entry} if isinstance(was, dict) and isinstance(entry, dict) else entry

    for (repo, key), values in sorted(pinned.items()):
        if len(values) > 1:
            return None, (
                f"{repo} is given more than one `{key}:` across the "
                "pin files ("
                + ", ".join(f"{f} -> {v}" for v, f in sorted(values.items(), key=lambda kv: kv[1]))
                + "), and which one kas would use is decided by an "
                "include chain this does not read"
            )

    # Two chain defaults for one key are not resolved here.
    if len(set(defaults.values())) > 1:
        return None, (
            "more than one chain default branch is set ("
            + ", ".join(f"{f} -> {b}" for f, b in sorted(defaults.items()))
            + "), so no branch could be resolved"
        )

    return (repos, next(iter(defaults.values()), None), pin_files), None


def newest_manifest(top: Path):
    """The most recently written CVE manifest under build/, or None.

    Args:
        top: the repository root.

    Returns:
        The newest manifest, or None when there is none.
    """
    unique = {p.resolve() for p in top.glob(MANIFEST_GLOB)}
    found = sorted((p for p in unique if p.is_file()), key=lambda p: p.stat().st_mtime, reverse=True)
    return found[0] if found else None


def manifest_records(manifest: Path, hijacks: list[str] | None = None):
    """The manifest's records, as dicts.

    Args:
        manifest: the CVE manifest.
        hijacks: collects the repairs the parse made, when given.

    Returns:
        The records.
    """
    return list(records(manifest.read_text(errors="replace"), hijacks))


def layers_of(name: str, entry: dict):
    """The layer names one repo entry contributes.

    A repo declaring no `layers:` block contributes its own directory, so the
    repo name is the fallback.

    Args:
        name: the repo's name.
        entry: the repo's entry in the pins.

    Returns:
        The layer names.
    """
    declared = entry.get("layers")
    return tuple(declared) if isinstance(declared, dict) and declared else (name,)


def contribution(by_layer: dict[str, tuple[set[str], int]] | None, layers: tuple[str, ...]):
    """What a repo's layers put in the image, as (phrase, ranking weight).

    The phrase counts recipes carrying CVE records; zero is `dependency only`.
    The weight is unpatched findings, which the ranking uses.

    Args:
        by_layer: each layer's recipes carrying records and its unpatched count, or None with no audit build.
        layers: the repo's layer names.

    Returns:
        The (phrase, weight) pair.
    """
    if by_layer is None:
        return UNKNOWN, -1
    recipes = set().union(*(by_layer[n][0] for n in layers if n in by_layer)) if layers else set()
    unpatched = sum(by_layer[n][1] for n in layers if n in by_layer)
    if not recipes:
        return DEPENDENCY_ONLY, 0
    return (f"contributes {len(recipes)} recipe{'' if len(recipes) == 1 else 's'}, {unpatched} unpatched"), unpatched


# git's local env vars (`rev-parse --local-env-vars`) unioned with a fixed list; they outrank `git -C <path>`.
_GIT_SCOPE_HAND = frozenset(
    ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_OBJECT_DIRECTORY", "GIT_COMMON_DIR", "GIT_CONFIG", "GIT_PREFIX")
)
GIT_SCOPE = tuple(
    _GIT_SCOPE_HAND
    | set(
        subprocess.run(
            ["git", "rev-parse", "--local-env-vars"], capture_output=True, text=True, check=True
        ).stdout.split()
    )
)


def git_env(**overrides: str):
    """The ambient environment with git's per-invocation scope removed.

    Args:
        **overrides: variables set on top of it.

    Returns:
        The environment.
    """
    env = {k: v for k, v in os.environ.items() if k not in GIT_SCOPE}
    env.update(overrides)
    return env


def git(path: Path, *args: str, timeout: float = 30):
    """One git command in a checkout, or None where it failed.

    Args:
        path: the checkout.
        *args: the command and its arguments.
        timeout: seconds allowed to it.

    Returns:
        Its trimmed output, or None when it failed or timed out.
    """
    try:
        run = subprocess.run(
            ["git", "-C", str(path), *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            env=git_env(GIT_TERMINAL_PROMPT="0", GIT_ASKPASS=""),
        )
    except (subprocess.TimeoutExpired, OSError):
        return None
    return run.stdout.strip() if run.returncode == 0 else None


def ancestry(top: Path, entry: dict, pin: str, head: str):
    """How far a pin is behind the head, as a phrase, or None.

    Reads sources/ where a clone exists; an absent or unfetched one yields None
    without fetching.

    Args:
        top: the repository root.
        entry: the repo's entry in the pins.
        pin: the pinned commit.
        head: the branch head.

    Returns:
        The phrase, or None.
    """
    path = entry.get("path")
    if not isinstance(path, str) or not path.strip():
        return None
    where = top / path
    if not (where / ".git").exists() and not where.is_dir():
        return None
    if git(where, "cat-file", "-e", f"{head}^{{commit}}") is None:
        return "the clone predates this head; `git fetch` to measure the gap"
    count = git(where, "rev-list", "--count", f"{pin}..{head}")
    if count is None:
        return None
    linear = git(where, "merge-base", "--is-ancestor", pin, head) is not None
    return (
        f"behind by {count} commits"
        if linear
        else f"{count} commits ahead on the head, and the pin is NOT an ancestor of it -- the branch was rewritten"
    )


def ls_remote(url: str, branch: str):
    """The head of one branch at a remote, or a refusal message.

    Both git prompts are closed, so a url needing a credential fails.

    Args:
        url: the remote.
        branch: the branch to ask for.

    Returns:
        (the head's full object name, None) when the remote answers, else (None, the reason it does not).
    """
    ref = f"refs/heads/{branch}"
    try:
        run = subprocess.run(
            ["git", "ls-remote", url, ref],
            capture_output=True,
            text=True,
            timeout=LS_REMOTE_TIMEOUT,
            env=git_env(GIT_TERMINAL_PROMPT="0", GIT_ASKPASS=""),
        )
    except subprocess.TimeoutExpired:
        return None, (f"`git ls-remote {url} {ref}` did not answer within {LS_REMOTE_TIMEOUT}s")
    if run.returncode != 0:
        return None, (f"`git ls-remote {url} {ref}` failed ({run.returncode}): {tail(run.stderr)}")

    lines = run.stdout.strip().splitlines()
    if not lines:
        return None, (f"{url} reports no {ref}, so this pin has no branch to be compared against")
    if len(lines) > 1:
        return None, (f"{url} answers {ref} with {len(lines)} refs, so the head it names is ambiguous")

    # ls-remote matches a ref tail, so the returned ref is compared.
    fields = lines[0].split()
    if len(fields) != 2 or not SHA.match(fields[0]) or fields[1] != ref:
        return None, (f"{url} answers {ref} with {lines[0]!r}, which is not that ref at a full object name")
    return fields[0], None


def check() -> int:
    """Print each pinned repository as behind its branch head or current, ranked by what a bump could move.

    Returns:
        The exit status: 0 when it reports, 2 on a refusal.
    """
    if yaml is None:
        return refuse(
            "python3 has no yaml module, so no pin could be parsed "
            "-- run uv sync to install PyYAML into the repo "
            ".venv/bin/python3; see the README prerequisites"
        )
    top = repo_top()
    if top is None:
        return refuse("not inside a git work tree, so includes/ could not be located")

    loaded, why = load_pins(top)
    if why:
        return refuse(why)
    repos, default_branch, pin_files = loaded

    # Per layer: the recipes carrying records, and how many of their findings are unpatched.
    manifest = newest_manifest(top)
    hijacks, by_layer = [], None
    if manifest is not None:
        by_layer = {}
        try:
            parsed = manifest_records(manifest, hijacks)
        except ManifestError as exc:
            return refuse(f"{manifest.name}: {exc}")
        for rec in parsed:
            recipes, unpatched = by_layer.setdefault(rec[LAYER], (set(), 0))
            recipes.add(rec[PACKAGE])
            by_layer[rec[LAYER]] = (recipes, unpatched + (rec.get(STATUS) == UNPATCHED))

    found, excluded = {BEHIND: [], CURRENT: []}, []
    for name, entry in sorted(repos.items()):
        if not isinstance(entry, dict):
            return refuse(f"the {name} entry is not a mapping, so its pin could not be read")

        url, commit = entry.get("url"), entry.get("commit")
        if url is None and commit is None:
            excluded.append(name)
            continue
        if url is None:
            return refuse(
                f"{name} carries a `commit:` pin but no `url:`, so "
                "there is no remote to compare it against; the repo "
                "kas resolves to this repository carries neither"
            )
        if not isinstance(url, str) or not url.strip():
            return refuse(f"the {name} entry declares a url of {url!r}, which is not a remote that can be asked")

        if not isinstance(commit, str) or not SHA.match(commit):
            typed = " -- YAML types an unquoted all-digit sha as an integer" if isinstance(commit, int) else ""
            return refuse(
                f"{name} carries no full-length `commit:` pin "
                f"({commit!r}){typed}, so nothing could be compared "
                f"against {url}"
            )

        explicit = entry.get("branch")
        branch = explicit or default_branch
        if not isinstance(branch, str) or not branch.strip():
            return refuse(
                f"{name} sets no `branch:` and no file under "
                f"{INCLUDES}/ sets defaults.repos.branch, so no "
                f"branch could be resolved for {url}"
            )

        head, why = ls_remote(url, branch)
        if why:
            return refuse(why)
        phrase, weight = contribution(by_layer, layers_of(name, entry))
        found[BEHIND if head != commit else CURRENT].append(
            (name, branch, explicit is not None, commit, head, url, phrase, weight, ancestry(top, entry, commit, head))
        )

    # Every entry reading as the self repo would empty the report.
    if len(excluded) > 1:
        return refuse(
            f"{', '.join(sorted(excluded))} all carry neither `url:` "
            "nor `commit:`, and only one entry resolves to this "
            "repository"
        )
    if not found[BEHIND] and not found[CURRENT]:
        return refuse(f"{INCLUDES}/ pins no upstream repository")

    # `behind` ranked by unpatched findings the bump could move.
    found[BEHIND].sort(key=lambda r: (-r[7], r[0]))
    for status in (BEHIND, CURRENT):
        for name, branch, explicit, pin, head, url, phrase, _, far in found[status]:
            where = branch if explicit else f"{branch} (chain default)"
            shas = f"{pin} -> {head}" if status == BEHIND else pin
            print(f"{status}  {name}  {where}  {shas}  {phrase}  {url}")
            if far and status == BEHIND:
                print(f"          {far}")

    total = len(found[BEHIND]) + len(found[CURRENT])
    print(
        f"\n{len(found[BEHIND])} of {total} pinned repositories behind the "
        f"branch head they track, {len(found[CURRENT])} current"
    )
    if by_layer is None:
        print(f"contribution unknown throughout: no CVE manifest under {MANIFEST_GLOB} -- `just cve-build` writes one")
    if excluded:
        print(
            f"excluded: {excluded[0]} -- neither `url:` nor `commit:`, so "
            "kas resolves it to this repository and there is no pin to "
            "compare"
        )
    print(f"pins read from {', '.join(pin_files)}")
    report_hijacks(hijacks)
    print(
        "`behind` says the head has moved off the pin, not that the pin is "
        "unsafe; what those commits carry is a separate read. "
        "See docs/security.md."
    )

    return 0


def gap(name: str, fetch: bool) -> int:
    """Which unpatched findings the commits between a pin and its head name.

    Offline against the clone kas already made; `--fetch` is the only thing
    here that writes to sources/.

    Args:
        name: the pinned repository.
        fetch: whether to fetch the branch first.

    Returns:
        The exit status: 0 when it reports or skips, 2 on a refusal.
    """
    if yaml is None:
        return refuse(
            "python3 has no yaml module, so no pin could be parsed "
            "-- run uv sync to install PyYAML into the repo "
            ".venv/bin/python3; see the README prerequisites"
        )
    top = repo_top()
    if top is None:
        return refuse("not inside a git work tree, so includes/ could not be located")
    loaded, why = load_pins(top)
    if why:
        return refuse(why)
    repos, default_branch, _ = loaded

    entry = repos.get(name)
    if not isinstance(entry, dict):
        return refuse(f"{name} is not a repo pinned under {INCLUDES}/ ({', '.join(sorted(repos))})")
    pin, branch = entry.get("commit"), entry.get("branch") or default_branch
    path = entry.get("path")
    if not isinstance(pin, str) or not SHA.match(pin):
        return refuse(f"{name} carries no full-length `commit:` pin, so there is nothing to measure a gap from")
    if not isinstance(path, str) or not (top / path).is_dir():
        return refuse(
            f"{name} has no checkout at {path!r}, and the gap is read from one -- `just build` populates sources/"
        )

    where = top / path
    if fetch and git(where, "fetch", ORIGIN, branch, timeout=FETCH_TIMEOUT) is None:
        return refuse(f"`git fetch {ORIGIN} {branch}` failed in {path}")

    ref = f"refs/remotes/{ORIGIN}/{branch}"
    head = git(where, "rev-parse", "--verify", f"{ref}^{{commit}}")
    if head is None:
        return refuse(f"{path} has no {ref}, so there is no head to compare the pin against -- re-run with --fetch")
    if git(where, "cat-file", "-e", f"{pin}^{{commit}}") is None:
        return refuse(
            f"{path} does not hold the pinned commit {pin[:12]}, so "
            "the range could not be walked -- re-run with --fetch"
        )

    # An empty range offline is either nothing upstream or a clone never fetched past the pin.
    if head == pin:
        print(
            f"SKIPPED: {ref} in {path} sits on the pin itself, so the range "
            "is empty. That is either an upstream with nothing new or a "
            "clone never fetched past it, and offline these are the same "
            "answer -- re-run with --fetch, or ask the remote with "
            "`layer-currency.py check`"
        )
        return 0

    hijacks = []
    log = git(where, "log", "--format=%s%n%b", f"{pin}..{head}")
    if log is None:
        return refuse(f"`git log {pin[:12]}..{ref}` failed in {path}")
    commits = git(where, "rev-list", "--count", f"{pin}..{head}") or "?"
    named = set(CVE_ID.findall(log))

    manifest = newest_manifest(top)
    if manifest is None:
        print(
            f"SKIPPED: {commits} commits in the gap naming {len(named)} "
            f"CVEs, but no CVE manifest under {MANIFEST_GLOB} to intersect "
            "them against -- `just cve-build` writes one"
        )
        return 0

    try:
        parsed = manifest_records(manifest, hijacks)
    except ManifestError as exc:
        return refuse(f"{manifest.name}: {exc}")
    unpatched = [r for r in parsed if r.get(STATUS) == UNPATCHED and r.get(CVE) in named]
    for r in sorted(unpatched, key=lambda r: (r.get(PACKAGE, ""), r.get(CVE, ""))):
        print(f"{r.get(CVE)}  {r.get(PACKAGE, '?')}  CVSSv3 {r.get('CVSS v3 BASE SCORE', '?')}  [{r.get(LAYER, '?')}]")

    packages = {r.get(PACKAGE) for r in unpatched}
    print(
        f"\n{len(unpatched)} unpatched findings across {len(packages)} "
        f"packages would plausibly close, out of {len(named)} CVEs named "
        f"across {commits} commits between the pin and {ORIGIN}/{branch}"
    )
    print(
        f"pin:  {pin}\nhead: {head}  ({path}, "
        + ("fetched just now" if fetch else "as last fetched -- pass --fetch to update")
        + ")"
    )
    report_hijacks(hijacks)
    print(
        "`would plausibly close` is what a commit message NAMES, not what a "
        "rebuild proves. The authoritative answer is bumping the pin and "
        "re-running `just cve-build`. See docs/security.md."
    )

    return 0


def main() -> int:
    """Run `check`, or `gap <name>` with an optional `--fetch`.

    Returns:
        The command's exit status, or 2 and the usage on any other arguments.
    """
    argv = sys.argv[1:]
    if argv == ["check"]:
        return check()
    fetch = "--fetch" in argv
    rest = [a for a in argv if a != "--fetch"]
    if len(rest) == 2 and rest[0] == "gap":
        return gap(rest[1], fetch)
    print(__doc__.strip().split("\n\n")[1], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
