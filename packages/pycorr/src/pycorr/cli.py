"""Command line: ``pycorr list | describe | run | compare | validate``."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from typing import Any

from pycorr.core import CorrosionResult, InputError
from pycorr.registry import UnknownModelError, compare, get_model, list_models, predict
from pycorr.validation import coverage, markdown_report, validate


def _parse_inputs(pairs: Sequence[str]) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for pair in pairs:
        key, separator, text = pair.partition("=")
        if not separator:
            raise InputError({pair: "expected name=value"})
        if text.lower() in ("true", "false"):
            values[key] = text.lower() == "true"
            continue
        try:
            values[key] = float(text)
        except ValueError:
            values[key] = text  # a choice; the model checks it
    return values


def _show(result: CorrosionResult) -> None:
    print(f"{result.model_id}: {result.rate_mm_per_year:.3f} mm/year ({result.rate_mpy:.1f} mpy)")
    for name, value in result.components.items():
        print(f"  {name}: {value:.4g}")
    for warning in result.warnings:
        print(f"  warning: {warning}")


def _validate(as_markdown: bool) -> int:
    checks = validate()
    if as_markdown:
        print(markdown_report(checks), end="")
    else:
        for c in checks:
            print(
                f"{c.label}  {c.case.id}: {c.expectation.quantity} "
                f"printed {c.expectation.printed:.6g}, calculated {c.calculated:.6g} "
                f"({c.difference_text}) [{c.case.kind}]"
            )
        for model_id, status in coverage(checks).items():
            print(f"{model_id}: {status}")
    return 1 if any(c.passed is False for c in checks) else 0


def _run(args: argparse.Namespace) -> None:
    if args.command == "list":
        for model in list_models():
            print(f"{model.id}: {model.name}")
    elif args.command == "describe":
        print(json.dumps(get_model(args.model).describe(), indent=2, ensure_ascii=False))
    elif args.command == "run":
        result = predict(args.model, **_parse_inputs(args.inputs))
        if args.json:
            print(json.dumps(result.to_dict(), indent=2))
        else:
            _show(result)
    else:
        comparison = compare(**_parse_inputs(args.inputs))
        if args.json:
            results = {k: v.to_dict() for k, v in comparison.results.items()}
            print(json.dumps({"results": results, "skipped": comparison.skipped}, indent=2))
        else:
            for result in comparison.results.values():
                _show(result)
            for model_id, reason in comparison.skipped.items():
                print(f"{model_id}: skipped ({reason})")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pycorr", description="Predict corrosion rates.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="list models")
    describe = commands.add_parser("describe", help="show a model's inputs as JSON")
    describe.add_argument("model")
    run = commands.add_parser("run", help="run one model")
    run.add_argument("model")
    both = [run, commands.add_parser("compare", help="run every applicable model")]
    for command in both:
        command.add_argument("inputs", nargs="+", metavar="name=value")
        command.add_argument("--json", action="store_true")
    check = commands.add_parser("validate", help="compare models with published results")
    check.add_argument("--markdown", action="store_true", help="print the full report")
    args = parser.parse_args(argv)
    try:
        if args.command == "validate":
            return _validate(args.markdown)
        _run(args)
    except (InputError, UnknownModelError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    return 0
