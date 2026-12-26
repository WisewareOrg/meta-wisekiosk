# Agent working rules — meta-wisekiosk

The rules an AI agent works under in this repository, and only those no other document states. What
the repository is, is the [README](README.md); the index of its documents is [`docs/README.md`](docs/README.md). How to
run the checks and the conventions are in the README; how a change is proposed and merged is the
[organization guide](https://github.com/WisewareOrg/.github/blob/main/CONTRIBUTING.md). The global agent rules still apply.

- **An agent's own work happens in the one main checkout.** The fleet key and the operator notes live in
  its gitignored `local/`, so the agent uses no worktree and no second clone; the bench's build worktrees
  are the bench's own.
- **A Renovate entry ahead of ours in the merge queue may be taken out, and is never put back.**
  Renovate re-queues its own.
- **The lead arms the run-watchdog skill in the same turn any long work starts**, whoever started
  it: a build, bench run, capture or wait expected to take more than about 10 minutes. A teammate
  never arms one. A command that starts detached work, such as `bench test`, returns before the work
  ends, so nothing else reminds the lead.
- **Nothing irreversible is an agent's decision.** A change to the RAUC keyring or `compatible`, a
  write to `/boot`, a card flash — anything a board cannot recover from without hands on it — is
  prepared as a change for review and left to the owner.
