"""Command-line interface for validating scene contracts and compiling video render plans."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .contracts import ContractValidationError, validate_scene_contract
from .cue_aligner import (
    MIN_MATCHED_TOKEN_RATIO,
    CueAlignmentError,
    align_segments_report,
    compile_render_plan,
)
from .prop_binder import SceneBindingError
from .timestamps import characters_to_words, parse_asr_words


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _cmd_validate(args: argparse.Namespace) -> int:
    payload = _load_json(Path(args.contract))
    scenes = payload["scenes"] if isinstance(payload, dict) and "scenes" in payload else payload
    try:
        validated = validate_scene_contract(scenes)
    except ContractValidationError as exc:
        print(f"INVALID CONTRACT: {exc}", file=sys.stderr)
        return 1
    print(f"OK: validated {len(validated)} scene declaration(s).")
    return 0


def _cmd_align(args: argparse.Namespace) -> int:
    segments = _load_json(Path(args.segments))
    words_payload = _load_json(Path(args.words))
    words = parse_asr_words(words_payload)
    report = align_segments_report(
        segments, words, min_matched_ratio=args.min_ratio
    )
    print(json.dumps(report.to_dict(), indent=2))
    return 0 if report.accepted else 1


def _cmd_compile(args: argparse.Namespace) -> int:
    contract_payload = _load_json(Path(args.contract))
    scenes = (
        contract_payload["scenes"]
        if isinstance(contract_payload, dict) and "scenes" in contract_payload
        else contract_payload
    )
    report_data = _load_json(Path(args.report))
    segments = _load_json(Path(args.segments))
    words_payload = _load_json(Path(args.words))

    if isinstance(words_payload, dict) and "characters" in words_payload:
        words = characters_to_words(
            words_payload["characters"],
            words_payload["character_start_times_seconds"],
            words_payload["character_end_times_seconds"],
        )
    else:
        words = parse_asr_words(words_payload)

    try:
        plan = compile_render_plan(
            scenes,
            report_data,
            segments,
            words,
            min_matched_ratio=args.min_ratio,
        )
    except (ContractValidationError, CueAlignmentError, SceneBindingError) as exc:
        print(f"COMPILE BLOCKED: {exc}", file=sys.stderr)
        return 1

    output = json.dumps(plan.to_dict(), indent=2)
    if args.out:
        Path(args.out).write_text(output + "\n", encoding="utf-8")
    else:
        print(output)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="scene-cue-video",
        description="Fail-closed scene prop binder and whole-script TTS cue aligner.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_validate = sub.add_parser("validate", help="Validate a JSON scene contract.")
    p_validate.add_argument("contract", help="Path to scene contract JSON file.")
    p_validate.set_defaults(func=_cmd_validate)

    p_align = sub.add_parser("align", help="Align narration segments to timed words.")
    p_align.add_argument("--segments", required=True, help="Path to narration segments JSON.")
    p_align.add_argument("--words", required=True, help="Path to timed words JSON.")
    p_align.add_argument(
        "--min-ratio",
        type=float,
        default=MIN_MATCHED_TOKEN_RATIO,
        help="Minimum fraction of script tokens that must match.",
    )
    p_align.set_defaults(func=_cmd_align)

    p_compile = sub.add_parser(
        "compile",
        help="Validate contract, align cues, and bind verified scene props into a RenderPlan.",
    )
    p_compile.add_argument("--contract", required=True, help="Path to scene contract JSON.")
    p_compile.add_argument("--report", required=True, help="Path to structured report JSON.")
    p_compile.add_argument("--segments", required=True, help="Path to narration segments JSON.")
    p_compile.add_argument("--words", required=True, help="Path to timed words or char alignment JSON.")
    p_compile.add_argument(
        "--min-ratio",
        type=float,
        default=MIN_MATCHED_TOKEN_RATIO,
        help="Minimum fraction of script tokens that must match.",
    )
    p_compile.add_argument("--out", help="Optional output file path for the compiled JSON plan.")
    p_compile.set_defaults(func=_cmd_compile)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
