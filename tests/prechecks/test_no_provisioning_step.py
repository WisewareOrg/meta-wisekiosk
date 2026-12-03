"""A card is configured by editing its boot partition; no provisioning step remains in the tree."""

import pytest
from repo_tree import ROOT, Repo


class TestNoProvisioningStep:
    """The provisioning script and its recipe are absent, not kept beside the boot-partition config."""

    @pytest.fixture(autouse=True)
    def setup(self) -> None:
        """Open the repository the prechecks run in."""
        self.repo = Repo(ROOT)

    def test_provision_script_is_gone(self) -> None:
        """A tracked tools/provision.sh keeps a second way to configure a card that writes /data."""
        tracked = self.repo.tracked("tools/provision.sh")

        assert tracked == [], f"tools/provision.sh is tracked: {tracked}"

    def test_provision_fresh_card_recipe_is_gone(self) -> None:
        """A provision-fresh-card recipe would call the deleted script or keep a per-card step alive."""
        self.repo.assert_pathspec_matches("Justfile")

        hits = self.repo.grep(r"^provision-fresh-card[[:space:]:]", "Justfile")

        assert hits == [], "the Justfile defines provision-fresh-card:\n" + "\n".join(hits)
