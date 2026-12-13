"""Packaging and pytest configuration smoke check only; does not verify application behavior."""

import edgefleet


def test_package_imports_with_version() -> None:
    assert isinstance(edgefleet.__version__, str)
    assert edgefleet.__version__ == "0.1.0"
