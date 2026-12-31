"""Every tracked path that names the fleet signing key's directory names the Justfile's `fleet-key`."""

import re

from just_values import evaluate
from repo_tree import ROOT, Repo

KEY_DIRECTORY = r"local/keys/kiosk-[0-9]+"


def test_every_named_key_directory_is_the_fleet_key() -> None:
    """After a rotation, a copy that still names the old key makes a key in the wrong directory.

    The recipes' signing certificate is then missing and recipe parsing stops.
    """
    fleet_key = evaluate("fleet-key")
    hits = Repo(ROOT).grep(KEY_DIRECTORY, ":!tests/")

    named = {hit: re.search(KEY_DIRECTORY, hit) for hit in hits}
    stale = [hit for hit, found in named.items() if found and found.group(0) != f"local/keys/{fleet_key}"]

    assert hits, "no tracked file names a `local/keys/kiosk-<year>` directory"
    assert not stale, f"these name a key directory other than the Justfile's fleet-key {fleet_key}: {stale}"
