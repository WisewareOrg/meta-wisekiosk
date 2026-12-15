# Contributing to meta-wisekiosk

How to run the checks, what the conventions are, and how a change gets merged. What this repository
is, and the index of its documents, is the [README](README.md); the rules an AI agent works under are
[`CLAUDE.md`](CLAUDE.md). The organisation's own process — branch names, ticket types, milestones,
pull-request titles, each with the gate that enforces it — is WisewareOrg's
[`PROCESS.md`](https://github.com/WisewareOrg/.github/blob/main/PROCESS.md), and applies here in full.

**This repository is public.** No device address, hostname, SSID, PSK hash, MAC, serial or machine-id
belongs in a tracked file — not in a doc, not in a test fixture, not in a comment. None of it is
credential-shaped, so no secret scanner stops it, and together it fingerprints one network. The real
values live in the gitignored `local/` and on the card's boot partition; the
tree names no board by address, and finds one at use time with the [find-board](.claude/skills/find-board/SKILL.md) skill.

## Before you change anything

**Build with `just build`, never `kas-container` directly** — the build inputs it writes first are
[`docs/image.md`](docs/image.md) §"Building".

**Decide a WebKit rebuild before starting it.** Which changes rebuild WebKit, and which rebuild more,
is [`docs/image.md`](docs/image.md) §"What a rebuild costs".

**Test on the bench board.** Every test on a board runs through the bench runner,
[`docs/testing.md`](docs/testing.md) §"Running it".

**Nothing autogenerable is committed.** A file this tree can regenerate from what is already pinned
is gitignored and written at build entry instead of checked in; which files those are is
[`docs/image.md`](docs/image.md) §"Building". A pin is never autogenerable, so a pin — a layer
commit, `pyproject.toml` and `uv.lock` — is committed.

## Running the checks

```sh
just                # the recipe roster, each beside what it does
just install-hooks  # once per clone: point core.hooksPath at .githooks
```

The tools the checks run, gitleaks, shellcheck and actionlint among them, are pinned in `mise.toml`
with the rest of the toolchain ([`docs/image.md`](docs/image.md) §"Setting up a build host"), and CI
installs the same versions with `jdx/mise-action`.

The pre-commit hook runs the identity scan and the global gitleaks hook. CI's `guards` workflow runs each check as its own step, so a
failure shows on its own: the prechecks (the repository-tree rows, including the one-install-path test; the pytest command is the
`Run the prechecks` step of [`guards.yml`](.github/workflows/guards.yml)), lychee over every tracked Markdown file, the identity scan, wise-ci's
`check-reqs` over the requirements tree ([`docs/requirements/README.md`](docs/requirements/README.md); by hand, `just check-reqs`),
`check-adrs` over [`docs/decisions/`](docs/decisions/README.md) and every ADR citation, and a gitleaks
scan of the history. The `unit-tests` workflow runs every unit test ([`docs/testing.md`](docs/testing.md) "Unit tests"). Any of them runs by hand with the command the workflow gives. The `lint`
workflow runs shellcheck over every tracked shell script, actionlint over the workflows, and,
after `uv sync --locked`, wise-ci's `check-python` over every tracked `.py`: ruff check and format,
interrogate, pydoclint and ty. Its tool versions are wise-ci's at the commit the `uses:` line names; the
`check-python` dev dependency's `rev` in `pyproject.toml` names the same commit, so a local run sees the same
versions, and Renovate bumps the two together through the `wise-renovate` preset's wise-ci group. By hand it
runs as `uv sync --locked` then `uv run --locked check-python`. `codeql` analyses the tooling. The prechecks also hold the rows that keep a file named `secrets.yaml` untracked and no site value
a build input ([`test_site_values.py`](tests/prechecks/test_site_values.py)), the kas files parsing and
no `;` glued to a function name in a `*_COMMAND`
([`test_build_inputs.py`](tests/prechecks/test_build_inputs.py)), and the reproducibility gate and the
identity scan wired into the scripts and hooks that must run them
([`test_gate_wiring.py`](tests/prechecks/test_gate_wiring.py)). The `process-gates` workflow runs
wise-ci's `check-branch`, `pr-title`, `repo-floor` and `check-python-floor` on every pull request, the
organisation's gates that `PROCESS.md` defines; `check-python-floor` holds the root `pyproject.toml` to the
org Python floor.

The identity scan, [`.githooks/identity-scan.sh`](.githooks/identity-scan.sh), runs gitleaks over a
copy of what the commit contains.
The patterns, [`.githooks/identity.toml`](.githooks/identity.toml), recognise a shape with no
configuration; they are the one list of what is recognised. A hostname
or an SSID has no recognisable shape, so only the known values catch one: the gitignored
`local/identity.toml`, one `[[rules]]` table per value with an `id`, a `description` and
`regex = '''\Q<value>\E'''`, and nothing else, since the scan adds the patterns itself; a known file that names a pattern's `id`
is refused. The hook
refuses a commit when that file is missing or holds no rule, or when `gitleaks` is not on `PATH`; CI
has no `local/`, so it runs the patterns alone. A refusal prints each finding's file, line and
remedy, and neither a `gitleaks:allow` comment nor a `.gitleaksignore` exempts one. By hand:
`.githooks/identity-scan.sh local/identity.toml`.

None of the above builds or boots anything — [`docs/testing.md`](docs/testing.md) covers the tiers
that do, what each one proves, and how the bench runner runs them.

## Documentation conventions

**Colocation, and one owner per fact.** Documentation lives beside the code it explains — a recipe's
README is as much documentation as anything under `docs/`. State a fact in the document that owns it
and cite it from everywhere else; the index in [`README.md`](README.md) §"Documentation" says which
document answers which question. A second independent statement goes stale in one copy while the
other stays right, with nothing comparing them.

**Three layers of document.** Each module of the layer has a README: what it puts on the image, how
it plugs into the rest, and the knobs that matter, in plain language — Yocto is hard to read. A
subsystem document under `docs/` says how the modules fit together and why the system is built that
way, and links down to the module READMEs. A decision record in [`docs/decisions/`](docs/decisions/README.md)
holds a choice that took a trade study, with the alternatives it rejected. No tracked document
describes a particular board: what it runs, which slot it is on, its role, or what may be done to it.
That setup lives only in the gitignored `local/`. A rule that holds for every board, such as how a
test reaches one, is not such a description.

**The tree describes the system; issues and pull requests are the record of the work.** A recipe, a
class or a justfile says what the tree does, and a document says how the system is built and
why. How a problem was traced to its cause and fixed stays on its issue and pull request; a design
choice, with the alternatives it rejected and why, goes in its ADR
([`docs/decisions/`](docs/decisions/README.md)). Neither goes in a comment or a "no longer" clause.
State the timeless fact — no *now*, *no longer*, *as of*.

**A comment states what or how, in one or two present-tense lines, only where the code does not show
it.** No why, no history, no issue numbers, no attributions. The deletion test decides: delete the
comment, and if the reader loses no mechanism fact the code does not show, it stays deleted. A
current fact that explains a module belongs in that module's README. A tool's usage or `--help` text
and a docstring that gives usage, knobs and the exit contract are documentation, not comments.

**Cite a section by name, never by line number.** A section reference is a Markdown link to the
file, then `§`, then the heading in double quotes — as [`docs/image.md`](docs/image.md) §"Building" is
cited above. CI's lychee step checks the link and its `#fragment`, offline; the `§"Heading"` after
the link and a bare path in prose go unchecked, so the reviewer checks that a cited heading exists
(checklist question 15, *Cross-references resolve*). The same rule holds for anything renumberable — write
`issue #46 build stamp`, number *and* name, because a renumber rewrites links and leaves prose
untouched.

**Links are hub-and-spoke.** A new document gets a row in [`README.md`](README.md) §"Documentation";
relative links resolve from the citing file's own directory, and a leading `/` fails. Never anchor a
*directory* link — anchor its `README.md`.

## Justfile conventions

- **A recipe is its attributes and a few plain lines.** Every listed recipe carries `[group()]`, then
  `[doc()]`, and a body that is a call to one tool or a short sequence of `just` and tool calls. No
  `if`, `case`, loop, `trap`, heredoc or `ssh` goes in the Justfile: anything of that kind is a
  `tools/<recipe>.sh` that the recipe calls in one line.
- **The Justfile carries no comments.** `[doc()]` is the documentation, and a fact a reader needs goes
  in the doc text or in the document that owns it. `help` stays ungrouped at the top of the list
  and `default` is `[private]`.
- **Groups** are setup, build, card, board, look, check and audit. `card` holds what writes a card; `board`
  holds whatever changes a running board; `look` holds the reads that leave it as they found it; `check`
  holds checks over the repository's own files.
- **A recipe that reaches a board takes the board as a required first argument**, after its subcommand for `rotate`, the name of its
  labgrid place, and runs its tool under `uv run --locked bench exec <board> --`; a recipe called without one is
  refused, because a default would let the environment pick the board for a keyring change.
  [`docs/device.md`](docs/device.md) §"Reaching a board" owns the form. A recipe that builds runs
  under `uv run --locked bench exec build --`, and a path it passes to a tool is absolute.
- **A recipe never waits for a board while it holds `build`.** A job takes `build` while it holds its
  board, so the other order deadlocks against a job; a recipe that needs both fetches what it needs
  from the build inside the `build` hold, releases it, then takes the board.
- **A recipe or tool runs at the committed `HEAD` of the checkout it is called from**, in the place's
  tree; uncommitted edits reach neither a build nor a board.
- **Nothing in a recipe or a tool opens a connection to a board except
  [`tools/kiosk-ssh.sh`](tools/kiosk-ssh.sh)**, which reaches it through `labgrid-client` on the held
  place. A recipe reaches a board through that helper or through a `tools/` script that uses it.
- **The Justfile puts `.venv/bin` first on `PATH`**, so a recipe runs `python3` and every tool the
  dev environment pins from the repository's venv.
- **Names are kebab-case and say what the operator gets.** Recipes for one board's state share the
  prefix `kiosk-`. A new wrapped tool takes the recipe's name. Existing names stand, because tests and
  docs call them.

## Tickets, branches and pull requests

Work on a branch and land through a pull request; nothing goes directly to `main`. A pull request
**closes its issue or stands as a self-complete deliverable**, and a change that does neither is not
ready to open, let alone to call merge-ready.

Issues block each other through GitHub's native dependency edges, never through a label. Write both
the number and the name of anything renumberable, in the title and in the body.

## Getting a change merged

Size a change by what can be **read in one sitting**. Keep the diff to intended files. Verify through
CI, not only a local run, and walk the checklist below against the diff.

**A gate is not verified until you have watched it fail.** Seed the defect *and* the
spelled-differently-but-valid variant, confirm the seed landed, and re-run the finding's own
reproduction against the fix. A check that looks identical passing and failing has measured nothing —
which is why the host tools carry unit tests beside them (`tools/*_test.sh`), which CI runs.

## Versions

A version of this repository is a git tag `vX.Y.Z` on `main`, `v` plus semantic versioning, with a
GitHub release of the same name. Each version has a milestone of the same name, and the version is
cut when that milestone closes, once its last issue has closed. The image and the RAUC bundle carry
no version: a board names the commit it was built from
([`docs/image.md`](docs/image.md) §"What commit an image was built from"), and
`git tag --contains <sha>` names the versions that hold it.

Closing the milestone is the cut. The [`release`](.github/workflows/release.yml) workflow runs on the
close and publishes the release, which tags `main` as it stands, under the version's name:

```sh
gh api -X PATCH 'repos/{owner}/{repo}/milestones/<number>' -f state=closed
```

It cuts nothing when the title is not `vX.Y.Z`, since that milestone is not a version, and the run says
so. It fails, red, with the reason, when a `vX.Y.Z` milestone closes with an open issue or pull request
or when the tag already exists; reopen the milestone and close it again once that is put right.
The workflow is the same as running `gh release create vX.Y.Z --target main --title vX.Y.Z
--generate-notes` by hand, which is the way to cut a version it declined.

`--generate-notes` writes GitHub's "What's Changed" list of the pull requests merged since the
previous tag, or since the first commit for the first version.

## Review checklist

Each question is an obligation on the author that leaves no artifact, so no check decides it — the
reviewer is the mechanism.

**Cite a question by number *and* name** — `question 8, *One-way lock*`. A bare number resolves
silently to whatever occupies it after a renumber.

**Layer & recipes**

1. **Documented at the module.** Does the change update the README of each module it touches, and
   the subsystem document where it changes how the modules fit together?
2. **Device-verified.** Has this run on the **bench** board through the bench runner, whose record
   names the board and the commit it ran? A recipe that parses is not a recipe that works.

**Build config & pins**

3. **WebKit cost.** Does this reach WebKit's build, alone or with more
   ([`docs/image.md`](docs/image.md) §"What a rebuild costs")? Then it is a decision taken before
   starting, not one discovered afterwards.
4. **kas block collision.** Is every `local_conf_header` block name unique across the include chain
   ([`docs/image.md`](docs/image.md) §"What kas does")?
5. **Pin reachable.** Is every commit a pin names pushed and fetchable by someone who is not you? An
   unpushed pin builds here and nowhere else.

**Upstream patches**

6. **Why not a bbappend.** Does the patch header record what makes this inexpressible from a
   downstream layer, and whether it is suitable to send upstream?
7. **Still applies.** Does the patch still apply to the pinned upstream checkout, against upstream's
   files as upstream writes them?

**RAUC / signing / secrets**

8. **One-way lock.** Is the keyring and `compatible` consequence understood
   ([`docs/updates.md`](docs/updates.md) §"The one-way lock"), and does a key change follow the
   order in [`docs/updates.md`](docs/updates.md) §"Rotating the signing key"?
9. **No secret as a build input.** Does any value a card's `/boot/config` holds
   ([`docs/device.md`](docs/device.md) §"Configuring a card") become something bitbake reads? That makes one
   image per site, with that site's wireless credentials inside every update bundle.
10. **No identity in the tree.** Does any tracked file gain a value the public-repository rule at the
    top of this file names? Fixtures included: a test that needs an address uses a documentation
    address, not a real one.

**Tooling, guards & CI**

11. **Proved it can fail.** Was the new or edited check watched failing — the defect seeded, the seed
    confirmed to have landed, and the spelled-differently-but-valid variant confirmed to still pass?
    A guard keyed on the same literal as the thing it guards cannot see that thing fail.
12. **The finding's own repro.** Was the reproduction that surfaced the defect re-run against the
    fix, rather than a test written afterwards that resembles it?
13. **Every case, again.** Where a step was added to a sequence, was the whole sequence re-run
    against the cases it already passed — first where those steps share mutable state?
14. **Orphaned names.** Where a recipe, check or workflow step was removed, does any operator-facing
    reference to its name survive that no gate reaches — a justfile `[doc()]`, a workflow step
    `name:`, a `--help` string?

**Docs**

15. **Cross-references resolve.** Does CI's lychee step pass, and does every `§"Heading"` citation name
    a real heading, by name and not by line number, with no anchored directory link?
16. **One home.** Is each fact stated in the document that owns it, and cited rather than restated
    everywhere else? Strip the citation out of the sentence: if what remains still asserts what the
    cited document asserts, it restates rather than cites.
17. **Timeless, and current.** Does the prose describe what the tree does, with the history it
    replaced left to the issue and pull request rather than kept as a "no longer" clause?
