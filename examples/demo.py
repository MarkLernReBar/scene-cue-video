"""Offline end-to-end demo: 4-scene B2B SaaS QBR narrated report video compilation.

Demonstrates:
1. Character-level TTS timestamp parsing into word-level timestamps and quality scoring.
2. Whole-script cue alignment with delivery-tag stripping and proportional gap splitting.
3. Contract-declared scene binding ($bind, $each, $repeat, $require, closed formats,
   bundled asset wrappers) plus derived whole-scene drop receipts.
4. Mechanical refusal of drifted/missing report metrics, mismatched audio transcripts,
   and untrusted marker-shaped strings injected into report data.
"""

from __future__ import annotations

import copy
import time
from pathlib import Path
from typing import Any

from scene_cue_video import (
    SCENE_COLUMN_WIDTH,
    SCENE_KINDS,
    CueAlignmentError,
    SceneBindingError,
    build_script_text,
    characters_to_words,
    compile_render_plan,
    contains_binding_marker,
    extract_ts_scene_kinds,
    score_alignment_quality,
    verify_scene_kinds_parity,
)


def _synthesize_char_alignment(
    spoken_text: str, *, seconds_per_char: float = 0.052
) -> tuple[list[str], list[float], list[float]]:
    """Build deterministic synthetic character-level timestamps for offline testing."""
    characters: list[str] = []
    starts: list[float] = []
    ends: list[float] = []
    cursor = 0.0
    for ch in spoken_text:
        characters.append(ch)
        if ch == "\n":
            step = 0.18
        elif ch == " ":
            step = 0.04
        else:
            step = seconds_per_char
        starts.append(round(cursor, 4))
        cursor += step
        ends.append(round(cursor, 4))
    return characters, starts, ends


