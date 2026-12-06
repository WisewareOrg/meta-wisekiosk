"""No site value (WiFi, URL, hostname, machine id, nameserver) reaches a build input."""

import pytest
from repo_tree import ROOT, Repo

SITE_VARIABLES = "WIFI_SSID|WIFI_PSK_HASH|KIOSK_URL|KIOSK_HOSTNAME|KIOSK_MACHINE_ID|KIOSK_NAMESERVER"
KAS_ENTRY_POINTS = ("kiosk-*.yaml", "includes/kiosk.yaml")
BUILD_INPUTS = (*KAS_ENTRY_POINTS, "meta-wisekiosk", "includes", "patches", ":!*.md")


class TestSiteValues:
    """A tracked or included secrets.yaml would publish site values, so no build input carries one."""

    @pytest.fixture(autouse=True)
    def setup(self) -> None:
        """Open the repository the prechecks run in."""
        self.repo = Repo(ROOT)

    def test_secrets_yaml_is_not_tracked(self) -> None:
        """A tracked secrets.yaml would publish the site values the identity scan sees only when filled in."""
        tracked = self.repo.tracked("secrets.yaml")

        assert tracked == [], f"secrets.yaml is tracked: {tracked}"

    def test_no_build_input_references_a_site_variable(self) -> None:
        """A `${SITE_VALUE}` in a kas file, the layer or an added patch line would bake a site value into an image."""
        self.repo.assert_pathspec_matches(*BUILD_INPUTS)

        hits = self.repo.grep(rf"\$\{{({SITE_VARIABLES})\}}", *BUILD_INPUTS)
        live = [h for h in hits if not self.is_comment_or_deleted_line(h)]

        assert live == [], "a build input references a site variable:\n" + "\n".join(live)

    def test_kas_does_not_include_secrets_yaml(self) -> None:
        """Listing secrets.yaml as a kas include would make every build read the site values."""
        self.repo.assert_pathspec_matches(*KAS_ENTRY_POINTS)

        hits = self.repo.grep(r"^[[:space:]]*-[[:space:]]*secrets\.yaml", *KAS_ENTRY_POINTS)

        assert hits == [], "a kas file includes secrets.yaml:\n" + "\n".join(hits)

    @staticmethod
    def is_comment_or_deleted_line(hit: str) -> bool:
        """Tell a whole-line comment or a patch's deleted line from a live reference.

        Args:
            hit: a `path:line:text` grep hit.

        Returns:
            True when the text is a comment, or a deleted line of a `.patch` file.
        """
        path, _, text = hit.split(":", 2)
        return text.lstrip().startswith("#") or (path.endswith(".patch") and text.startswith("-"))
