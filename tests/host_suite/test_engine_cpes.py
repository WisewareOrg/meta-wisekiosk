"""Host suite: the build's SBOM names the WPE engine under both NVD products the CVE scan matches on."""

import json
import subprocess
from pathlib import Path

import just_values
import pytest


class TestEngineCpes:
    """The `wpewebkit` recipe's SECURITY references in the image's SPDX archive.

    Attributes:
        locators: the `referenceLocator` of every external reference on the recipe's SPDX packages.
    """

    locators: list[str]

    @classmethod
    def setup_class(cls) -> None:
        """Read the SECURITY reference locators of the `wpewebkit` recipe package from the SPDX archive.

        The read is class-scoped because extracting the SPDX member scans a whole zstd stream,
        so it runs once for both cases.
        """
        archive = just_values.evaluate("spdx-archive")
        assert Path(archive).is_file(), f"no SPDX archive at {archive}; the suite runs after the build"
        member = subprocess.run(
            ["mise", "exec", "--", "tar", "--zstd", "-xOf", archive, "--wildcards", "*recipe-wpewebkit.spdx.json"],
            capture_output=True,
            check=True,
        )
        document = json.loads(member.stdout)
        cls.locators = [
            reference["referenceLocator"]
            for package in document["packages"]
            for reference in package.get("externalRefs", [])
            if reference["referenceCategory"] == "SECURITY"
        ]

    @pytest.mark.parametrize(("vendor", "product"), [("wpewebkit", "wpe_webkit"), ("webkitgtk", "webkitgtk")])
    def test_sbom_names_engine_as_product(self, vendor: str, product: str) -> None:
        """Some SECURITY reference carries the vendor and product, whatever the version.

        The pairs are declared here on purpose: they copy `CVE_PRODUCT` in
        `meta-wisekiosk/recipes-browser/wpewebkit/wpewebkit_%.bbappend` to catch drift, and the
        test outlives that bbappend once upstream carries the same value.

        Args:
            vendor: the NVD vendor the engine is filed under.
            product: the NVD product the engine is filed under.
        """
        prefix = f"cpe:2.3:*:{vendor}:{product}:"
        assert any(locator.startswith(prefix) for locator in self.locators), (
            f"no wpewebkit SECURITY reference starts with {prefix!r}; found {self.locators!r}"
        )
