"""No workflow installs a tool by a recognised route, and Renovate can move the mise each workflow installs."""

import json
import re
import tomllib

from repo_tree import ROOT

WORKFLOWS = sorted(p for p in (ROOT / ".github" / "workflows").iterdir() if p.suffix in {".yml", ".yaml"})
MISE_STEP = "uses: jdx/mise-action@"
OWN_INSTALL = re.compile(
    r"uses: [\w.-]+/setup-[\w-]+@|\b(curl|wget)\b.*/releases/download/|\b(apt-get|apt|pip3?) install\b"
)


SETUP_UV = "astral-sh/setup-uv"
VERSION = re.compile(r"^\s*version:\s*[\"']?([^\"'\s#]+)")


def own_installs(name: str, text: str, mise_uv: str) -> list[str]:
    """The lines of one workflow that install a tool by a recognised route, as `name:line: text`.

    `astral-sh/setup-uv` is admitted only in a step whose `version:` equals `mise_uv`; a step with another
    version, or none, is reported naming both values. No other `setup-*` action is admitted.

    Args:
        name: the workflow's file name.
        text: the workflow's text.
        mise_uv: the uv version `mise.toml` pins.

    Returns:
        One entry per offending line.
    """
    lines = text.splitlines()
    found = []
    for number, line in enumerate(lines, 1):
        if line.lstrip().startswith("#") or not OWN_INSTALL.search(line):
            continue
        if SETUP_UV + "@" in line:
            version = next((m.group(1) for m in map(VERSION.match, lines[number : number + 6]) if m), None)
            if version == mise_uv:
                continue
            found.append(f"{name}:{number}: setup-uv installs uv {version}, mise.toml pins {mise_uv}")
            continue
        found.append(f"{name}:{number}: {line.strip()}")
    return found


def mise_uv_pin() -> str:
    """The uv version `mise.toml` pins."""
    return tomllib.loads((ROOT / "mise.toml").read_text())["tools"]["uv"]


def step(action: str, version: str) -> str:
    """A workflow step using `action` with `version`."""
    return f"      - uses: {action}@{'a' * 40} # v1\n        with:\n          version: \"{version}\"\n"


def test_setup_uv_at_the_mise_version_is_admitted() -> None:
    """The copy's own step form passes when its version is the pin."""
    assert own_installs("w.yml", step(SETUP_UV, "0.14.0"), "0.14.0") == []


def test_setup_uv_at_another_version_fails_naming_both() -> None:
    """A uv the workflow installs that `mise.toml` does not pin is the drift the guard exists for."""
    [hit] = own_installs("w.yml", step(SETUP_UV, "0.15.0"), "0.14.0")

    assert "0.15.0" in hit
    assert "0.14.0" in hit


def test_every_other_setup_action_still_fails() -> None:
    """The admission is one action name; another `setup-*` action is not admitted at any version."""
    assert own_installs("w.yml", step("astral-sh/setup-ray", "0.14.0"), "0.14.0")


def test_the_other_recognised_routes_still_fail() -> None:
    """A `curl` of a release download and an `apt` install are not admitted."""
    text = "      - run: curl -L https://x/releases/download/v1/t\n      - run: apt-get install t\n"

    assert len(own_installs("w.yml", text, "0.14.0")) == 2


def test_no_workflow_installs_a_tool_by_a_recognised_route() -> None:
    """A tool a workflow fetches itself runs at a version `mise.toml` does not pin.

    Recognised: a `setup-*` action, a `curl` or `wget` of a release download, and an `apt`, `apt-get` or `pip`
    install. A pinned container image run with `docker run` is not a tool install. The one admission is the
    shared `wise-ci.yml`'s `setup-uv` step at the uv version `mise.toml` pins; the admission goes when that
    text installs uv through mise.
    """
    pin = mise_uv_pin()
    own = [hit for path in WORKFLOWS for hit in own_installs(path.name, path.read_text(), pin)]

    assert not own, "a workflow installs a tool outside mise.toml:\n" + "\n".join(own)


def test_renovate_reads_the_mise_version_of_every_mise_step() -> None:
    """A mise-action step the Renovate pattern misses keeps its mise version forever.

    Renovate's pattern is a JavaScript regex; its `(?<name>` groups are rewritten to Python's `(?P<name>`, which
    holds while the pattern has no lookbehind.
    """
    managers = json.loads((ROOT / "renovate.json").read_text())["customManagers"]
    [pattern] = next(m for m in managers if m.get("depNameTemplate") == "jdx/mise")["matchStrings"]
    renovate = re.compile(pattern.replace("(?<", "(?P<"))
    texts = {path.name: path.read_text() for path in WORKFLOWS}
    counts = {name: (text.count(MISE_STEP), len(renovate.findall(text))) for name, text in texts.items()}

    assert sum(steps for steps, _ in counts.values()), "no workflow installs its tools with jdx/mise-action"
    missed = {name: c for name, c in counts.items() if c[0] != c[1]}
    assert not missed, f"mise-action steps the Renovate pattern does not read, as (steps, matched): {missed}"
