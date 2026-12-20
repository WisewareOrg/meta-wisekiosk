---
name: find-board
description: >-
  Find a wisekiosk board's address on a LAN when it is not known. Read the router's DHCP lease list,
  pick the Raspberry Pi by its vendor prefix, and confirm by logging in. Invoke when a board does not
  answer at its recorded address, after a re-flash or a router change, or before the first contact
  with a new board.
---

# Find a board

The tree records no board address, so a board whose address is not known is found by reading the
router, not by sweeping the network.

1. **Get the lease list.** Open the router's DHCP client list, or its export. The subnet comes from
   the person who knows the network and is passed in as an argument to this procedure; it is never
   written into the tree.
2. **Pick the Pi.** A Raspberry Pi's MAC starts with one of the public vendor prefixes
   `b8:27:eb`, `dc:a6:32`, `e4:5f:01`, `28:cd:c1`, `2c:cf:67`. A board newer than this list may carry
   another prefix, so when none matches, read the whole list for a host name or an address that
   appeared when the board was powered on.
3. **Register it, then confirm.** A prefix says a Raspberry Pi, not which one. Add the address to the
   host's labgrid exporter config by hand (the skill does not edit it; where it lives is in
   [WiseBenchManager's README](https://github.com/WisewareOrg/WiseBenchManager/blob/main/README.md), "Running it"), then:

   ```sh
   uv run --locked bench exec <place> -- tools/kiosk-ssh.sh <place> true
   ```

   The address is the board only when this succeeds. [`docs/device.md`](../../../docs/device.md)
   §"Reaching a board" owns how a recipe reaches a board.

Write the address into the gitignored `local/`, never a tracked file
(the [organization guide](https://github.com/WisewareOrg/.github/blob/main/CONTRIBUTING.md#public-repositories)'s public-repository rule).