def build_qbr_fixture() -> tuple[list[dict[str, Any]], dict[str, Any], list[dict[str, str]]]:
    """Return a 4-scene B2B SaaS quarterly business review contract, report, and script."""
    scenes: list[dict[str, Any]] = [
        {
            "kind": "KpiOverview",
            "anchor": "executive-summary",
            "narration_keys": ["intro", "kpi_rollup"],
            "$require": ["metrics.annual_recurring_revenue", "metrics.net_dollar_retention"],
            "props": {
                "title": {"$bind": "account.name"},
                "quarter": {"$bind": "account.quarter"},
                "logo": {"$bind": "visuals.brand_mark", "asset": "bundled"},
                "cards": [
                    {
                        "label": "Annual Recurring Revenue",
                        "value": {"$bind": "metrics.annual_recurring_revenue", "format": "currency"},
                    },
                    {
                        "label": "Net Dollar Retention",
                        "value": {"$bind": "metrics.net_dollar_retention", "format": "percent"},
                    },
                    {
                        "label": "Active Seats",
                        "value": {"$bind": "metrics.active_seats", "format": "integer"},
                    },
                ],
                "executive_note": {"$bind": "account.executive_note", "optional": True},
            },
        },
        {
            "kind": "WorkflowSpotlight",
            "anchor": "workflow-{rank}",
            "narration_keys": ["workflow_{ordinal}"],
            "$repeat": {
                "path": "workflows",
                "sort_by": "hours_saved",
                "order": "desc",
                "limit": 2,
                "first_narration_keys": ["top_workflow_lead"],
            },
            "props": {
                "rank_label": "Workflow #{ordinal}",
                "name": {"$bind": "workflows.{index}.name"},
                "hours_saved": {"$bind": "workflows.{index}.hours_saved", "format": "integer"},
                "adoption_rate": {
                    "$bind": "workflows.{index}.adoption_points",
                    "format": "percent_points",
                },
            },
        },
        {
            "kind": "RoadmapChecklist",
            "anchor": "q4-roadmap",
            "narration_keys": ["roadmap"],
            "props": {
                "heading": "Next Quarter Priorities",
                "account_tier": {"$bind": "account.tier"},
                "items": {
                    "$each": "roadmap_items",
                    "limit": 3,
                    "template": {
                        "action": {"$bind": "@.title"},
                        "owner": {"$bind": "@.owner"},
                        "tier_context": {"$bind": "account.tier"},
                    },
                },
            },
        },
        {
            "kind": "RenewalOffer",
            "anchor": "renewal-offer",
            "narration_keys": ["renewal_offer"],
            "props": {
                "discount": {"$bind": "renewal.discount_rate", "format": "percent"},
            },
        },
    ]

    report_data: dict[str, Any] = {
        "account": {
            "name": "Helios Logistics",
            "quarter": "Q3 2026",
            "tier": "Enterprise",
        },
        "visuals": {
            "brand_mark": "brands/helios-mark.svg",
        },
        "metrics": {
            "annual_recurring_revenue": 482000,
            "net_dollar_retention": 1.184,
            "active_seats": 342,
        },
        "workflows": [
            {"name": "Invoice Reconciliation", "hours_saved": 410, "adoption_points": 76.5},
            {"name": "Customs Triage", "hours_saved": 920, "adoption_points": 91.2},
            {"name": "Carrier Onboarding", "hours_saved": 615, "adoption_points": 84.0},
        ],
        "roadmap_items": [
            {"title": "Enable automated customs exception routing", "owner": "Ops Team"},
            {"title": "Roll out SSO across regional hubs", "owner": "IT Security"},
            {"title": "Publish weekly SLA digest to directors", "owner": "Analytics"},
        ],
        # Intentionally no `renewal` block: the RenewalOffer scene is not spoken in this
        # QBR, so derived applicability drops it BEFORE resolving its required binding.
    }

    segments: list[dict[str, str]] = [
        {
            "key": "intro",
            "text": "[warm] Welcome to the Q3 2026 executive review for Helios Logistics.",
        },
        {
            "key": "kpi_rollup",
            "text": (
                "Annual recurring revenue reached 482 thousand dollars with 118.4 percent "
                "net dollar retention across 342 active seats."
            ),
        },
        {
            "key": "top_workflow_lead",
            "text": "[pause] Customs Triage led the quarter with 920 hours saved.",
        },
        {
            "key": "workflow_2",
            "text": "Carrier Onboarding ranked second with 615 hours saved at 84 percent adoption.",
        },
        {
            "key": "roadmap",
            "text": (
                "For next quarter we recommend enabling customs exception routing, "
                "rolling out regional SSO, and publishing the weekly SLA digest."
            ),
        },
    ]
    return scenes, report_data, segments


