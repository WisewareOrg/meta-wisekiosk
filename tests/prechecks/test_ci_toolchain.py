"""CI takes every tool the checks run from `mise.toml`, and Renovate can move the mise each workflow installs."""

import json
import re

from repo_tree import ROOT

WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
MISE_STEP = "uses: jdx/mise-action@"
OWN_INSTALL = re.compile(r"astral-sh/setup-uv|curl\b.*/releases/download/")


def test_no_workflow_installs_a_tool_of_its_own() -> None:
    """A tool a workflow fetches itself runs at a version `mise.toml` does not pin."""
    own = [
        f"{path.name}:{number}: {line.strip()}"
        for path in WORKFLOWS
        for number, line in enumerate(path.read_text().splitlines(), 1)
        if not line.lstrip().startswith("#") and OWN_INSTALL.search(line)
    ]

    assert not own, "a workflow installs a tool outside mise.toml:\n" + "\n".join(own)


def test_renovate_reads_the_mise_version_of_every_mise_step() -> None:
    """A mise-action step the Renovate pattern misses keeps its mise version forever."""
    managers = json.loads((ROOT / "renovate.json").read_text())["customManagers"]
    [pattern] = next(m for m in managers if m.get("depNameTemplate") == "jdx/mise")["matchStrings"]
    renovate = re.compile(pattern.replace("(?<", "(?P<"))
    texts = {path.name: path.read_text() for path in WORKFLOWS}
    counts = {name: (text.count(MISE_STEP), len(renovate.findall(text))) for name, text in texts.items()}

    assert sum(steps for steps, _ in counts.values()), "no workflow installs its tools with jdx/mise-action"
    missed = {name: c for name, c in counts.items() if c[0] != c[1]}
    assert not missed, f"mise-action steps the Renovate pattern does not read, as (steps, matched): {missed}"
