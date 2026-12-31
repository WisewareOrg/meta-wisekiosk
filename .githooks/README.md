# The identity scan

This repository is public. A device address, hostname, SSID, PSK hash, MAC, serial or machine-id in
a tracked file, in a doc, a test fixture or a comment, is refused: none of it is credential-shaped, so
no secret scanner stops it, and together it fingerprints one network. The real values live in the
gitignored `local/` and on the card's boot partition; a board is found at use time with the
[find-board](../.claude/skills/find-board/SKILL.md) skill. A fixture that needs an address uses a
documentation address.

[`identity-scan.sh`](identity-scan.sh) runs gitleaks over a copy of what the commit contains. The
patterns in [`identity.toml`](identity.toml) recognise a shape with no configuration, and are the one
list of what is recognised. A hostname or an SSID has no recognisable shape, so only a known value
catches one: the gitignored `local/identity.toml` holds one `[[rules]]` table per value with an `id`, a
`description` and `regex = '''\Q<value>\E'''`, and nothing else, since the scan adds the patterns itself.
A known file that names a pattern's `id` is refused.

The pre-commit hook, installed by `just install-hooks`, refuses a commit when that file is missing or
holds no rule, or when `gitleaks` is not on `PATH`; CI has no `local/`, so it runs the patterns alone.
A refusal prints each finding's file, line and remedy, and neither gitleaks's allow comment nor a
`.gitleaksignore` exempts one. By hand:

```sh
.githooks/identity-scan.sh local/identity.toml
```

[`identity-scan_test.bats`](identity-scan_test.bats) tests the scan with bats-core, over the index of a throwaway
repository, with every identity-shaped value made up and assembled at run time.
