from __future__ import annotations

import argparse
import sys

from faults.catalog import load_packs, load_scenarios
from faults.runner import execute, execute_pack, gate


def main(argv: list[str] | None = None) -> None:
    """List scenarios/packs, run one, run a pack, or mark a finished run as failed."""
    parser = argparse.ArgumentParser(description="Fault catalog")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="Print scenario ids")
    sub.add_parser("list-packs", help="Print multi-label pack ids")
    execute_parser = sub.add_parser("execute", help="Apply one scenario and check the failure")
    execute_parser.add_argument("scenario")
    execute_parser.add_argument(
        "--ci",
        action="store_true",
        help="Exit 1 after the scenario so the CI run stays red",
    )
    pack_parser = sub.add_parser(
        "execute-pack",
        help="Apply independent pack patches once and check the combined failures",
    )
    pack_parser.add_argument("pack")
    pack_parser.add_argument(
        "--ci",
        action="store_true",
        help="Exit 1 after the pack so the CI run stays red",
    )
    sub.add_parser("gate", help="Exit 1 so a completed scenario stays a failed CI run")
    args = parser.parse_args(argv)
    if args.cmd == "list":
        for scenario in load_scenarios():
            print(scenario.id)
        return
    if args.cmd == "list-packs":
        for pack in load_packs():
            print(f"{pack.id}\t{','.join(pack.members)}")
        return
    try:
        if args.cmd == "execute":
            code = execute(args.scenario)
            raise SystemExit(1 if args.ci else code)
        if args.cmd == "execute-pack":
            code = execute_pack(args.pack)
            raise SystemExit(1 if args.ci else code)
        raise SystemExit(gate())
    except ValueError as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(2) from exc


if __name__ == "__main__":
    main()
