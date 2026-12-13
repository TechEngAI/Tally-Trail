"""Command-line tools: `python -m app.cli <command>`."""

import argparse
import asyncio
import getpass
import sys
from collections.abc import Callable
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import AppError
from app.db.session import get_engine, get_sessionmaker
from app.ledger.keys import generate_seed
from app.services.orgs import create_platform_admin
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


async def run_create_platform_admin(
    email: str,
    display_name: str,
    read_password: Callable[[str], str],
    session_factory: async_sessionmaker[AsyncSession],
) -> int:
    """Create the PLATFORM org (if missing) and a PLATFORM_ADMIN. The password is read twice
    with `read_password` (getpass), never taken from the command line."""
    password = read_password("Password (12-128 characters): ")
    if read_password("Repeat password: ") != password:
        print("Passwords do not match; nothing created.", file=sys.stderr)
        return 1
    try:
        async with session_factory() as session:
            pseudonym = await create_platform_admin(session, email, display_name, password)
    except AppError as exc:
        issues = "; ".join(f"{d['field']}: {d['issue']}" for d in exc.details or [])
        print(f"Refused: {exc.message} {issues}".strip(), file=sys.stderr)
        return 1
    print(f"Created platform admin {pseudonym}")
    return 0


async def _create_platform_admin(email: str, display_name: str) -> int:
    try:
        return await run_create_platform_admin(
            email, display_name, getpass.getpass, get_sessionmaker()
        )
    finally:
        await get_engine().dispose()


def main(argv: list[str] | None = None) -> int:
    """Parse arguments and run one command; returns the process exit code."""
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    load = commands.add_parser("load-units", help="load polling units from the starter CSV")
    load.add_argument("csv_path", type=Path)
    commands.add_parser(
        "gen-server-key", help="print a new Ed25519 seed and public key for SERVER_SIGNING_KEY"
    )
    admin = commands.add_parser(
        "create-platform-admin",
        help="create the first platform admin (password is prompted, never an argument)",
    )
    admin.add_argument("--email", required=True)
    admin.add_argument("--display-name", required=True)
    args = parser.parse_args(argv)

    if args.command == "create-platform-admin":
        return asyncio.run(_create_platform_admin(args.email, args.display_name))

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
