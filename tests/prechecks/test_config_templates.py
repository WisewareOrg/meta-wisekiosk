"""The templates the image ships for the boot partition's config/ hold placeholders, never site values."""

import pytest
from repo_tree import ROOT, Repo

TEMPLATE_NAMES = ("wpa_supplicant.conf", "hostname", "resolv.conf", "kiosk.conf")
PLACEHOLDER = "CHANGE_ME"


class TestConfigTemplates:
    """Each template is a native config file a card's owner edits in place."""

    @pytest.fixture(autouse=True)
    def setup(self) -> None:
        """Open the repository the prechecks run in."""
        self.repo = Repo(ROOT)

    def template_paths(self, name: str) -> list[str]:
        """Find the tracked layer files with a template's name.

        Args:
            name: the template's file name.

        Returns:
            The tracked paths under meta-wisekiosk whose file name is `name`.
        """
        return self.repo.tracked(f"meta-wisekiosk/**/{name}")

    @pytest.mark.parametrize("name", TEMPLATE_NAMES)
    def test_the_layer_ships_the_template(self, name: str) -> None:
        """A missing template leaves a card with nothing to edit.

        Args:
            name: the template's file name.
        """
        found = self.template_paths(name)

        assert len(found) == 1, f"expected one tracked {name} under meta-wisekiosk, found {found}"

    @pytest.mark.parametrize("name", TEMPLATE_NAMES)
    def test_the_template_holds_the_placeholder(self, name: str) -> None:
        """A template without the placeholder cannot be told from an edited file, so it is never refused.

        Args:
            name: the template's file name.
        """
        found = self.template_paths(name)
        assert len(found) == 1, f"expected one tracked {name} under meta-wisekiosk, found {found}"

        text = (ROOT / found[0]).read_text()

        assert PLACEHOLDER in text, f"{found[0]} does not contain {PLACEHOLDER}"

    @pytest.mark.parametrize("name", TEMPLATE_NAMES)
    def test_the_template_has_unix_line_endings(self, name: str) -> None:
        """A CR in wpa_supplicant.conf or kiosk.conf breaks the value a Windows-edited card carries to the board.

        Args:
            name: the template's file name.
        """
        found = self.template_paths(name)
        assert len(found) == 1, f"expected one tracked {name} under meta-wisekiosk, found {found}"

        data = (ROOT / found[0]).read_bytes()

        assert b"\r" not in data, f"{found[0]} contains a carriage return"
