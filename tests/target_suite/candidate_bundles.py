"""The image updates the image-update tests offer: copies of the candidate's bundle, edited and re-signed."""

import contextlib
import os
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path
from typing import NamedTuple

import just_values
import pytest
from board.app.inspector import Inspector
from container_dir import BENCH_BUILD

_REPO = Path(__file__).resolve().parents[2]
_BUNDLES_SCRIPT = "/work/tests/target_suite/update_bundles.sh"


class CandidateBundles(NamedTuple):
    """The five test bundles, this run's nonce, and the candidate they were made from.

    Attributes:
        new_build: a bundle whose page carries a stamp of this run's.
        no_kernel: a bundle whose image has no kernel to load.
        dead_kernel: a bundle whose kernel hangs at its first instruction.
        no_init: a bundle whose kernel runs, but whose image has no init and no shell.
        no_network: a bundle whose image starts but cannot join the network.
        nonce: what the board's `/tmp` must hold for a test bundle's install-check hook to accept it.
        hash: the candidate bundle's hash, as RAUC records it for the slot it installs.
        candidate: the bench's image the board was installed with, on the host.
    """

    new_build: Path
    no_kernel: Path
    dead_kernel: Path
    no_init: Path
    no_network: Path
    nonce: str
    hash: str
    candidate: Path

    @classmethod
    def build(
        cls, cleanup: contextlib.ExitStack, bench_candidate: str | None, bench_image: Path | None
    ) -> "CandidateBundles":
        """Build the test bundles in a `/tmp` run directory through `tools/kas-run.sh`.

        They are copies of the bench's image the start-of-run install used, which is copied into the run
        directory the container mounts. Skips the test outside a build, where there is no candidate bundle.

        Args:
            cleanup: removes the run directory when it unwinds.
            bench_candidate: the commit under test, or None outside a build.
            bench_image: the bench's image for that commit, or None outside a build.

        Returns:
            The bundles.
        """
        if bench_image is None:
            pytest.skip("no bench_image: a plain pytest run, or bench test --skip-build")
        run_dir = Path(tempfile.mkdtemp(prefix="kiosk-update-bundles-", dir="/tmp"))
        cleanup.callback(shutil.rmtree, run_dir)
        nonce = uuid.uuid4().hex
        # what the new-build bundle's page carries, which makes it a different build from the candidate
        stamp = uuid.uuid4().hex
        staged = run_dir / bench_image.name
        shutil.copy(bench_image, staged)
        subprocess.run(
            [
                *BENCH_BUILD,
                str(_REPO / "tools" / "kas-run.sh"),
                "shell",
                just_values.evaluate("config"),
                "-c",
                f"bash {_BUNDLES_SCRIPT} {run_dir} {nonce} {stamp} {Inspector.ENVIRONMENT} {staged}",
            ],
            cwd=_REPO,
            env={**os.environ, "KAS_RUN_TMP_DIR": str(run_dir)},
            check=True,
        )
        return cls(
            run_dir / "new-build.raucb",
            run_dir / "no-kernel.raucb",
            run_dir / "dead-kernel.raucb",
            run_dir / "no-init.raucb",
            run_dir / "no-network.raucb",
            nonce,
            (run_dir / "candidate.hash").read_text().strip(),
            bench_image,
        )
