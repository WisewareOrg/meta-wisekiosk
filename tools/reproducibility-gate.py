#!/usr/bin/env python3
"""Refuse to put an image on a board unless the software on it can be rebuilt from what is published.

  tools/reproducibility-gate.py --tree                 -- clean + pushed
  tools/reproducibility-gate.py --image <rootfs.ext4>  -- ... and the image names HEAD

There is no override flag; see docs/image.md.
"""

import os
import re
import shutil
import sys
from collections.abc import Sequence

import toolkit
from toolkit import RefusalError, text

USAGE = [
    "Refuse to put an image on a board unless the software on it can be rebuilt",
    "from what is published.",
    "",
    "  tools/reproducibility-gate.py --tree                 -- clean + pushed",
    "  tools/reproducibility-gate.py --image <rootfs.ext4>  -- ... and the image names HEAD",
]
SHA = re.compile(r"[0-9a-f]{40}")


def git(*args: str) -> tuple[int, str]:
    """Run git, its errors discarded.

    Args:
        *args: The git arguments.

    Returns:
        The exit status and the output with its trailing newlines removed.
    """
    done = toolkit.run_tool(["git", *args])
    return done.returncode, text(done.stdout).rstrip("\n")


def parse(argv: Sequence[str]) -> tuple[str, str]:
    """Read the one mode flag and the image path.

    Args:
        argv: The arguments after the program's name.

    Returns:
        The mode, `tree` or `image`, and the image path, empty without `--image`.

    Raises:
        RefusalError: An argument is unknown, two modes are given, or none is.
    """
    mode = ""
    image = ""
    words = list(argv)
    while words:
        word = words.pop(0)
        if word == "-h" or word == "--help":
            raise RefusalError(USAGE, 0, to_stdout=True)
        if word not in ("--tree", "--image"):
            raise RefusalError([f"unknown argument: {word}", "", *USAGE], 2)
        if mode:
            raise RefusalError([f"two mode flags given: --{mode} and {word}", "", *USAGE], 2)
        mode = word.removeprefix("--")
        if word == "--image":
            image = words.pop(0) if words else ""
    if not mode:
        raise RefusalError(["no mode given", "", *USAGE], 2)
    if mode == "image" and not image:
        raise RefusalError(["REFUSING: --image was given an empty path"])
    return mode, image


def refuse(*lines: str) -> bool:
    """Print a refusal's lines.

    Args:
        *lines: The lines to print on standard error.

    Returns:
        True, so a check can return the refusal.
    """
    print("\n".join(lines), file=sys.stderr)
    return True


def check_tree(head: str) -> bool:
    """Judge that the working tree is clean and HEAD is published on origin.

    Args:
        head: The commit HEAD names.

    Returns:
        Whether either refused.
    """
    refused = False
    dirty = git("status", "--porcelain")[1]
    if dirty:
        refused = refuse(
            "REFUSING: the working tree is not clean -- this build is not reproducible from any commit:",
            *[f"        {line}" for line in dirty.split("\n")],
            "        commit or stash these, then rebuild.",
        )
    else:
        print("ok    working tree is clean")
    code, remote = git("ls-remote", "origin")
    if code != 0 or not remote:
        refused = refuse(
            f"REFUSING: cannot reach origin -- cannot prove {head} is published, so refusing",
            "        this gate never assumes; get online, or push, and retry.",
        )
    elif is_published(head, remote):
        print(f"ok    HEAD ({head}) is published on origin")
    else:
        refused = refuse(
            "REFUSING: HEAD is on no ref published to origin:",
            f"        {head}",
            "        push the branch, then rebuild -- an unpushed commit cannot be checked out by anyone else.",
        )
    return refused


def is_published(head: str, remote: str) -> bool:
    """Judge that HEAD is, or is an ancestor of, a commit the remote lists. Nothing is fetched.

    Args:
        head: The commit HEAD names.
        remote: The output of `git ls-remote origin`.

    Returns:
        Whether HEAD is reachable from an origin ref already in the local object store.
    """
    for sha in sorted({line.split()[0] for line in remote.split("\n") if line.split()}):
        if sha == head:
            return True
        if git("cat-file", "-e", f"{sha}^{{commit}}")[0] == 0 and git("merge-base", "--is-ancestor", head, sha)[0] == 0:
            return True
    return False


def check_image(image: str, head: str) -> bool:
    """Judge that the image's build record names HEAD.

    Args:
        image: The rootfs.ext4 path.
        head: The commit HEAD names.

    Returns:
        Whether the image was refused.
    """
    if not os.path.isfile(image):
        return refuse(f"REFUSING: no image artifact at {image} -- nothing to attribute; build first")
    if shutil.which("debugfs") is None:
        return refuse(f"REFUSING: debugfs missing -- cannot read {image}; install e2fsprogs")
    info = text(toolkit.run_tool(["debugfs", "-R", "cat /etc/buildinfo", image]).stdout).replace("\r", "").rstrip("\n")
    layer = next((w for w in map(str.split, info.split("\n")) if w[:2] == ["meta-wisekiosk", "="]), [])
    rev = layer[2] if len(layer) > 2 else ""
    commit = rev.rpartition(":")[2]
    if not info:
        return refuse(
            f"REFUSING: no /etc/buildinfo in {image} -- this image cannot name the commit it was built from",
            '        is INHERIT += "image-buildinfo" still in includes/kiosk.yaml?',
        )
    if not rev:
        return refuse(
            f"REFUSING: /etc/buildinfo in {image} has no meta-wisekiosk layer line -- "
            "the layer was renamed or is not in BBLAYERS"
        )
    if not SHA.fullmatch(commit):
        return refuse(
            f"REFUSING: the image records '{commit}', not a 40-character sha -- "
            f"the build could not read its own git tree, so nothing in {image} is attributable"
        )
    if commit != head:
        return refuse(
            "REFUSING: the image was not built from HEAD:",
            f"        image: {commit}",
            f"        HEAD : {head}",
            "        run `just build` -- the host sha is in do_image's",
            "        signature (kiosk-buildinfo-cachesafe), so a moved HEAD re-stamps.",
            "        Or check out the commit the image came from.",
        )
    print(f"ok    image names HEAD ({commit})")
    return False


def gate(mode: str, image: str) -> int:
    """Run the gate from the repository root.

    Args:
        mode: `tree` or `image`.
        image: The rootfs.ext4 path, used by `image`.

    Returns:
        0 when the gate passes, 1 when it refuses.

    Raises:
        RefusalError: This is not a git repository, or it has no HEAD.
    """
    code, root = git("rev-parse", "--show-toplevel")
    if code != 0 or not root:
        raise RefusalError(["REFUSING: not inside a git repository -- nothing to attribute an image to"])
    os.chdir(root)
    code, head = git("rev-parse", "HEAD")
    if code != 0 or not head:
        raise RefusalError(["REFUSING: this repository has no HEAD commit"])
    refused = check_tree(head)
    if mode == "image":
        refused = check_image(image, head) or refused
    if refused:
        print("\nreproducibility gate REFUSED", file=sys.stderr)
        return 1
    print("\nreproducibility gate passed")
    return 0


def main(argv: Sequence[str]) -> int:
    """Run the gate.

    Args:
        argv: The arguments after the program's name.

    Returns:
        The exit status: 0 passed, 2 bad usage, 1 refused.
    """
    try:
        return gate(*parse(argv))
    except RefusalError as refusal:
        return refusal.emit()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
