"""The built image reads per-board config from the boot partition's /boot/config, not from /data/config."""

import re
from pathlib import Path

import pytest
from conftest import ROOTFS_TARBALL

SYSTEM_UNIT_DIRS = ("usr/lib/systemd/system", "lib/systemd/system", "etc/systemd/system")
CONFIG_READERS = ("wpa_supplicant.service", "kiosk.service", "kiosk-provision.service")
SITE_FILES = ("wpa_supplicant.conf", "hostname", "resolv.conf", "kiosk.conf")
DEPLOY_KIOSK_CONFIG = Path(ROOTFS_TARBALL).parent / "kiosk-config"
BOOT_OPTIONS = "defaults,fmask=0177,dmask=0077"


class TestBootConfig:
    """Each reader of a site file names /boot/config and orders after /boot is mounted."""

    @pytest.fixture(autouse=True)
    def setup(self, rootfs: Path) -> None:
        """Keep the unpacked image.

        Args:
            rootfs: the unpacked root filesystem of the built image.
        """
        self.rootfs = rootfs

    def unit_text(self, name: str) -> str:
        """Read an installed unit.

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

    def active_lines(self, text: str) -> list[str]:
        """Drop comment lines.

        Args:
            text: a file's text.

        Returns:
            The lines that are not comments.
        """
        return [line for line in text.splitlines() if not line.lstrip().startswith("#")]

    def unit_values(self, name: str, key: str) -> list[str]:
        """Collect every whitespace-separated value a unit gives a directive.

        Args:
            name: the unit's file name.
            key: the directive, such as `After`.

        Returns:
            The values, across all of the directive's lines.
        """
        values: list[str] = []
        for line in self.active_lines(self.unit_text(name)):
            name_, _, value = line.strip().partition("=")
            if name_ == key:
                values += value.split()
        return values

    def test_wpa_supplicant_reads_its_conf_from_the_boot_partition(self) -> None:
        """A unit pointing at /data/config brings up no network on a card configured by editing /boot."""
        exec_start = " ".join(self.unit_values("wpa_supplicant.service", "ExecStart"))

        assert "-c /boot/config/wpa_supplicant.conf" in exec_start, f"wpa_supplicant ExecStart is: {exec_start}"

    def test_kiosk_reads_its_environment_from_the_boot_partition(self) -> None:
        """A kiosk.service reading /data/config/kiosk.conf ignores the file the card's owner edits."""
        env_files = self.unit_values("kiosk.service", "EnvironmentFile")

        assert "-/boot/config/kiosk.conf" in env_files or "/boot/config/kiosk.conf" in env_files, (
            f"kiosk.service EnvironmentFile is: {env_files}"
        )

    def test_resolv_conf_is_a_link_to_the_runtime_copy(self) -> None:
        """A resolv.conf link elsewhere leaves non-root readers such as systemd-timesyncd without DNS."""
        link = self.rootfs / "etc/resolv.conf"

        assert link.is_symlink(), "/etc/resolv.conf is not a symlink"
        assert str(link.readlink()) == "/run/kiosk/resolv.conf", f"/etc/resolv.conf -> {link.readlink()}"

    def test_the_runtime_resolv_conf_is_copied_from_the_boot_partition(self) -> None:
        """A tmpfiles entry copying from /data/config would serve the card's owner a file they never edit."""
        tmpfiles = (self.rootfs / "etc/tmpfiles.d/kiosk-resolv.conf").read_text()
        copies = [line.split() for line in self.active_lines(tmpfiles) if line.startswith("C ")]

        assert ["C", "/run/kiosk/resolv.conf", "-", "-", "-", "-", "/boot/config/resolv.conf"] in copies, (
            f"kiosk-resolv.conf copies: {copies}"
        )

    def test_provision_reads_the_site_files_from_the_boot_partition(self) -> None:
        """kiosk-provision reading hostname or the others from /data/config would apply a stale copy."""
        script = "\n".join(self.active_lines((self.rootfs / "usr/bin/kiosk-provision").read_text()))
        stale = [name for name in SITE_FILES if re.search(rf"/data/config/{re.escape(name)}", script)]

        assert "/boot/config" in script, "kiosk-provision never names /boot/config"
        assert stale == [], f"kiosk-provision names /data/config for: {stale}"

    @pytest.mark.parametrize("unit", CONFIG_READERS)
    def test_reader_orders_after_the_boot_partition_is_mounted(self, unit: str) -> None:
        """A reader started before /boot is mounted reads an empty directory and reports the card unconfigured.

        Args:
            unit: the reader's unit file name.
        """
        mounts_for = self.unit_values(unit, "RequiresMountsFor")

        assert "/boot" in mounts_for, f"{unit} has RequiresMountsFor={mounts_for}; it does not wait for /boot"

    def test_the_recovery_script_is_in_the_image(self) -> None:
        """A recipe that installs nothing leaves a board with no recovery script."""
        recover = self.rootfs / "usr/sbin/kiosk-recover"

        assert recover.is_file(), "the image ships no /usr/sbin/kiosk-recover"

    def test_boot_partition_is_mounted_for_root_only(self) -> None:
        """A world-readable /boot exposes the Wi-Fi passphrase in config/wpa_supplicant.conf to every local user."""
        fstab = (self.rootfs / "etc/fstab").read_text()
        entries = [line.split() for line in self.active_lines(fstab) if len(line.split()) >= 4]
        boot = [fields for fields in entries if fields[1] == "/boot"]
        assert len(boot) == 1, f"/etc/fstab has {len(boot)} /boot entries"

        assert boot[0][2] == "vfat", f"/boot is mounted as {boot[0][2]}"
        assert boot[0][3] == BOOT_OPTIONS, f"/boot options are {boot[0][3]}, expected {BOOT_OPTIONS}"

    @pytest.mark.parametrize("name", SITE_FILES)
    def test_the_build_deploys_the_template_to_the_boot_partition(self, name: str) -> None:
        """A template that is not among the deployed boot files never reaches the card's FAT partition.

        Args:
            name: the template's file name.
        """
        template = DEPLOY_KIOSK_CONFIG / name

        assert template.is_file(), f"the build deploys no {template}"