def main() -> int:
    scenes, report_data, segments = build_qbr_fixture()

    t0 = time.perf_counter()

    # 1. Simulate TTS character-level timestamps (with spoken numeric wording differing
    # slightly from script formatting, as real TTS/ASR transcripts do).
    spoken_transcript = (
        "Welcome to the Q3 2026 executive review for Helios Logistics.\n\n"
        "Annual recurring revenue reached four hundred eighty two thousand dollars "
        "with 118.4 percent net dollar retention across 342 active seats.\n\n"
        "Customs Triage led the quarter with 920 hours saved.\n\n"
        "Carrier Onboarding ranked second with 615 hours saved at 84 percent adoption.\n\n"
        "For next quarter we recommend enabling customs exception routing, "
        "rolling out regional SSO, and publishing the weekly SLA digest."
    )
    chars, starts, ends = _synthesize_char_alignment(spoken_transcript)
    timed_words = characters_to_words(chars, starts, ends)

    script_text = build_script_text(segments)
    quality = score_alignment_quality(len(script_text.split()), timed_words)

    # 2. Compile full render plan (validate -> align -> drop unused -> bind -> leak-check).
    plan = compile_render_plan(scenes, report_data, segments, timed_words)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    print("1. COMPILE 4-SCENE NARRATED REPORT VIDEO")
    print(f"   elapsed: {elapsed_ms:.2f} ms")
    print(
        f"   alignment: {plan.alignment.matched_tokens}/{plan.alignment.total_script_tokens} "
        f"tokens matched ({plan.alignment.match_ratio:.1%}), "
        f"quality={quality.score:.3f} ({quality.words_per_minute:.1f} wpm)"
    )
    print(
        f"   surviving scenes: {len(plan.scenes)} | dropped scenes: {len(plan.dropped_scenes)} | "
        f"unresolved '$' markers: {contains_binding_marker(plan.scenes)}"
    )
    for scene in plan.scenes:
        print(f"   - scene [{scene['anchor']}] ({scene['kind']}): keys={scene['narration_keys']}")
    for dropped in plan.dropped_scenes:
        print(f"   - dropped [{dropped.anchor}]: {dropped.reason}")

    print("\n2. ALIGNED SCENE CUES")
    for cue in plan.cues:
        print(
            f"   {cue.start_seconds:6.2f}s -> {cue.end_seconds:6.2f}s "
            f"({cue.duration_seconds:5.2f}s)  [{cue.anchor}]  {cue.key}"
        )

    print("\n3. VERIFIED BOUND PROPS (ZERO HALLUCINATED NUMBERS)")
    summary_props = plan.scenes[0]["props"]
    print(f"   logo carrier: {summary_props['logo']}")
    for card in summary_props["cards"]:
        print(f"   card: {card['label']} = {card['value']}")
    top_wf = plan.scenes[1]["props"]
    print(
        f"   rank-0 repeated scene: {top_wf['rank_label']} -> "
        f"{top_wf['name']} ({top_wf['hours_saved']} hrs, {top_wf['adoption_rate']})"
    )

    # 4. Prove mechanical refusal when a required metric drifts / disappears.
    print("\n4. REJECT DRIFTED / MISSING REPORT METRIC")
    drifted_report = copy.deepcopy(report_data)
    del drifted_report["metrics"]["net_dollar_retention"]
    try:
        compile_render_plan(scenes, drifted_report, segments, timed_words)
        raise AssertionError("Expected SceneBindingError on missing required metric")
    except SceneBindingError as exc:
        print(f"   blocked before render with {len(exc.failures)} failure(s):")
        for failure in exc.failures:
            print(f"   - {failure.contract_path} ({failure.binding_path}): {failure.detail}")

    # 5. Prove mechanical refusal when audio transcript does not match script.
    print("\n5. REJECT MISMATCHED AUDIO TRANSCRIPT")
    wrong_chars, wrong_starts, wrong_ends = _synthesize_char_alignment(
        "Unrelated weather forecast calling for light rain across coastal valleys."
    )
    wrong_words = characters_to_words(wrong_chars, wrong_starts, wrong_ends)
    try:
        compile_render_plan(scenes, report_data, segments, wrong_words)
        raise AssertionError("Expected CueAlignmentError on mismatched transcript")
    except CueAlignmentError as exc:
        print(f"   blocked before render: {exc}")

    # 6. Prove untrusted report data shaped like a binding marker is never executed.
    print("\n6. SECURITY INVARIANT: NEVER RE-EVALUATE REPORT DATA")
    injected_report = copy.deepcopy(report_data)
    injected_report["account"]["name"] = {"$bind": "metrics.annual_recurring_revenue"}
    try:
        compile_render_plan(scenes, injected_report, segments, timed_words)
        raise AssertionError("Expected SceneBindingError when report scalar is a marker dict")
    except SceneBindingError as exc:
        print(f"   blocked marker-shaped container in report data: {exc.failures[0].contract_path}")

    # 7. Prove cross-language SCENE_KINDS parity against TypeScript runtime.
    print("\n7. CROSS-LANGUAGE RUNTIME PARITY (PYTHON <-> TYPESCRIPT)")
    ts_runtime_path = (
        Path(__file__).resolve().parent.parent / "ts" / "src" / "sceneMeasurement.ts"
    )
    ts_kinds = extract_ts_scene_kinds(ts_runtime_path.read_text(encoding="utf-8"))
    verify_scene_kinds_parity(ts_kinds, expected=SCENE_KINDS)
    print(f"   SCENE_KINDS parity verified: {list(ts_kinds)} (width authority={SCENE_COLUMN_WIDTH}px)")

    print("\ndemo complete: validate -> parse timestamps -> align cues -> bind props -> leak guard")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
