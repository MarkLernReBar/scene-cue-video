"""Behavioral tests for fail-closed scene prop binding and derived scene applicability."""

from __future__ import annotations

import pytest

from scene_cue_video import (
    DECLARATION_CONTRACT_PATH,
    DECLARATION_SCENE_INDEX,
    MAX_DECLARATION_DEPTH,
    SceneBindingError,
    contains_binding_marker,
    format_bound_value,
    resolve_scene_props,
    resolve_scenes_for_render,
)


def test_format_bound_value_covers_closed_vocabulary() -> None:
    assert format_bound_value("currency", 482000) == "$482,000"
    assert format_bound_value("currency", -1250.4) == "-$1,250"
    assert format_bound_value("integer", 100) == "100"
    assert format_bound_value("integer", 0) == "0"
    assert format_bound_value("number", 1234.50) == "1,234.5"
    assert format_bound_value("number", 100.00) == "100"
    assert format_bound_value("percent", 0.119) == "11.9%"
    assert format_bound_value("percent_points", 11.9) == "11.9%"
    with pytest.raises(ValueError):
        format_bound_value("unknown_fmt", 1.0)


def test_bind_resolves_scalars_formats_and_bundled_asset_carrier() -> None:
    scenes = [
        {
            "kind": "Summary",
            "anchor": "summary",
            "narration_keys": ["intro"],
            "props": {
                "title": {"$bind": "account.name"},
                "arr": {"$bind": "metrics.arr", "format": "currency"},
                "logo": {"$bind": "visuals.logo", "asset": "bundled"},
                "missing_optional": {"$bind": "account.note", "optional": True},
                "present_null": {"$bind": "account.legacy_code"},
            },
        }
    ]
    report = {
        "account": {"name": "Helios", "legacy_code": None},
        "metrics": {"arr": 250000},
        "visuals": {"logo": "assets/helios.svg"},
    }
    resolved = resolve_scene_props(scenes, report)
    props = resolved[0]["props"]

    assert props["title"] == "Helios"
    assert props["arr"] == "$250,000"
    assert props["logo"] == {"src": "assets/helios.svg", "asset": "bundled"}
    # Absent optional binding omits the key rather than emitting null.
    assert "missing_optional" not in props
    # Genuine present null is preserved as a value.
    assert "present_null" in props and props["present_null"] is None
    assert not contains_binding_marker(resolved)


def test_required_missing_field_blocks_render_and_collects_all_failures() -> None:
    scenes = [
        {
            "kind": "Summary",
            "anchor": "summary",
            "narration_keys": ["intro"],
            "props": {
                "arr": {"$bind": "metrics.arr", "format": "currency"},
                "ndr": {"$bind": "metrics.ndr", "format": "percent"},
                "typo_opt": {"$bind": "metrics.seats", "optinal": True},
            },
        }
    ]
    with pytest.raises(SceneBindingError) as exc_info:
        resolve_scene_props(scenes, {"metrics": {"seats": 42}})

    failures = exc_info.value.failures
    assert len(failures) == 3
    paths = {f.contract_path for f in failures}
    assert paths == {
        "scenes[0].props.arr",
        "scenes[0].props.ndr",
        "scenes[0].props.typo_opt",
    }


def test_bind_rejects_containers_and_formatted_null_or_bool() -> None:
    scenes = [
        {
            "kind": "Card",
            "anchor": "card",
            "narration_keys": ["card"],
            "props": {
                "whole_obj": {"$bind": "metrics"},
                "formatted_null": {"$bind": "metrics.null_val", "format": "integer"},
                "formatted_bool": {"$bind": "metrics.flag", "format": "integer"},
            },
        }
    ]
    report = {"metrics": {"null_val": None, "flag": True}}
    with pytest.raises(SceneBindingError) as exc_info:
        resolve_scene_props(scenes, report)

    assert len(exc_info.value.failures) == 3


def test_each_resolves_relative_and_root_paths_without_shadowing() -> None:
    scenes = [
        {
            "kind": "List",
            "anchor": "items",
            "narration_keys": ["items"],
            "props": {
                "rows": {
                    "$each": "workflows",
                    "limit": 2,
                    "template": {
                        "item_name": {"$bind": "@.name"},
                        "account_name": {"$bind": "name"},
                    },
                },
                "tags": {
                    "$each": "tags",
                    "template": {"label": {"$bind": "@"}},
                },
            },
        }
    ]
    report = {
        "name": "Root Account",
        "workflows": [
            {"name": "Flow A"},
            {"name": "Flow B"},
            {"name": "Flow C"},
        ],
        "tags": ["enterprise", "logistics"],
    }
    resolved = resolve_scene_props(scenes, report)
    rows = resolved[0]["props"]["rows"]
    assert rows == [
        {"item_name": "Flow A", "account_name": "Root Account"},
        {"item_name": "Flow B", "account_name": "Root Account"},
    ]
    assert resolved[0]["props"]["tags"] == [
        {"label": "enterprise"},
        {"label": "logistics"},
    ]


