"""Command-line tools: `python -m app.cli <command>`."""

import argparse
import asyncio
import sys
from pathlib import Path

from app.db.session import get_engine, get_sessionmaker
from app.ledger.keys import generate_seed
from app.services.polling_units import InvalidUnitsFile, load_units, read_units_file


async def _load_units(path: Path) -> int:
    try:
        units = read_units_file(path)
    except InvalidUnitsFile as exc:
        print(f"Nothing loaded: {len(exc.errors)} invalid row(s) in {path}", file=sys.stderr)
        for error in exc.errors:
            print(f"  line {error.line}: {error.reason}", file=sys.stderr)
        return 1
    try:
        async with get_sessionmaker()() as session:
            result = await load_units(session, units)
    finally:
        await get_engine().dispose()
    print(f"Loaded {result.total} polling units ({result.new} new, {result.updated} updated)")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Parse arguments and run one command; returns the process exit code."""
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    load = commands.add_parser("load-units", help="load polling units from the starter CSV")
    load.add_argument("csv_path", type=Path)
    commands.add_parser(
        "gen-server-key", help="print a new Ed25519 seed and public key for SERVER_SIGNING_KEY"
    )
    args = parser.parse_args(argv)

    if args.command == "gen-server-key":
        # Printed to stdout only, for the operator to copy into .env. Never logged.
        seed, public_key = generate_seed()
        print(f"SERVER_SIGNING_KEY={seed}")
        print(f"# public key (base64url): {public_key}")
        return 0

    if args.command == "load-units":
        if not args.csv_path.is_file():
            print(f"File not found: {args.csv_path}", file=sys.stderr)
            return 1
        return asyncio.run(_load_units(args.csv_path))
    parser.error(f"unknown command {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
