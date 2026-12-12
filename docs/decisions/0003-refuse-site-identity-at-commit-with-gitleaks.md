# 0003 — Refuse site identity at commit with gitleaks and this repository's own rules

**Status:** accepted
**Decided:** 2026-12-12 (#440 Investigate replacing scrub-identity.py with gitleaks identity rules; the owner's rulings on its findings)
**Rev:** 1

## Revisions

- **rev 1** — 2026-12-12 — first written (#440 Investigate replacing scrub-identity.py with gitleaks identity rules).

## Context

This repository is public, and site identity — a device address, hostname, SSID, PSK hash, MAC, serial
or machine-id — must never reach it. None of it is credential-shaped, so a secret scanner's default
rules do not stop it. The gate that does is the commit hook: once a value is pushed it is published,
and the repository does not rewrite history.

The gate was a hand-written Python scanner with two halves: six regular expressions for the shapes,
and a substring match against the known values in a gitignored map. The owner prefers a maintained
tool to a hand-written one, and gitleaks already runs here for secrets. What counts as identifying
was out of scope: the replacement had to refuse what the scanner refused and pass what it passed,
judged on the contract cases of the investigation, #440 Investigate replacing scrub-identity.py with
gitleaks identity rules, whose findings comment holds every measurement cited below.

## Decision

The identity scan is gitleaks 8 with rules this repository writes, run by the commit hook over a copy
of everything the commit will contain, and by CI with the patterns alone.

- **The rules are their own config.** [`.githooks/identity.toml`](../../.githooks/identity.toml) holds
  the patterns and extends nothing, so gitleaks' default allowlist does not apply to them. The
  secrets config, `.gitleaks.toml`, and CI's history scan with it are unchanged.
- **The known values are a gitleaks config.** The gitignored `local/identity.toml` holds one rule
  per value, written `\Q<value>\E`, and is the only list of scanned values. The scan adds the
  patterns to it, so the list cannot leave them out. The hook refuses a commit when that file is
  missing or holds no rule.
- **The hook scans the index.** It scans everything the commit will contain, not the working tree
  and not only the staged change, so a value added to the known list is checked against files
  already committed.
- **No finding is exempt.** An inline `gitleaks:allow` comment exempts nothing, and a committed
  `.gitleaksignore` is scanned like any other file and never obeyed.
- **gitleaks decodes.** Its default decoding of base64, hex and percent-encoding stays on.
- **The MAC rule lists what it accepts.** RE2 has no lookaround, so the rule spells out every
  address except the broadcast and null ones, rather than allowlisting those two.
- **gitleaks comes from the host.** The hook runs the `gitleaks` on `PATH`; CI installs the version
  its workflows pin.

## Alternatives considered

**Keep the hand-written scanner.** It worked, but it read the working tree rather than the index,
so a value staged and then edited or deleted only in the working copy was committed unchecked
(#486 The identity scan reads the working tree, not what the commit contains), and it skipped any file
that was not UTF-8. Fixing that in the scanner keeps a parser the owner would rather not maintain.

**Put the identity rules in `.gitleaks.toml`, extending gitleaks' defaults.** Every rule then
inherits the default global allowlist. Measured on gitleaks 8.30.1, that passes six inputs the
hand-written scanner refuses: a site value containing `false` (the entry `(?i)^true|false|null$` is
unanchored), one ending in `null`, an absolute `/var/…` path, a `{{ template }}`, a machine-id of
one repeated letter, and a plain `$VAR` reference. `useDefault` cannot be turned off per rule. It
would also put the identity patterns into CI's full-history scan, which on gitleaks 8.30.1 at
`e589909e` found matches in commits older than the hand-written scanner.

**Let the known-value file extend the patterns itself.** It needs no composing step, but the file is
hand-written, and one that omits its `[extend]` table scans its known values alone, with nothing to
say so.

**Keep the known values in the markdown map and generate the TOML from it.** The list could never go
stale, but the generator is a hand-written parser, which is what this decision removes. **Keep both,
by hand,** is a second list that drifts from the first, and a value in one and not the other goes
unscanned with nothing to say so.

**Scan only the staged diff** (`gitleaks git --staged`). Faster, but it never checks a newly known
value against files already committed; measured, a commit adding an unrelated file is accepted when
an earlier commit holds the newly known value.

**Turn decoding off.** Decoding is most of a scan's cost, but without it a base64-encoded address
passes.

**Allowlist the broadcast and null MACs.** A rule with a consumed boundary and an allowlist loses the
next match: the allowlisted address consumes the separator a following real MAC needs as its leading
boundary, and gitleaks then drops the allowlisted match. Measured, a real MAC one space, comma or
newline after the broadcast address passes. Dropping the trailing boundary instead closes that, but
refuses a run of seven or more colon-separated hex octets, which the hand-written scanner passes.
The explicit list costs a long expression and a slower scan.

**Rename `.gitleaksignore` to a fixed name before scanning.** gitleaks obeys the file at the root of
the scanned tree, so it has to move. A fixed target is a name the commit can also stage: a staged
file of that name is overwritten and never scanned. Refusing when the target is already tracked is
sound, but refuses a clean commit that happens to hold both. Scanning the file in a second run
outside the copy is sound, at two runs and two reports. A precheck refusing any tracked
`.gitleaksignore` is structural, but forbids one for the secrets scan too and acts in CI, not at the
commit.

**Pin gitleaks in the repository's `mise.toml`.** One version for the hook and CI, but the owner's
hosts carry command-line tools outside mise, and the global gitleaks hook would keep running that
copy, so a commit would run two versions. The contract test,
[`.githooks/identity_test.py`](../../.githooks/identity_test.py), runs on whichever version runs it,
so a change in behaviour on either fails a test rather than passing silently.

## Consequences

- A hostname, an SSID or any other known value is refused only where `local/identity.toml` exists,
  as with the hand-written scanner; CI scans the patterns alone, and cannot see a value added and
  removed within one pull request.
- The hook is stricter than the scanner it replaces: it judges the index, decodes encodings, and
  scans files that are not UTF-8.
- A commit's scan costs more than the hand-written scanner's, about three times as much measured on
  gitleaks 8.30.1 at `e589909e`, and grows with the tree.
- gitleaks is a hard dependency of the commit hook. Its behaviour on these rules was measured on
  8.30.1; a host and CI on different versions are not compared by anything but the contract test.
- The rules are TOML a reader can audit without a parser, but the MAC expression is long, and only
  its test makes it reviewable.
- Fixing #200 scrub-identity: plain $VAR in a site-config assignment is reported as a leak, or #94
  scrub-identity is blind to a site value in a systemd Environment= line, is a change to these rules
  and their contract test, with no code.
