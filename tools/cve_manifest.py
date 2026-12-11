"""The CVE manifest parser, shared by every tool that reads one.

A module, not a command: `cve-report.py`, `cve-delta.py`, `cve-scan.py` and
`layer-currency.py` all read the `.cve` manifest an audit build leaves behind.
Underscored so it can be imported; the tools stay hyphenated.

See docs/security.md.
"""

import re
from collections.abc import Iterator

# Every record opens with this key; the fields after it are order-independent.
RECORD_START = "LAYER"

LAYER = "LAYER"
PACKAGE = "PACKAGE NAME"
VERSION = "PACKAGE VERSION"
CVE = "CVE"
STATUS = "CVE STATUS"

# Why a finding was called Patched or Ignored: cpe-incorrect, disputed, upstream-wontfix and the rest.
DETAIL = "CVE DETAIL"

UNPATCHED = "Unpatched"

# `KEY: value`; the value may hold colons (MORE INFORMATION is a URL).
FIELD = re.compile(r"^([A-Z][A-Za-z0-9 ]*):[ ]?(.*)$")

# The keys the regex cannot tell from free NVD prose (a kernel stable-commit trailer inside CVE SUMMARY spells
# `CVE: CVE-...`). cve-check.bbclass writes all six once, before the free-prose fields, so the first write is the
# record's own value. DETAIL is reserved because cve-delta and cve-report read it.
RESERVED = (LAYER, PACKAGE, VERSION, CVE, STATUS, DETAIL)

# The keys every record must carry; DETAIL is reserved but optional.
REQUIRED = (LAYER, PACKAGE, VERSION, CVE, STATUS)


class ManifestError(Exception):
    """A manifest line that cannot be attributed to a record."""


def complete(rec: dict[str, str]):
    """One record, checked for the keys that identify it.

    A prose line starting `LAYER:` splits a record in two; the halves are short
    of the other required keys, which this checks.

    Args:
        rec: the record's `KEY: value` pairs.

    Returns:
        The record, unchanged.

    Raises:
        ManifestError: the record is short of a required key.
    """
    missing = [k for k in REQUIRED if k not in rec]
    if missing:
        raise ManifestError(
            f"a record carries no {', '.join(missing)} (it names "
            f"{rec.get(CVE) or rec.get(PACKAGE) or 'nothing'}), so free CVE "
            "prose has been read as the start of a record"
        )
    return rec


def records(text: str, hijacks: list[str] | None = None) -> Iterator[dict[str, str]]:
    """The manifest's `KEY: value` blocks, as dicts.

    Split on the LAYER key, not on blank lines. A reserved key repeated inside
    a record keeps its first value and appends a description of the repair to
    `hijacks`; a record short of a required key raises ManifestError.

    Args:
        text: the manifest's text.
        hijacks: collects the description of each repair, when given.

    Yields:
        dict[str, str]: Each record.
    """
    rec = None
    for line in text.splitlines():
        m = FIELD.match(line)
        if not m:
            continue
        key, value = m.group(1), m.group(2)
        if key == RECORD_START:
            if rec is not None:
                yield complete(rec)
            rec = {}
        if rec is None:
            continue
        if key in RESERVED and key in rec:
            if rec[key] != value and hijacks is not None:
                hijacks.append(
                    f"{rec.get(PACKAGE, '?')} {rec.get(CVE, '?')}: prose {key} {value!r} ignored for {rec[key]!r}"
                )
            continue
        rec[key] = value
    if rec is not None:
        yield complete(rec)


def report_hijacks(hijacks: list[str], prefix: str = "parsed:"):
    """Print each repair the parse made; every tool reading a manifest calls this.

    Args:
        hijacks: the repairs `records` collected.
        prefix: opens each printed line.
    """
    for note in hijacks:
        print(f"{prefix}   {note}")
