"""The TST tree's validator hand-off: Doorstop's path resolves to wise-ci's `item_validator`."""

import importlib.util
from pathlib import Path

from wise_ci.reqs.req_sha_item_validator import item_validator


def test_the_tree_hands_doorstop_wise_cis_item_validator() -> None:
    """Loading `.req_sha_item_validator.py` by its path exposes wise-ci's own `item_validator`."""
    path = Path(__file__).with_name(".req_sha_item_validator.py")
    spec = importlib.util.spec_from_file_location("req_sha_item_validator", path)
    assert spec is not None and spec.loader is not None, f"cannot load {path}"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.item_validator is item_validator
    assert module.__all__ == ["item_validator"]
