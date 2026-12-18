"""No workflow installs a tool by a recognised route, and Renovate can move the mise each workflow installs and the kernel pin."""

import json
import re

from repo_tree import ROOT

WORKFLOWS = sorted(p for p in (ROOT / ".github" / "workflows").iterdir() if p.suffix in {".yml", ".yaml"})
MISE_STEP = "uses: jdx/mise-action@"
OWN_INSTALL = re.compile(
    r"uses: [\w.-]+/setup-[\w-]+@|\b(curl|wget)\b.*/releases/download/|\b(apt-get|apt|pip3?) install\b"
)


def test_no_workflow_installs_a_tool_by_a_recognised_route() -> None:
    """A tool a workflow fetches itself runs at a version `mise.toml` does not pin.

    Recognised: a `setup-*` action, a `curl` or `wget` of a release download, and an `apt`, `apt-get` or `pip`
    install. A pinned container image run with `docker run` is not a tool install.
    """
    own = [
        f"{path.name}:{number}: {line.strip()}"
        for path in WORKFLOWS
        for number, line in enumerate(path.read_text().splitlines(), 1)
        if not line.lstrip().startswith("#") and OWN_INSTALL.search(line)
    ]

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


KERNEL_PIN_DEPS = {"raspberrypi-kernel-commit", "raspberrypi-kernel-version"}
KERNEL_BBAPPEND = ROOT / "meta-wisekiosk" / "recipes-kernel" / "linux" / "linux-raspberrypi_6.12.bbappend"


def test_renovate_reads_the_kernel_pin_lines_of_the_bbappend() -> None:
    """A kernel pin line the Renovate patterns miss, or match twice, keeps the kernel from being bumped as one pair.

    The JSONata transform, the `git-refs` lookup and the group rule are not read here.
    """
    managers = json.loads((ROOT / "renovate.json").read_text())["customManagers"]
    kernel = [m for m in managers if m.get("depNameTemplate") in KERNEL_PIN_DEPS]

    assert {m["depNameTemplate"] for m in kernel} == KERNEL_PIN_DEPS, "renovate.json lacks a kernel pin manager"

    text = KERNEL_BBAPPEND.read_text()
    counts = {
        pattern: len(re.findall(pattern.replace("(?<", "(?P<"), text, re.MULTILINE))
        for manager in kernel
        for pattern in manager["matchStrings"]
    }
    wrong = {pattern: count for pattern, count in counts.items() if count != 1}
    assert not wrong, f"kernel patterns that do not match the bbappend exactly once, as pattern: count: {wrong}"
