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


def j(sep: str, *parts: str) -> str:
    """Join parts, so a shaped value never appears contiguously in this file.

    Args:
        sep: the separator.
        *parts: the pieces.

    Returns:
        The joined value.
    """
    return sep.join(parts)


MAC = j(":", "02", "1a", "2b", "3c", "4d", "5e")
BROADCAST = j(":", *["ff"] * 6)
NULL = j(":", *["00"] * 6)
HEX32 = "5f3e" + "9a0c" * 7
IP10 = j(".", "10", "1", "2", "3")
SITE = "KIOSK_" + "HOSTNAME"
URL = "KIOSK_" + "URL"

REFUSE = {
    "MAC": f"ether {MAC} dev wlan0\n",
    "MAC, upper case": f"ether {MAC.upper()}\n",
    "MAC, the whole text": MAC,
    "private IPv4 10/8": f"ssh root@{IP10}\n",
    "private IPv4 172.16/12": "host " + j(".", "172", "20", "1", "9") + "\n",
    "private IPv4 192.168/16": "curl http://" + j(".", "192", "168", "7", "42") + ":8080/\n",
    "machine-id beside the word": f"machine-id: {HEX32}\n",
    "machine-id under the journal path": f"/var/log/journal/{HEX32}/system.journal\n",
    "machine-id after KIOSK_MACHINE_ID": "KIOSK_" + f"MACHINE_ID {HEX32}\n",
    "truncated machine-id": f"Machine ID {HEX32[:16]}\n",
    "IPv6 link-local": "inet6 " + j(":", "fe80", "", "1a", "2bff", "fe3c", "4d5e") + "/64\n",
    "board serial": "Serial\t: " + "0123" + "4567" + "89ab" + "cdef\n",
    "filled-in site value": f'{SITE} = "lobby"\n',
    "filled-in site value, ?=": "WIFI_" + 'SSID ?= "lobby"\n',
    "site value containing a global-allowlist word": f'{SITE} = "falsetto"\n',
    "a gitleaks:allow line": f"ssh root@{IP10}  # gitleaks" + ":allow\n",
    # A value one separator after an allowed one.
    "MAC one space after the broadcast address": f"{BROADCAST} {MAC}\n",
    "MAC on the line after the broadcast address": f"{BROADCAST}\n{MAC}\n",
    "MAC one comma after the null address": f"{NULL},{MAC}\n",
    "MAC after null then broadcast": f"{NULL} {BROADCAST} {MAC}\n",
    "site value after a ${VAR} one on the same line": f'{URL}="${{U}}" {SITE}="lobby"\n',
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
    "public IPv4": "nameserver " + j(".", "9", "9", "9", "9") + "\n",
    "three-part version": "version " + j(".", "10", "0", "1") + "\n",
    "machine-id with its hex on the next line": f"machine-id:\n{HEX32}\n",
    "40-hex commit sha beside machine-id": f"machine-id commit {HEX32}abcd0123\n",
}


def scan(text: str) -> list[str]:
    """The rule ids gitleaks reports for text under the committed identity rules.

    Args:
        text: the content scanned.

    Returns:
        The rule ids hit, sorted.
    """
    gitleaks = shutil.which("gitleaks")
    assert gitleaks, "gitleaks is not on PATH; the identity rules cannot be judged without it"
    proc = subprocess.run(
        [
            gitleaks,
            "stdin",
            "--config",
            str(RULES),
            "--ignore-gitleaks-allow",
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
    assert proc.returncode in (0, 1), proc.stderr
    return sorted({finding["RuleID"] for finding in json.loads(proc.stdout or "[]")})


@pytest.mark.parametrize("text", REFUSE.values(), ids=REFUSE.keys())
def test_an_identity_shape_is_refused(text: str) -> None:
    """A shape the repository keeps out is reported.

    Args:
        text: the content scanned.
    """
    assert scan(text), f"no identity rule fired on: {text!r}"


@pytest.mark.parametrize("text", PASS.values(), ids=PASS.keys())
def test_a_legitimate_look_alike_passes(text: str) -> None:
    """A value the tree legitimately carries is not reported.

    Args:
        text: the content scanned.
    """
    assert scan(text) == [], f"an identity rule fired on a legitimate value: {text!r}"
