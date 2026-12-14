"""Module entry point enabling ``python -m edgefleet`` (Roadmap 2.8)."""

from __future__ import annotations

from edgefleet.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
