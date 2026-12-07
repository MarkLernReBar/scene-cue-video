"""Cross-language parity tests between Python contracts and the TypeScript runtime."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from scene_cue_video import (
    SCENE_COLUMN_WIDTH,
    SCENE_KINDS,
    SCENE_REVEAL_PADDING,
    SCENE_SCROLL_PADDING,
    SCENE_VIEWPORT_HEIGHT,
    ContractValidationError,
    extract_ts_scene_kinds,
    validate_scene_contract,
    verify_scene_kinds_parity,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
TS_MEASUREMENT_PATH = REPO_ROOT / "ts" / "src" / "sceneMeasurement.ts"


def test_python_and_typescript_scene_kinds_are_identical() -> None:
    ts_source = TS_MEASUREMENT_PATH.read_text(encoding="utf-8")
    ts_kinds = extract_ts_scene_kinds(ts_source)
    assert verify_scene_kinds_parity(ts_kinds, expected=SCENE_KINDS) == SCENE_KINDS


def test_python_and_typescript_layout_constants_match() -> None:
    ts_source = TS_MEASUREMENT_PATH.read_text(encoding="utf-8")
    expected_constants = {
        "SCENE_COLUMN_WIDTH": SCENE_COLUMN_WIDTH,
        "SCENE_VIEWPORT_HEIGHT": SCENE_VIEWPORT_HEIGHT,
        "SCENE_SCROLL_PADDING": SCENE_SCROLL_PADDING,
        "SCENE_REVEAL_PADDING": SCENE_REVEAL_PADDING,
    }
    for name, expected_value in expected_constants.items():
        match = re.search(rf"export\s+const\s+{name}\s*=\s*(\d+)\s*;", ts_source)
        assert match is not None, f"Missing {name} export in {TS_MEASUREMENT_PATH}"
        assert int(match.group(1)) == expected_value


def test_extract_and_verify_scene_kinds_fail_closed_on_drift() -> None:
    with pytest.raises(ContractValidationError, match="Could not locate"):
        extract_ts_scene_kinds("export const OTHER = ['a'] as const;")

    with pytest.raises(ContractValidationError, match="missing="):
        verify_scene_kinds_parity(SCENE_KINDS[:-1])

    with pytest.raises(ContractValidationError, match="extra="):
        verify_scene_kinds_parity((*SCENE_KINDS, "unregistered"))

    with pytest.raises(ContractValidationError, match="order drift"):
        verify_scene_kinds_parity(tuple(reversed(SCENE_KINDS)))


def test_validate_scene_contract_supports_closed_allowed_kinds() -> None:
    valid_scene = {
        "kind": "stat_grid",
        "anchor": "kpis",
        "narration_keys": ["kpi_summary"],
        "props": {"title": {"$bind": "account.name"}},
    }
    normalized = validate_scene_contract([valid_scene], allowed_kinds=SCENE_KINDS)
    assert normalized[0]["kind"] == "stat_grid"

    bad_scene = {**valid_scene, "kind": "mystery_card"}
    with pytest.raises(ContractValidationError, match="not in allowed_kinds"):
        validate_scene_contract([bad_scene], allowed_kinds=SCENE_KINDS)
