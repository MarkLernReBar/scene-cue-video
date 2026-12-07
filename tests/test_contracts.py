"""Behavioral tests for scene contract validation and normalization."""

from __future__ import annotations

import pytest

from scene_cue_video import (
    ContractValidationError,
    SceneContract,
    narration_key_family,
    validate_scene_contract,
)


def _valid_scene(**overrides: object) -> dict:
    base = {
        "kind": "KpiOverview",
        "anchor": "summary",
        "narration_keys": ["intro", "kpi_rollup"],
        "props": {"title": {"$bind": "account.name"}},
    }
    base.update(overrides)
    return base


def test_validate_scene_contract_accepts_empty_list_as_opt_out_default() -> None:
    assert validate_scene_contract([]) == ()


def test_validate_scene_contract_returns_deep_copies() -> None:
    original = [_valid_scene()]
    contract = SceneContract.from_scenes(original, contract_id="qbr", version="1")
    original[0]["props"]["title"]["$bind"] = "mutated.path"
    assert contract.scenes[0]["props"]["title"]["$bind"] == "account.name"


def test_narration_key_family_strips_ascii_digits_only() -> None:
    assert narration_key_family("recommendation_12") == "recommendation"
    assert narration_key_family("property_0") == "property"
    assert narration_key_family("intro") == "intro"
    # Unicode superscript digit must NOT be stripped so Python and JS runtimes agree.
    assert narration_key_family("metric_\u00b2") == "metric_\u00b2"


@pytest.mark.parametrize("bad_root", ["not-a-list", {"scenes": []}, 42])
def test_rejects_non_sequence_root(bad_root: object) -> None:
    with pytest.raises(ContractValidationError):
        validate_scene_contract(bad_root)


def test_rejects_missing_or_unknown_scene_keys() -> None:
    missing_props = {
        "kind": "KpiOverview",
        "anchor": "summary",
        "narration_keys": ["intro"],
    }
    with pytest.raises(ContractValidationError):
        validate_scene_contract([missing_props])

    with pytest.raises(ContractValidationError):
        validate_scene_contract([_valid_scene(extra_flag=True)])


def test_rejects_duplicate_anchors_and_duplicate_narration_keys() -> None:
    s1 = _valid_scene(anchor="hero", narration_keys=["intro"])
    s2 = _valid_scene(anchor="hero", narration_keys=["outro"])
    with pytest.raises(ContractValidationError):
        validate_scene_contract([s1, s2])

    s3 = _valid_scene(anchor="sec1", narration_keys=["shared_key"])
    s4 = _valid_scene(anchor="sec2", narration_keys=["shared_key"])
    with pytest.raises(ContractValidationError):
        validate_scene_contract([s3, s4])

    s5 = _valid_scene(anchor="sec1", narration_keys=["dup", "dup"])
    with pytest.raises(ContractValidationError):
        validate_scene_contract([s5])


def test_rejects_lossy_json_shapes_in_props() -> None:
    # Tuples inside props break JSON round-trip equality.
    with pytest.raises(ContractValidationError):
        validate_scene_contract([_valid_scene(props={"tags": ("a", "b")})])

    # Empty lists are rejected in declared props; omit the key instead.
    with pytest.raises(ContractValidationError):
        validate_scene_contract([_valid_scene(props={"items": []})])

    # Sequences of 2-element pairs are rejected so order cannot collapse to a dict.
    with pytest.raises(ContractValidationError):
        validate_scene_contract([_valid_scene(props={"pairs": [["k1", 1], ["k2", 2]]})])

    # Sets are unordered and rejected.
    with pytest.raises(ContractValidationError):
        validate_scene_contract([_valid_scene(props={"tags": {"a"}})])


def test_repeat_validation_enforces_closed_options_and_types() -> None:
    valid = _valid_scene(
        anchor="workflow-{rank}",
        narration_keys=["workflow_{ordinal}"],
        **{
            "$repeat": {
                "path": "workflows",
                "sort_by": "hours_saved",
                "order": "desc",
                "limit": 3,
                "first_narration_keys": ["lead_workflow"],
            }
        },
    )
    normalized = validate_scene_contract([valid])
    assert normalized[0]["$repeat"]["limit"] == 3

    # Null is not a spelling of absent.
    with pytest.raises(ContractValidationError):
        validate_scene_contract([_valid_scene(**{"$repeat": None})])

    # Unknown option is refused.
    with pytest.raises(ContractValidationError):
        validate_scene_contract(
            [_valid_scene(**{"$repeat": {"path": "workflows", "unknown_opt": 1}})]
        )

    # Boolean is not a valid limit.
    with pytest.raises(ContractValidationError):
        validate_scene_contract(
            [_valid_scene(**{"$repeat": {"path": "workflows", "limit": True}})]
        )

    # Order must be asc or desc.
    with pytest.raises(ContractValidationError):
        validate_scene_contract(
            [_valid_scene(**{"$repeat": {"path": "workflows", "order": "random"}})]
        )


def test_require_validation_blocks_unreachable_when_spoken_condition() -> None:
    # Stem condition matching owned narration key is accepted.
    valid = _valid_scene(
        narration_keys=["recommendation"],
        **{
            "$require": [
                "metrics.arr",
                {"paths": ["roadmap.items"], "when_spoken": "recommendation_1"},
            ]
        },
    )
    assert len(validate_scene_contract([valid])) == 1

    # Typo in when_spoken is refused at contract validation time rather than silently ignored.
    typo = _valid_scene(
        narration_keys=["recommendation"],
        **{
            "$require": [
                {"paths": ["roadmap.items"], "when_spoken": "recomendation"},
            ]
        },
    )
    with pytest.raises(ContractValidationError):
        validate_scene_contract([typo])

    # Unicode superscript does not match ASCII family stem.
    unicode_digit = _valid_scene(
        narration_keys=["recommendation"],
        **{
            "$require": [
                {"paths": ["roadmap.items"], "when_spoken": "recommendation_\u00b2"},
            ]
        },
    )
    with pytest.raises(ContractValidationError):
        validate_scene_contract([unicode_digit])
