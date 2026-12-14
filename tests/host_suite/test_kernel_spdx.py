"""Host suite: the build's SBOM lists the kernel's compiled sources, with modules and assembler files."""

import os
from collections.abc import Callable
from pathlib import Path

import pytest


def compiled_type(path: str) -> str:
    """Give a file's type as poky's SPDX filter reads it.

    This is `oe.spdx.is_compiled_source`'s own definition (`oe/spdx.py`): everything after the first dot
    of the basename. By it `hibernate-asm.S` has type `S`, and `vmlinux.lds.S` has type `lds.S`, which is
    no assembler source.

    Args:
        path: a file's path.

    Returns:
        The basename's text after its first dot, or an empty string when it has none.
    """
    return os.path.basename(path).partition(".")[2]


@pytest.fixture(scope="module")
def kernel_spdx_paths(read_spdx_recipe: Callable[[str], dict]) -> set[str]:
    """Read the kernel's listed source paths from the SPDX archive.

    The read is module-scoped because extracting the SPDX member scans a whole zstd stream, so it
    runs once for all cases.

    Args:
        read_spdx_recipe: reads one recipe's SPDX document from the build's archive.

    Returns:
        Every `fileName` of the kernel recipe's document, relative to the kernel tree: the leading
        `linux-raspberrypi-<version>/` component is removed, so the version is never spelled here.
    """
    document = read_spdx_recipe("linux-raspberrypi")
    return {file["fileName"].partition("/")[2] for file in document["files"]}


class TestKernelSpdx:
    """The kernel recipe's file list in the image's SPDX archive."""

    @pytest.fixture(autouse=True)
    def setup(self, kernel_spdx_paths: set[str]) -> None:
        """Keep the kernel's listed paths.

        Args:
            kernel_spdx_paths: the kernel's listed source paths, relative to the kernel tree.
        """
        self.paths = kernel_spdx_paths

    def test_lists_no_x86_source(self) -> None:
        """No C source, header or assembler file under `arch/x86/` is listed.

        Neither board compiles an x86 file, so a listed one shows the list is the whole tree and
        not the compiled sources.
        """
        assert "arch/x86/Kconfig" in self.paths, (
            "the kernel's SPDX does not list arch/x86/Kconfig, so it is no walk of the kernel tree "
            "and cannot show the filter"
        )

        x86_sources = sorted(
            path for path in self.paths if path.startswith("arch/x86/") and compiled_type(path) in {"c", "h", "S"}
        )

        assert not x86_sources, (
            f"the kernel's SPDX lists {len(x86_sources)} x86 sources, the first five {x86_sources[:5]!r}; "
            "expected none: neither board compiles x86"
        )

    def test_lists_assembler_sources(self) -> None:
        """Some listed file has poky's type `S`.

        poky filters type `S` once any debugsources path has it, and keeps a `.S` file only if its tree
        path is listed, so assembler paths gas recorded unrewritten list none, while the linker
        scripts (`*.lds.S`, type `lds.S`) stay, so the count is by poky's type and not by the suffix.
        """
        assembler = [path for path in self.paths if compiled_type(path) == "S"]
        suffixed_other = [path for path in self.paths if path.endswith(".S") and compiled_type(path) != "S"]

        assert assembler, (
            "the kernel's SPDX lists no assembler source (type S); a compiled `.S` whose debug path "
            f"poky does not rewrite drops every `.S`; {len(suffixed_other)} listed files end `.S` "
            "with another poky type and are not counted"
        )

    def test_lists_a_source_in_every_module_directory(self, rootfs: Path) -> None:
        """Every directory the image ships kernel modules from has a listed C or assembler source in it.

        The check is per directory, not per module: in a directory of several modules, one module's
        sources dropping out passes while another module's are listed. It catches the list losing the
        module format as a whole, as module compression does, and not a single module.

        Args:
            rootfs: the unpacked root filesystem.
        """
        module_directories = {
            module.parent.relative_to(kernel_root).as_posix()
            for kernel_root in rootfs.glob("usr/lib/modules/*/kernel")
            for module in kernel_root.glob("**/*.ko*")
        }
        assert module_directories, (
            "the image ships no in-tree kernel module under usr/lib/modules/*/kernel; nothing to check"
        )

        listed_directories = {os.path.dirname(path) for path in self.paths if compiled_type(path) in {"c", "S"}}
        bare = sorted(module_directories - listed_directories)

        assert not bare, (
            f"{len(bare)} of {len(module_directories)} module directories have no listed C or assembler "
            f"source, the first five {bare[:5]!r}"
        )
