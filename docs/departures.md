# Departures from the organization's standards

Each rule of the organization's standards (`standards/` in WisewareOrg/.github) that this repository does not
apply, to what, why, and its acceptance. A rule not listed here applies to every file
it names. An entry is "proposed" until it is accepted, and its pull request lists it for review until then.

## SH-5 in `kiosk-slot-hook.sh` and `outage.sh`

- **Rule:** SH-5, error handling (`standards/shell.md`, read at bfdccde): a POSIX `sh` script's first command is
  `set -eu`.
- **Applies to:** `meta-wisekiosk/recipes-core/bundles/files/kiosk-slot-hook.sh` and
  `tests/target_suite/outage.sh`, and no other script. Every other script is held to SH-5.
- **Instead:** the hook's first command is `set -u`; `outage.sh` sets no option. Neither stops on a failed
  command.
- **Why, `kiosk-slot-hook.sh`:** every path exits 0, because a non-zero exit from a RAUC hook aborts the
  install. With `-e`, a failed copy of the machine-id into the new slot would refuse the update; without it, the
  install goes on and the new slot boots with its own machine-id. Whether an update is refused when the
  machine-id cannot be carried over is a product decision, not a coding rule.
- **Why, `outage.sh`:** it pins the network to a BSSID no access point carries, in memory only. With `-e`, any
  failed command after the pin ends the script before its un-pin and its give-up reboot, and the board stays off
  the network until it is power-cycled, since the link the host would repair it over is the one cut.
- **Holder:** the shared checks do not run SH-5, so review alone limits this departure to these two files.
- **Accepted:** proposed in pull request 573 (bring meta-wisekiosk onto the wise-ci entry).
- **Reopen if:** the hook is ruled to fail closed, which then needs a board `rauc install` with `/data/etc`
  unwritable showing the install refused and the booted slot good; or `outage.sh` arms its give-up reboot before
  the cut, so that recovery does not depend on the script running to its end.