def test_each_rejects_empty_list_even_when_optional_and_rejects_nesting() -> None:
    empty_optional = [
        {
            "kind": "List",
            "anchor": "items",
            "narration_keys": ["items"],
            "props": {
                "rows": {
                    "$each": "empty_list",
                    "optional": True,
                    "template": {"label": {"$bind": "@"}},
                }
            },
        }
    ]
    with pytest.raises(SceneBindingError):
        resolve_scene_props(empty_optional, {"empty_list": []})

    nested = [
        {
            "kind": "List",
            "anchor": "items",
            "narration_keys": ["items"],
            "props": {
                "outer": {
                    "$each": "groups",
                    "template": {
                        "inner": {
                            "$each": "groups",
                            "template": {"x": {"$bind": "@.name"}},
                        }
                    },
                }
            },
        }
    ]
    with pytest.raises(SceneBindingError):
        resolve_scene_props(nested, {"groups": [{"name": "G1"}]})


def test_repeat_sorts_limits_substitutes_tokens_and_attaches_first_keys() -> None:
    scenes = [
        {
            "kind": "Spotlight",
            "anchor": "wf-{rank}",
            "narration_keys": ["wf_{ordinal}"],
            "$repeat": {
                "path": "workflows",
                "sort_by": "impact",
                "order": "desc",
                "limit": 2,
                "first_narration_keys": ["top_wf"],
            },
            "props": {
                "title": "Top #{ordinal}",
                "name": {"$bind": "workflows.{index}.name"},
                "impact": {
                    "$bind": "workflows.{index}.impact",
                    "format": "integer",
                    "optional": True,
                },
            },
        }
    ]
    report = {
        "workflows": [
            {"name": "Low", "impact": -5},
            {"name": "MissingImpact"},  # Coerced to 0.0, ranks above -5
            {"name": "High", "impact": 120},
        ]
    }
    resolved = resolve_scene_props(scenes, report)
    assert len(resolved) == 2

    # Rank 0 (ordinal 1) is source index 2 ("High") and owns top_wf too.
    assert resolved[0]["anchor"] == "wf-0"
    assert resolved[0]["narration_keys"] == ["wf_1", "top_wf"]
    assert resolved[0]["props"] == {"title": "Top #1", "name": "High", "impact": "120"}

    # Rank 1 (ordinal 2) is source index 1 ("MissingImpact", sort key 0.0 > -5).
    assert resolved[1]["anchor"] == "wf-1"
    assert resolved[1]["narration_keys"] == ["wf_2"]
    assert resolved[1]["props"]["name"] == "MissingImpact"
    assert "impact" not in resolved[1]["props"]


def test_derived_scene_drop_runs_before_prop_binding_and_records_receipt() -> None:
    scenes = [
        {
            "kind": "Summary",
            "anchor": "summary",
            "narration_keys": ["intro"],
            "props": {"name": {"$bind": "account.name"}},
        },
        {
            "kind": "Renewal",
            "anchor": "renewal",
            "narration_keys": ["renewal_offer"],
            "$require": ["renewal.terms"],
            "props": {"discount": {"$bind": "renewal.discount", "format": "percent"}},
        },
    ]
    # `renewal` is missing from report_data, but `renewal_offer` is not spoken.
    resolution = resolve_scenes_for_render(
        scenes,
        {"account": {"name": "Helios"}},
        spoken_keys=["intro"],
        rendered_keys=["intro"],
    )
    assert len(resolution.scenes) == 1
    assert resolution.scenes[0]["anchor"] == "summary"
    assert len(resolution.dropped) == 1
    assert resolution.dropped[0].anchor == "renewal"
    assert resolution.dropped[0].narration_keys == ("renewal_offer",)


def test_render_guards_reject_unowned_keys_phantom_dropped_keys_and_all_dropped_floor() -> None:
    scenes = [
        {
            "kind": "Summary",
            "anchor": "summary",
            "narration_keys": ["intro"],
            "props": {"name": {"$bind": "account.name"}},
        },
        {
            "kind": "Details",
            "anchor": "details",
            "narration_keys": ["detail"],
            "props": {"text": {"$bind": "account.detail"}},
        },
    ]
    report = {"account": {"name": "Helios", "detail": "OK"}}

    # Unowned rendered key fails with whole-declaration failure.
    with pytest.raises(SceneBindingError) as exc_unowned:
        resolve_scenes_for_render(
            scenes, report, spoken_keys=["intro"], rendered_keys=["intro", "mystery_key"]
        )
    assert exc_unowned.value.failures[0].scene_index == DECLARATION_SCENE_INDEX
    assert exc_unowned.value.failures[0].contract_path == DECLARATION_CONTRACT_PATH

    # Key present in rendered_keys whose scene was dropped (not in spoken_keys) fails loudly.
    with pytest.raises(SceneBindingError) as exc_phantom:
        resolve_scenes_for_render(
            scenes, report, spoken_keys=["intro"], rendered_keys=["intro", "detail_1"]
        )
    assert exc_phantom.value.failures[0].is_declaration_failure

    # Non-empty contract where every scene drops fails the floor guard.
    with pytest.raises(SceneBindingError) as exc_floor:
        resolve_scenes_for_render(scenes, report, spoken_keys=[], rendered_keys=[])
    assert exc_floor.value.failures[0].is_declaration_failure
    assert len(exc_floor.value.dropped) == 2

    # Empty contract is allowed as a valid opt-out default.
    empty_res = resolve_scenes_for_render([], report, spoken_keys=[], rendered_keys=[])
    assert empty_res.scenes == []
    assert empty_res.dropped == ()


