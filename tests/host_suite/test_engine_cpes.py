"""Host suite: the build's SBOM names the WPE engine under both NVD products the CVE scan matches on."""

import json
import subprocess
from pathlib import Path

import just_values
import pytest


@pytest.fixture(scope="module")
def engine_cpes() -> list[str]:
    """Read the SECURITY reference locators of the `wpewebkit` recipe package from the SPDX archive.

    The read is module-scoped because extracting the SPDX member scans a whole zstd stream,
    so it runs once for both cases.

    Returns:
        The `referenceLocator` of every SECURITY external reference on the recipe's SPDX packages.
    """
    archive = just_values.evaluate("spdx-archive")
    assert Path(archive).is_file(), f"no SPDX archive at {archive}; the suite runs after the build"
    member = subprocess.run(
        ["mise", "exec", "--", "tar", "--zstd", "-xOf", archive, "--wildcards", "*recipe-wpewebkit.spdx.json"],
        stdout=subprocess.PIPE,
        check=True,
    )
    document = json.loads(member.stdout)
    return [
        reference["referenceLocator"]
        for package in document["packages"]
        for reference in package.get("externalRefs", [])
        if reference["referenceCategory"] == "SECURITY"
    ]


class TestEngineCpes:
    """The `wpewebkit` recipe's SECURITY references in the image's SPDX archive."""

    @pytest.fixture(autouse=True)
    def setup(self, engine_cpes: list[str]) -> None:
        """Keep the SECURITY reference locators.

        Args:
            engine_cpes: the SECURITY reference locators of the `wpewebkit` recipe package.
        """
        self.locators = engine_cpes

    @pytest.mark.parametrize(("vendor", "product"), [("wpewebkit", "wpe_webkit"), ("webkitgtk", "webkitgtk")])
    def test_sbom_names_engine_as_product(self, vendor: str, product: str) -> None:
        """Some SECURITY reference carries the vendor and product, whatever the version.

        The pairs are declared here on purpose: they copy the engine's `CVE_PRODUCT` to catch
        drift, and the test outlives this layer's bbappend once upstream carries the same value.

        Args:
            vendor: the NVD vendor the engine is filed under.
            product: the NVD product the engine is filed under.
        """
        prefix = f"cpe:2.3:*:{vendor}:{product}:"
        assert any(locator.startswith(prefix) for locator in self.locators), (
            f"no wpewebkit SECURITY reference starts with {prefix!r}; found {self.locators!r}"
        )
