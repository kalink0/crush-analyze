from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__, json_safe, runner
from .modules import UnknownModuleError, get_module, list_modules
from .parameters import ParameterError, parse_parameters


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="crush-analyze")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("list-modules", help="List bundled analyzer modules as JSON")

    run_parser = subparsers.add_parser("run", help="Run an analyzer module against an input directory")
    run_parser.add_argument("--module", required=True, help="ID of a bundled module")
    run_parser.add_argument("--input", required=True, help="Input directory to analyze")
    run_parser.add_argument("--output", required=True, help="Output JSON file path (contract v1)")
    run_parser.add_argument(
        "--param",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="A module parameter (repeatable). See list-modules for each module's parameters.",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "list-modules":
        print(json.dumps(list_modules(), indent=2))
        return 0

    input_path = Path(args.input)
    if not input_path.is_dir():
        print(f"error: --input {input_path} is not a directory", file=sys.stderr)
        return 2

    try:
        module_info = get_module(args.module)
    except UnknownModuleError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    try:
        parameters = parse_parameters(module_info.parameters, args.param)
    except ParameterError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    output_path = Path(args.output)
    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"error: cannot create output directory: {exc}", file=sys.stderr)
        return 2

    result = runner.run(module_info, input_path, parameters)

    try:
        output_path.write_text(json.dumps(result, indent=2, default=json_safe.default))
    except OSError as exc:
        print(f"error: cannot write output file: {exc}", file=sys.stderr)
        return 2

    return 1 if result["status"] == "error" else 0


if __name__ == "__main__":
    sys.exit(main())
