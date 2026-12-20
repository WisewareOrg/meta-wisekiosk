"""The built image's readers take the site files from the copies kiosk-provision makes from /boot/config."""

import re
from pathlib import Path

import just_values
import pytest

SYSTEM_UNIT_DIRS = ("etc/systemd/system", "usr/lib/systemd/system", "lib/systemd/system")
CONFIG_READERS = ("wpa_supplicant.service", "kiosk.service", "systemd-timesyncd.service")
SITE_FILES = ("wpa_supplicant.conf", "hostname", "resolv.conf", "kiosk.conf")
BOOT_OPTIONS = "defaults,fmask=0177,dmask=0077"
DEPENDS_ON_DATA = (
    r"^(?:Condition|Assert)PathIsMountPoint=!?/data/?$",
    r"^(?:Requires|Requisite|BindsTo)=.*\bdata\.mount\b.*$",
    r"^RequiresMountsFor=(?:.*[ \t])?/data(?:/\S*)?(?:[ \t].*)?$",
)


class TestBootConfig:
    """Each reader names its /run/kiosk copy and starts after kiosk-provision, which reads /boot/config."""

    @pytest.fixture(autouse=True)
    def setup(self, rootfs: Path) -> None:
        """Keep the unpacked image.

        Args:
            rootfs: the unpacked root filesystem of the built image.
        """
        self.rootfs = rootfs

    def unit_text(self, name: str) -> str:
        """Read an installed unit from the first directory holding it, in systemd's precedence order.

        Args:
            name: the unit's file name.

        Returns:
            The unit's text.
        """
        for unit_dir in SYSTEM_UNIT_DIRS:
            path = self.rootfs / unit_dir / name
            if path.is_file():
                return path.read_text()
        pytest.fail(f"the image ships no {name} in {SYSTEM_UNIT_DIRS}")

    def matching_lines(self, text: str, pattern: str) -> list[str]:
        """Find the lines of a file that match a pattern.

        Args:
            text: a file's text.
            pattern: a regular expression, anchored with ^ and $ by the caller to exclude comments.

        Returns:
            The matching lines.
        """
        return re.findall(pattern, text, re.MULTILINE)

    def test_wpa_supplicant_reads_its_conf_from_the_cleaned_copy(self) -> None:
        """A unit pointing at /boot/config or /data/config reads a file the board has not cleaned, or none."""
        unit = self.unit_text("wpa_supplicant.service")

        hits = self.matching_lines(unit, r"^ExecStart=.* -c /run/kiosk/wpa_supplicant\.conf( .*)?$")

        assert len(hits) == 1, "wpa_supplicant.service has no ExecStart= line with -c /run/kiosk/wpa_supplicant.conf"

    def test_kiosk_reads_its_environment_from_the_cleaned_copy(self) -> None:
        """A kiosk.service reading /boot/config/kiosk.conf takes a file the board has not cleaned."""
        unit = self.unit_text("kiosk.service")

        hits = self.matching_lines(unit, r"^EnvironmentFile=-/run/kiosk/kiosk\.conf$")

        assert len(hits) == 1, "kiosk.service has no line EnvironmentFile=-/run/kiosk/kiosk.conf"

    def test_resolv_conf_is_a_link_to_the_runtime_copy(self) -> None:
        """A resolv.conf link elsewhere leaves non-root readers such as systemd-timesyncd without DNS."""
        link = self.rootfs / "etc/resolv.conf"

        assert link.is_symlink(), "/etc/resolv.conf is not a symlink"
        assert str(link.readlink()) == "/run/kiosk/resolv.conf", f"/etc/resolv.conf -> {link.readlink()}"

    def test_provision_reads_the_site_files_from_the_boot_partition(self) -> None:
        """kiosk-provision reading hostname or the others from /data/config would apply a stale copy."""
        script = (self.rootfs / "usr/bin/kiosk-provision").read_text()

        stale = self.matching_lines(script, r"/data/config/(?:" + "|".join(map(re.escape, SITE_FILES)) + ")")

        assert "/boot/config" in script, "kiosk-provision never names /boot/config"
        assert stale == [], f"kiosk-provision names /data/config for: {stale}"

    def test_kiosk_provision_does_not_depend_on_data(self) -> None:
        """A kiosk-provision that waits for /data leaves the network unconfigured on a board whose /data is down."""
        unit = self.unit_text("kiosk-provision.service")

        hits = [line for pattern in DEPENDS_ON_DATA for line in self.matching_lines(unit, pattern)]

        assert hits == [], f"kiosk-provision.service depends on /data through: {hits}"

    def test_kiosk_provision_orders_after_the_boot_partition_is_mounted(self) -> None:
        """A kiosk-provision started before /boot is mounted reads an empty directory and reports no card."""
        hits = self.matching_lines(self.unit_text("kiosk-provision.service"), r"^RequiresMountsFor=/boot$")

        assert len(hits) == 1, "kiosk-provision.service has no line RequiresMountsFor=/boot; it does not wait for /boot"

    @pytest.mark.parametrize("reader", CONFIG_READERS)
    def test_reader_orders_after_kiosk_provision(self, reader: str) -> None:
        """A reader started before kiosk-provision has made the copies finds none.

        Args:
            reader: the reader's unit file name.
        """
        before = self.matching_lines(self.unit_text("kiosk-provision.service"), r"^Before=(.*)$")

        assert reader in " ".join(before).split(), f"kiosk-provision.service has no Before= naming {reader}"

    def test_the_recovery_script_is_in_the_image(self) -> None:
        """A recipe that installs nothing leaves a board with no recovery script."""
        recover = self.rootfs / "usr/sbin/kiosk-recover"

        assert recover.is_file(), "the image ships no /usr/sbin/kiosk-recover"

    def test_boot_partition_is_mounted_for_root_only(self) -> None:
        """A world-readable /boot exposes the Wi-Fi passphrase in config/wpa_supplicant.conf to every local user."""
        fstab = (self.rootfs / "etc/fstab").read_text()

        hits = self.matching_lines(fstab, rf"^\S+\s+/boot\s+vfat\s+{re.escape(BOOT_OPTIONS)}\s")

        assert len(hits) == 1, f"/etc/fstab has {len(hits)} /boot vfat entries with options {BOOT_OPTIONS}"

    @pytest.mark.parametrize("name", SITE_FILES)
    def test_the_build_deploys_the_template_to_the_boot_partition(self, name: str) -> None:
        """A template that is not among the deployed boot files never reaches the card's FAT partition.

        Args:
            name: the template's file name.
        """
        template = Path(just_values.evaluate("deploy-dir")) / "kiosk-config" / name

        assert template.is_file(), f"the build deploys no {template}"
