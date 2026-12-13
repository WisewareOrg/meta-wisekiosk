"""Host suite: the CVE scan of the build the job just produced can run."""

import subprocess


def test_cve_scan_runs():
    """`just _audit` exits 0 on this build: the scan ran, and findings do not fail it."""
    result = subprocess.run(["just", "_audit"], check=False)
    assert result.returncode == 0, f"just _audit exited {result.returncode}; the scan did not run, see its stderr above"
