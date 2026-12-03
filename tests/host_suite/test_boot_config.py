"""The built image reads per-board config from the boot partition's /boot/config, not from /data/config."""

import re
from pathlib import Path

import pytest
from conftest import ROOTFS_TARBALL

SYSTEM_UNIT_DIRS = ("usr/lib/systemd/system", "lib/systemd/system", "etc/systemd/system")
CONFIG_READERS = ("wpa_supplicant.service", "kiosk.service", "kiosk-provision.service")
SITE_FILES = ("wpa_supplicant.conf", "hostname", "resolv.conf", "kiosk.conf")
DEPLOY_BOOTFILES = Path(ROOTFS_TARBALL).parent / "bootfiles"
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
            match = re.match(rf"\s*{key}=(.*)", line)
            if match:
                values += match.group(1).split()
        return values

    def test_wpa_supplicant_reads_its_conf_from_the_boot_partition(self) -> None:
        """A unit still pointing at /data/config brings up no network on a card configured by editing /boot."""
        exec_start = " ".join(self.unit_values("wpa_supplicant.service", "ExecStart"))

        assert "-c /boot/config/wpa_supplicant.conf" in exec_start, f"wpa_supplicant ExecStart is: {exec_start}"

    def test_kiosk_reads_its_environment_from_the_boot_partition(self) -> None:
        """A kiosk.service still reading /data/config/kiosk.conf ignores the file the card's owner edits."""
        env_files = self.unit_values("kiosk.service", "EnvironmentFile")

        assert "-/boot/config/kiosk.conf" in env_files or "/boot/config/kiosk.conf" in env_files, (
            f"kiosk.service EnvironmentFile is: {env_files}"
        )

    def test_resolv_conf_is_a_link_to_the_boot_partition(self) -> None:
        """A resolv.conf link into /data/config leaves DNS to a file nobody edits any more."""
        link = self.rootfs / "etc/resolv.conf"

        assert link.is_symlink(), "/etc/resolv.conf is not a symlink"
        assert str(link.readlink()) == "/boot/config/resolv.conf", f"/etc/resolv.conf -> {link.readlink()}"

    def test_provision_reads_the_site_files_from_the_boot_partition(self) -> None:
        """kiosk-provision reading hostname or the others from /data/config would apply a stale copy."""
        script = "\n".join(self.active_lines((self.rootfs / "usr/bin/kiosk-provision").read_text()))
        stale = [name for name in SITE_FILES if re.search(rf"/data/config/{re.escape(name)}", script)]

        assert "/boot/config" in script, "kiosk-provision never names /boot/config"
        assert stale == [], f"kiosk-provision still names /data/config for: {stale}"

    @pytest.mark.parametrize("unit", CONFIG_READERS)
    def test_reader_orders_after_the_boot_partition_is_mounted(self, unit: str) -> None:
        """A reader started before /boot is mounted reads an empty directory and reports the card unconfigured.

        Args:
            unit: the reader's unit file name.
        """
        mounts_for = self.unit_values(unit, "RequiresMountsFor")

        assert "/boot" in mounts_for, f"{unit} has RequiresMountsFor={mounts_for}; it does not wait for /boot"

    @pytest.mark.parametrize("unit", ["wpa_supplicant.service", "kiosk.service"])
    def test_consumer_requires_the_provision_check(self, unit: str) -> None:
        """A consumer that does not require kiosk-provision starts on a card whose template was never edited.

        Args:
            unit: the consumer's unit file name.
        """
        requires = self.unit_values(unit, "Requires")

        assert "kiosk-provision.service" in requires, f"{unit} has Requires={requires}"

    def test_provision_refuses_a_template_still_holding_a_placeholder(self) -> None:
        """Without the refusal an unedited template is used: the board joins no network and reports nothing."""
        script = "\n".join(self.active_lines((self.rootfs / "usr/bin/kiosk-provision").read_text()))

        assert "still holds CHANGE_ME" in script, "kiosk-provision never reports 'still holds CHANGE_ME'"
        assert re.search(r"^\s*exit 1\b", script, re.MULTILINE), "kiosk-provision never exits 1"

    def test_the_recovery_script_is_in_the_image(self) -> None:
        """A recipe that installs nothing leaves a board with no recovery script once provision.sh is gone."""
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
        template = DEPLOY_BOOTFILES / "config" / name

        assert template.is_file(), f"the build deploys no {template}"
