"""The identity rules refuse every shape the repository keeps out, and pass the tree's legitimate look-alikes.

Each value is fabricated and assembled at run time, so this file holds no contiguous identity shape and
passes the scan it tests.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

RULES = Path(__file__).resolve().parent / "identity.toml"


MAC = ":".join(["02", "1a", "2b", "3c", "4d", "5e"])
BROADCAST = ":".join(["ff"] * 6)
NULL = ":".join(["00"] * 6)
HEX32 = "5f3e" + "9a0c" * 7
IP10 = ".".join(["10", "1", "2", "3"])
SITE = "KIOSK_" + "HOSTNAME"
URL = "KIOSK_" + "URL"

MAC_RULE = "identity-mac"
IPV4_RULE = "identity-private-ipv4"
MACHINE_ID_RULE = "identity-machine-id"
SITE_RULE = "identity-site-value"

# Each shape, and the one rule that must report it.
REFUSE = {
    "MAC": (f"ether {MAC} dev wlan0\n", MAC_RULE),
    "MAC, upper case": (f"ether {MAC.upper()}\n", MAC_RULE),
    "MAC, the whole text": (MAC, MAC_RULE),
    "private IPv4 10/8": (f"ssh root@{IP10}\n", IPV4_RULE),
    "private IPv4 172.16/12": ("host " + ".".join(["172", "20", "1", "9"]) + "\n", IPV4_RULE),
    "private IPv4 192.168/16": ("curl http://" + ".".join(["192", "168", "7", "42"]) + ":8080/\n", IPV4_RULE),
    "machine-id beside the word": (f"machine-id: {HEX32}\n", MACHINE_ID_RULE),
    "machine-id under the journal path": (f"/var/log/journal/{HEX32}/system.journal\n", MACHINE_ID_RULE),
    "machine-id after KIOSK_MACHINE_ID": ("KIOSK_" + f"MACHINE_ID {HEX32}\n", MACHINE_ID_RULE),
    "truncated machine-id": (f"Machine ID {HEX32[:16]}\n", MACHINE_ID_RULE),
    "IPv6 link-local": (
        "inet6 " + ":".join(["fe80", "", "1a", "2bff", "fe3c", "4d5e"]) + "/64\n",
        "identity-ipv6-link-local",
    ),
    "board serial": ("Serial\t: " + "0123" + "4567" + "89ab" + "cdef\n", "identity-board-serial"),
    "filled-in site value": (f'{SITE} = "lobby"\n', SITE_RULE),
    "filled-in site value, ?=": ("WIFI_" + 'SSID ?= "lobby"\n', SITE_RULE),
    "site value containing a global-allowlist word": (f'{SITE} = "falsetto"\n', SITE_RULE),
    # A value one separator after a broadcast or null address, or after a ${VAR} reference.
    "MAC one space after the broadcast address": (f"{BROADCAST} {MAC}\n", MAC_RULE),
    "MAC on the line after the broadcast address": (f"{BROADCAST}\n{MAC}\n", MAC_RULE),
    "MAC one comma after the null address": (f"{NULL},{MAC}\n", MAC_RULE),
    "MAC after null then broadcast": (f"{NULL} {BROADCAST} {MAC}\n", MAC_RULE),
    "site value after a ${VAR} one on the same line": (f'{URL}="${{U}}" {SITE}="lobby"\n', SITE_RULE),
}

PASS = {
    "broadcast MAC (tests/target_suite/outage.sh)": (
        f'wpa_cli -i wlan0 set_network "$id" bssid {BROADCAST} > /dev/null\n'
    ),
    "null MAC": f"addr {NULL}\n",
    "placeholder": "ip link set wlan0 address <BENCH-MAC>\n",
    "${VAR} site value": f'{URL} = "${{{URL}}}"\n',
    "${VAR}/suffix site value": f'{URL} = "${{URL}}/x"\n',
    "empty site value": "WIFI_" + 'SSID = ""\n',
    "public IPv4": "nameserver " + ".".join(["9", "9", "9", "9"]) + "\n",
    "three-part version": "version " + ".".join(["10", "0", "1"]) + "\n",
    "machine-id with its hex on the next line": f"machine-id:\n{HEX32}\n",
    "40-hex commit sha beside machine-id": f"machine-id commit {HEX32}abcd0123\n",
}


class TestIdentityRules:
    """`.githooks/identity.toml`, judged by gitleaks on each fabricated text."""

    @pytest.fixture(autouse=True)
    def setup(self) -> None:
        """Find gitleaks; without it the rules cannot be judged, so every test fails here."""
        gitleaks = shutil.which("gitleaks")
        assert gitleaks, "gitleaks is not on PATH; the identity rules cannot be judged without it"
        self.gitleaks = gitleaks

    def scan(self, text: str) -> list[str]:
        """The rule ids gitleaks reports for text under the committed identity rules.

        Args:
            text: the content scanned.

        Returns:
            The rule ids hit, sorted.
        """
        # --exit-code 2 parts a finding from a fatal error, which gitleaks also exits 1 on.
        proc = subprocess.run(
            [
                self.gitleaks,
                "stdin",
                "--config",
                str(RULES),
                "--exit-code",
                "2",
                "--no-banner",
                "--log-level",
                "error",
                "--report-format",
                "json",
                "--report-path",
                "-",
            ],
            input=text,
            text=True,
            capture_output=True,
            check=False,
        )
        assert proc.returncode in (0, 2), proc.stderr
        return sorted({finding["RuleID"] for finding in json.loads(proc.stdout)})

    @pytest.mark.parametrize(("text", "rule"), REFUSE.values(), ids=REFUSE.keys())
    def test_an_identity_shape_is_refused(self, text: str, rule: str) -> None:
        """A shape the repository keeps out is reported by the rule that owns it, and no other.

        Args:
            text: the content scanned.
            rule: the rule id that must report it.
        """
        hits = self.scan(text)

        assert hits == [rule], f"{text!r} hit {hits}, not [{rule!r}]"

    @pytest.mark.parametrize("text", PASS.values(), ids=PASS.keys())
    def test_a_legitimate_look_alike_passes(self, text: str) -> None:
        """A value the tree legitimately carries is not reported.

        Args:
            text: the content scanned.
        """
        hits = self.scan(text)

        assert hits == [], f"{text!r} hit {hits}"
