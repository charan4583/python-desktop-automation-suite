"""Entry point for the Python Desktop Automation & GUI Utilities Suite."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

if not getattr(sys, "frozen", False):
    SRC_DIR = Path(__file__).resolve().parent / "src"
    if str(SRC_DIR) not in sys.path:
        sys.path.insert(0, str(SRC_DIR))

from automation_suite.app import AutomationApp  # noqa: E402
from automation_suite.config import APP_TITLE, APP_VERSION  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=APP_TITLE)
    parser.add_argument(
        "--check-core",
        action="store_true",
        help="Initialize core services, run startup reconciliation, and exit.",
    )
    args = parser.parse_args(argv)

    app = AutomationApp()
    if args.check_core:
        try:
            print(
                f"{APP_TITLE} v{APP_VERSION} — Core OK "
                f"(reconciled={len(app.startup_reconciliation)})"
            )
            return 0
        finally:
            app.shutdown()

    app.run_gui()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
