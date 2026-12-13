"""Read and resolve problem reports locally, without an engine or device token."""

import argparse
import json
import os
import sqlite3
import sys
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import UUID

from maxd.diagnostics.export import (
    BundleRequest,
    MissingDestinationFolder,
    ScreenshotMissing,
    build_bundle,
)
from maxd.settings import Settings
from maxd.store.reports import ReportCapacity, ReportStatus, ReportStore, UnreadableReport


@dataclass(frozen=True, slots=True)
class Command:
    action: Literal["list", "show", "close", "reopen", "delete", "export"]
    key: UUID | None
    status: ReportStatus | None
    by: str | None
    out: Path | None
    with_note: bool
    with_screenshot: bool
    with_install_log: bool


def _report_id(raw: str) -> UUID:
    try:
        key = UUID(raw)
    except ValueError:
        raise argparse.ArgumentTypeError("expected a UUID v4") from None
    if key.version != 4:
        raise argparse.ArgumentTypeError("expected a UUID v4")
    return key


def parse_arguments(argv: list[str]) -> Command:
    parser = argparse.ArgumentParser(prog="maxd-reports", description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("list").add_argument("--status", choices=("open", "closed"))
    for action in ("show", "close", "reopen", "delete", "export"):
        command = sub.add_parser(action)
        command.add_argument("key", type=_report_id)
        if action == "close":
            command.add_argument("--by", required=True)
        if action == "export":
            command.add_argument("--out", required=True, type=Path)
            command.add_argument("--with-note", action="store_true")
            command.add_argument("--with-screenshot", action="store_true")
            command.add_argument("--with-install-log", action="store_true")
    args = parser.parse_args(
        argv,
        namespace=argparse.Namespace(
            key=None,
            status=None,
            by=None,
            out=None,
            with_note=False,
            with_screenshot=False,
            with_install_log=False,
        ),
    )
    return Command(
        args.action,
        args.key,
        args.status,
        args.by,
        args.out,
        args.with_note,
        args.with_screenshot,
        args.with_install_log,
    )


def _export(store: ReportStore, settings: Settings, command: Command, key: UUID) -> int | None:
    """Write the bundle, or report why it cannot be written; ``None`` for no report."""
    if command.out is None:
        raise RuntimeError("Export destination required by the command")
    row = store.show_read_only(key)
    if row is None:
        return None
    request = BundleRequest(
        command.out,
        key,
        command.with_note,
        command.with_screenshot,
        command.with_install_log,
    )
    try:
        print(build_bundle(settings, request, row))
    except FileExistsError:
        print(f"{command.out} already exists; choose another name.", file=sys.stderr)
        return 1
    except (ScreenshotMissing, MissingDestinationFolder) as error:
        print(str(error), file=sys.stderr)
        return 1
    except (OSError, sqlite3.Error) as error:
        print(f"Could not write {command.out}: {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    return 0


def _execute(store: ReportStore, settings: Settings, command: Command) -> int | None:
    """Run one command: 0 on success, 1 after a reported failure, ``None`` if absent."""
    if command.action == "list":
        print(json.dumps([asdict(row) for row in store.list(command.status)], indent=2))
        return 0
    key = command.key
    if key is None:
        raise RuntimeError("Report ID required by the command")
    match command.action:
        case "export":
            return _export(store, settings, command, key)
        case "show":
            row = store.show(key)
            if row is None:
                return None
            print(json.dumps(row.as_json(), indent=2))
            return 0
        case "close":
            if command.by is None:
                raise RuntimeError("Closing text required by the command")
            return 0 if store.close(key, command.by, datetime.now(UTC)) else None
        case "reopen":
            return 0 if store.reopen(key) else None
        case "delete":
            return 0 if store.delete(key) else None


def run(argv: list[str], settings: Settings) -> int:
    command = parse_arguments(argv)
    store = ReportStore(settings.database_path, settings.data_dir / "reports")
    try:
        if not settings.database_path.is_file():
            print(f"No Max database at {settings.database_path}.", file=sys.stderr)
            return 1
        result = _execute(store, settings, command)
        if result is not None:
            return result
    except UnreadableReport as error:
        print(str(error), file=sys.stderr)
        return 1
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 2
    except ReportCapacity as error:
        print(
            f"Problem report capacity reached: {error.open_reports} open reports, "
            f"{error.screenshot_bytes} screenshot bytes.",
            file=sys.stderr,
        )
        return 1
    except (OSError, sqlite3.Error) as error:
        print(
            f"Could not access {settings.database_path}: {type(error).__name__}: {error}",
            file=sys.stderr,
        )
        return 1
    print("Problem report not found.", file=sys.stderr)
    return 1


def main() -> None:
    settings = Settings.from_env(os.environ)
    raise SystemExit(run(sys.argv[1:], settings))
