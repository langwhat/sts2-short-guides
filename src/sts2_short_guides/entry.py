"""CLI entry point composing sts2-short-guides with sts2-harness."""

from __future__ import annotations

from collections.abc import Sequence

from sts2_harness.cli import main as harness_main

from sts2_short_guides.provider import entry_materials


def main(argv: Sequence[str] | None = None) -> int:
    return harness_main(argv, materials=entry_materials())


if __name__ == "__main__":
    raise SystemExit(main())
