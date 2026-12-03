"""A card is configured by editing its boot partition; no provisioning step remains in the tree."""

import pytest
from repo_tree import ROOT, Repo


class TestNoProvisioningStep:
    """The provisioning script and its recipe are deleted, not left beside the boot-partition config."""

    @pytest.fixture(autouse=True)
    def setup(self) -> None:
        """Open the repository the prechecks run in."""
        self.repo = Repo(ROOT)

    def test_provision_script_is_gone(self) -> None:
        """A surviving tools/provision.sh keeps a second way to configure a card that writes /data."""
        tracked = self.repo.tracked("tools/provision.sh")

        assert tracked == [], f"tools/provision.sh is still tracked: {tracked}"

    def test_provision_fresh_card_recipe_is_gone(self) -> None:
        """A surviving recipe would call the deleted script or keep the old per-card step alive."""
        self.repo.assert_pathspec_matches("Justfile")

        hits = self.repo.grep(r"^provision-fresh-card[[:space:]]", "Justfile")

        assert hits == [], "the Justfile still defines provision-fresh-card:\n" + "\n".join(hits)
