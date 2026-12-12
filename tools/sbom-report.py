#!/usr/bin/env python3
"""Report the SBOM the build emitted: where it is, and how much it describes.

    sbom-report.py check    -- artifacts, SPDX version, and document counts

create-spdx runs on every build, so this needs no audit build. The SPDX and
manifest counts describe different sets -- every package built, against what the
image installed -- and are printed side by side, not reconciled. See
docs/security.md.
"""

import subprocess
import sys
from datetime import datetime
from pathlib import Path

# Globbed: the directory name is the SPDX version.
SPDX_ROOT_GLOB = "build/tmp-*/deploy/spdx/*"

# One document per built package, per architecture directory.
PACKAGE_GLOB = "*/packages/*.spdx.json"

# Both exist timestamped and symlinked; both are resolved and de-duplicated.
ARCHIVE_GLOB = "build/tmp-*/deploy/images/*/*.spdx.tar.zst"
IMAGE_MANIFEST_GLOB = "build/tmp-*/deploy/images/*/*.manifest"


def repo_top() -> Path:
    """The repository's top directory, from `git rev-parse --show-toplevel`.

    Returns:
        The top directory.
    """
    return Path(
        subprocess.run(
            ["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True
        ).stdout.strip()
    )


def newest(top: Path, pattern: str):
    """The most recently written match for a glob, or None.

    By mtime, resolved and de-duplicated; a resolved path that does not exist
    is skipped.

    Args:
        top: the directory the glob is relative to.
        pattern: the glob.

    Returns:
        The newest match, or None when nothing matches.
    """
    unique = {p.resolve() for p in top.glob(pattern)}
    found = sorted((p for p in unique if p.exists()), key=lambda p: p.stat().st_mtime, reverse=True)
    return found[0] if found else None


def check() -> int:
    """Print where the build's SBOM is and how many documents and packages it describes.

    Returns:
        The exit status: 0 when it reports or no SPDX output exists, 2 when the output holds no package document.
    """
    top = repo_top()
    root = newest(top, SPDX_ROOT_GLOB)
    if root is None or not root.is_dir():
        print(f"SKIPPED: no SPDX output under {SPDX_ROOT_GLOB} -- `just build` writes it")
        return 0

    documents = sorted(root.glob(PACKAGE_GLOB))
    if not documents:
        print(f"{root} holds no package documents -- refusing to report a pass", file=sys.stderr)
        return 2

    per_arch = {}
    for doc in documents:
        per_arch[doc.parent.parent.name] = per_arch.get(doc.parent.parent.name, 0) + 1
    for arch, n in sorted(per_arch.items()):
        print(f"{n:6d}  {arch}")

    # Timestamp from a file, not the version directory, whose mtime moves only when an entry is added or removed.
    archive = newest(top, ARCHIVE_GLOB)
    stamp = archive or max(documents, key=lambda p: p.stat().st_mtime)
    built = datetime.fromtimestamp(stamp.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
    print(f"\n{len(documents)} SPDX package documents, SPDX {root.name}, in {root.relative_to(top)} (built {built})")

    if archive is None:
        # The per-package documents above are the SBOM.
        print(f"no rolled-up archive under {ARCHIVE_GLOB}")
    else:
        mb = archive.stat().st_size / (1024 * 1024)
        print(f"archive:  {archive.relative_to(top)} ({mb:.1f} MiB, not opened here)")

    manifest = newest(top, IMAGE_MANIFEST_GLOB)
    if manifest is None:
        print(f"no image manifest under {IMAGE_MANIFEST_GLOB}")
    else:
        installed = sum(1 for line in manifest.read_text(errors="replace").splitlines() if line.strip())
        print(f"manifest: {manifest.relative_to(top)} ({installed} packages installed in the image)")
    return 0


def main() -> int:
    """Run `check`.

    Returns:
        The command's exit status, or 2 and the usage on any other argument.
    """
    if len(sys.argv) == 2 and sys.argv[1] == "check":
        return check()
    print(__doc__.strip().split("\n\n")[1], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