def test_require_conditional_when_spoken_uses_exact_then_family_and_strips_marker() -> None:
    scenes = [
        {
            "kind": "ActionPlan",
            "anchor": "actions",
            "narration_keys": ["intro", "recommendation"],
            "$require": [
                "account.name",
                {"paths": ["roadmap.items"], "when_spoken": "recommendation"},
            ],
            "props": {"name": {"$bind": "account.name"}},
        }
    ]

    # When recommendation is NOT spoken, missing roadmap.items does not fail.
    ok_res = resolve_scenes_for_render(
        scenes,
        {"account": {"name": "Helios"}},
        spoken_keys=["intro"],
        rendered_keys=["intro"],
    )
    assert "$require" not in ok_res.scenes[0]
    assert not contains_binding_marker(ok_res.scenes)

    # When recommendation_1 IS spoken (family match), missing roadmap.items fails loudly.
    with pytest.raises(SceneBindingError) as exc_info:
        resolve_scenes_for_render(
            scenes,
            {"account": {"name": "Helios"}},
            spoken_keys=["intro", "recommendation_1"],
            rendered_keys=["intro", "recommendation_1"],
        )
    assert exc_info.value.failures[0].binding_path == "roadmap.items"


def test_security_invariant_never_re_evaluates_report_data_and_checks_path_grammar() -> None:
    # A literal string "$bind" inside report_data is emitted as data, never executed.
    scenes = [
        {
            "kind": "Card",
            "anchor": "card",
            "narration_keys": ["card"],
            "props": {"text": {"$bind": "user_input"}},
        }
    ]
    resolved = resolve_scene_props(scenes, {"user_input": '{"$bind": "secrets.token"}'})
    assert resolved[0]["props"]["text"] == '{"$bind": "secrets.token"}'
    assert not contains_binding_marker(resolved)

    # A dict shaped like {"$bind": ...} in report_data is rejected as a container, never walked.
    with pytest.raises(SceneBindingError):
        resolve_scene_props(scenes, {"user_input": {"$bind": "secrets.token"}})

    # Path grammar rejects brackets, negative indices, empty segments, and @ outside $each.
    bad_paths = ["items[0].name", "items.-1.name", ".leading", "trailing.", "a..b", "@.x"]
    for bad_path in bad_paths:
        bad_scene = [
            {
                "kind": "Card",
                "anchor": "card",
                "narration_keys": ["card"],
                "props": {"x": {"$bind": bad_path, "optional": True}},
            }
        ]
        with pytest.raises(SceneBindingError):
            resolve_scene_props(bad_scene, {"items": [{"name": "ok"}]})

    # Dict key "0" stays reachable on a mapping while "0" indexes a list.
    container_scene = [
        {
            "kind": "Card",
            "anchor": "card",
            "narration_keys": ["card"],
            "props": {
                "from_dict": {"$bind": "by_key.0"},
                "from_list": {"$bind": "by_list.0"},
            },
        }
    ]
    container_res = resolve_scene_props(
        container_scene, {"by_key": {"0": "dict-zero"}, "by_list": ["list-zero"]}
    )
    assert container_res[0]["props"] == {
        "from_dict": "dict-zero",
        "from_list": "list-zero",
    }


def test_depth_cap_and_leak_detector() -> None:
    # Build a declaration nested deeper than MAX_DECLARATION_DEPTH.
    node: object = {"$bind": "account.name"}
    for _ in range(MAX_DECLARATION_DEPTH + 2):
        node = {"nested": node}
    deep_scene = [
        {
            "kind": "Deep",
            "anchor": "deep",
            "narration_keys": ["deep"],
            "props": {"root": node},
        }
    ]
    with pytest.raises(SceneBindingError):
        resolve_scene_props(deep_scene, {"account": {"name": "Helios"}})

    assert contains_binding_marker({"a": [{"b": {"$bind": "x"}}]})
    assert not contains_binding_marker({"a": [{"b": {"src": "x", "asset": "bundled"}}]})
