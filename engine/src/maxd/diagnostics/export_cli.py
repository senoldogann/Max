"""``maxd-diagnostics``: write the support bundle the owner can hand to someone.

Without ``--report`` the bundle carries the engine's last hour. With a report
it carries the report, the lines of the requests and runs that report names,
and nothing else. The note and the screenshot leave the Mac only when the
owner adds ``--with-note`` or ``--with-screenshot``; the installer's log tail
only with ``--with-install-log``. An existing destination is refused.
"""

import argparse
import os
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from maxd.diagnostics.export import (
    BundleRequest,
    MissingDestinationFolder,
    ScreenshotMissing,
    build_bundle,
)
from maxd.settings import Settings
from maxd.store.reports import ReportStore, UnreadableReport


@dataclass(frozen=True, slots=True)
class Parsed:
    """The command line, judged."""

    out: Path
    report: UUID | None
    with_note: bool
    with_screenshot: bool
    with_install_log: bool


def report_key(raw: str) -> UUID:
    """``raw`` as a report's UUID v4, or a parser error."""
    try:
        key = UUID(raw)
    except ValueError:
        raise argparse.ArgumentTypeError("expected a UUID v4") from None
    if key.version != 4:
        raise argparse.ArgumentTypeError("expected a UUID v4")
    return key


def parse_arguments(argv: list[str]) -> Parsed:
    parser = argparse.ArgumentParser(prog="maxd-diagnostics", description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--report", type=report_key)
    parser.add_argument("--with-note", action="store_true")
    parser.add_argument("--with-screenshot", action="store_true")
    parser.add_argument("--with-install-log", action="store_true")
    args = parser.parse_args(argv)
    if (args.with_note or args.with_screenshot) and args.report is None:
        parser.error("--with-note and --with-screenshot need --report")
    return Parsed(
        args.out,
        args.report,
        args.with_note,
        args.with_screenshot,
        args.with_install_log,
    )


def run(argv: list[str], settings: Settings) -> int:
    """Write the bundle and print its path; 1 when it cannot be built."""
    parsed = parse_arguments(argv)
    request = BundleRequest(
        parsed.out,
        parsed.report,
        parsed.with_note,
        parsed.with_screenshot,
        parsed.with_install_log,
    )
    try:
        if parsed.report is not None and not settings.database_path.is_file():
            print(f"No Max database at {settings.database_path}.", file=sys.stderr)
            return 1
        store = ReportStore(settings.database_path, settings.data_dir / "reports")
        row = store.show_read_only(parsed.report) if parsed.report is not None else None
        path = build_bundle(settings, request, row)
    except FileExistsError:
        print(f"{parsed.out} already exists; choose another name.", file=sys.stderr)
        return 1
    except (ScreenshotMissing, MissingDestinationFolder, UnreadableReport) as error:
        print(str(error), file=sys.stderr)
        return 1
    except LookupError as error:
        print(str(error), file=sys.stderr)
        return 1
    except (OSError, sqlite3.Error) as error:
        print(f"Could not build {parsed.out}: {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    print(path)
    return 0


def main() -> None:
    raise SystemExit(run(sys.argv[1:], Settings.from_env(os.environ)))
