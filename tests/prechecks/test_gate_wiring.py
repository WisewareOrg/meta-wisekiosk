"""The install, flash and commit routes each run the check that guards them."""

import pytest
from repo_tree import ROOT, Repo

GATE_TREE = r'^[^#]*reproducibility-gate\.sh" --tree'
GATE_IMAGE = r'^[^#]*reproducibility-gate\.sh" --image'
SCAN = r"^[^#]*scrub-identity\.py --check"
SCAN_PARTIAL = r"^[^#]*scrub-identity\.py --check --allow-partial"


class TestGateWiring:
    """A deleted call line cannot be prevented, only seen; each row reads one call."""

    @pytest.fixture(autouse=True)
    def setup(self) -> None:
        """Open the repository the prechecks run in."""
        self.repo = Repo(ROOT)

    def test_kiosk_install_runs_the_gate_on_the_tree(self) -> None:
        """An install that skips the tree check ships a build nobody can name."""
        hits = self.repo.grep(GATE_TREE, "tools/kiosk-install.sh")

        assert hits, "tools/kiosk-install.sh no longer runs reproducibility-gate.sh --tree on a non-comment line"

    def test_flash_runs_the_gate_on_the_image(self) -> None:
        """A flash that skips the image check can write a stale or foreign image to a card."""
        hits = self.repo.grep(GATE_IMAGE, "tools/flash.sh")

        assert hits, "tools/flash.sh no longer runs reproducibility-gate.sh --image on a non-comment line"

    def test_the_commit_hook_runs_the_identity_scan(self) -> None:
        """A hook without the scan lets device identity be committed."""
        hits = self.repo.grep(SCAN, ".githooks/pre-commit")

        assert hits, ".githooks/pre-commit no longer runs scrub-identity.py --check on a non-comment line"

    def test_the_commit_hook_scan_is_strict(self) -> None:
        """`--allow-partial` skips the known-value half, which only a clone lacks; the hook has the file."""
        self.repo.assert_pathspec_matches(".githooks/pre-commit")

        hits = self.repo.grep(r"--allow-partial", ".githooks/pre-commit")

        assert hits == [], "the commit hook weakens the identity scan:\n" + "\n".join(hits)

    def test_ci_runs_the_identity_scan_with_allow_partial(self) -> None:
        """CI has no gitignored identity file, so it must pass `--allow-partial` or the scan can never go green."""
        hits = self.repo.grep(SCAN_PARTIAL, ".github/workflows/guards.yml")

        assert hits, "guards.yml no longer runs scrub-identity.py --check --allow-partial on a non-comment line"
