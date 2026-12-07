"""Canonical scene contract schema, vocabulary constants, and write-path validation."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

#: Required top-level keys on every declared scene object.
SCENE_ENVELOPE_KEYS: tuple[str, ...] = ("kind", "anchor", "narration_keys", "props")

#: Canonical built-in scene kinds shared with the TypeScript measurement runtime.
SCENE_KINDS: tuple[str, ...] = (
    "title_card",
    "stat_grid",
    "comparison",
    "screenshot",
    "derivation",
    "cta",
)

#: Single-column layout geometry constants shared with the TypeScript scroll runtime.
SCENE_COLUMN_WIDTH = 1052
SCENE_VIEWPORT_HEIGHT = 860
SCENE_SCROLL_PADDING = 500
SCENE_REVEAL_PADDING = 60

#: Pattern matching the TypeScript ``export const SCENE_KINDS = [...] as const`` authority.
_TS_SCENE_KINDS_BLOCK_RE = re.compile(
    r"export\s+const\s+SCENE_KINDS\s*=\s*\[(?P<body>[^\]]*)\]\s*as\s+const\s*;",
    re.DOTALL,
)
_TS_STRING_LITERAL_RE = re.compile(r"""['"]([^'"]+)['"]""")

#: Scene-level markers that sit beside the required envelope keys.
REPEAT_KEY = "$repeat"
REQUIRE_KEY = "$require"
OPTIONAL_SCENE_KEYS: tuple[str, ...] = (REPEAT_KEY, REQUIRE_KEY)

#: Closed option vocabularies shared between contract validation and prop resolution.
REPEAT_OPTIONS: tuple[str, ...] = (
    "path",
    "sort_by",
    "order",
    "limit",
    "first_narration_keys",
)
REQUIRE_OPTIONS: tuple[str, ...] = ("paths", "when_spoken")

#: Substitution tokens expanded by ``$repeat``.
REPEAT_SOURCE_TOKEN = "{index}"
REPEAT_RANK_TOKEN = "{rank}"
REPEAT_ORDINAL_TOKEN = "{ordinal}"

#: Prop-level binding markers and relative root sigil.
BIND_KEY = "$bind"
EACH_KEY = "$each"
RELATIVE_ROOT = "@"

#: Per-marker closed option whitelists.
MARKER_OPTIONS: dict[str, frozenset[str]] = {
    BIND_KEY: frozenset({"optional", "format", "asset"}),
    EACH_KEY: frozenset({"template", "limit", "optional"}),
}

#: Closed format vocabulary (no format strings, no implicit locale rules).
FORMATS: tuple[str, ...] = (
    "currency",
    "number",
    "integer",
    "percent",
    "percent_points",
)

#: Closed asset-kind vocabulary and carrier keys for bundle-relative assets.
ASSET_KINDS: tuple[str, ...] = ("bundled",)
ASSET_CARRIER_KEYS: tuple[str, str] = ("src", "asset")

#: Maximum nesting depth for binding declarations.
MAX_DECLARATION_DEPTH = 12

#: ASCII-only trailing numeric suffix rule for narration-key family lookup.
_NARRATION_KEY_FAMILY_RE = re.compile(r"_[0-9]+$")
_REPEAT_TOKEN_SUFFIX_RE = re.compile(r"_(?:\{ordinal\}|\{rank\}|\{index\})$")


class ContractValidationError(ValueError):
    """Raised when a declared scene contract violates structural or ownership rules."""


@dataclass(frozen=True)
class NarrationSegment:
    """One logical narration beat in a report script."""

    key: str
    text: str

    def to_dict(self) -> dict[str, str]:
        return {"key": self.key, "text": self.text}


@dataclass(frozen=True)
class TimedWord:
    """One spoken word with acoustic or synthesis start and end timestamps in seconds."""

    word: str
    start: float
    end: float

    def to_dict(self) -> dict[str, Any]:
        return {"word": self.word, "start": self.start, "end": self.end}


@dataclass(frozen=True)
class AlignedCue:
    """One narration segment aligned to concrete audio timestamps and an optional scene anchor."""

    key: str
    text: str
    start_seconds: float
    end_seconds: float
    duration_seconds: float
    anchor: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "key": self.key,
            "text": self.text,
            "start_seconds": self.start_seconds,
            "end_seconds": self.end_seconds,
            "duration_seconds": self.duration_seconds,
        }
        if self.anchor is not None:
            payload["anchor"] = self.anchor
        return payload


@dataclass(frozen=True)
class AlignmentReport:
    """Result of aligning whole-script segments against timed words."""

    accepted: bool
    cues: tuple[AlignedCue, ...]
    matched_tokens: int
    total_script_tokens: int
    match_ratio: float
    min_matched_ratio: float
    rejection_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "accepted": self.accepted,
            "matched_tokens": self.matched_tokens,
            "total_script_tokens": self.total_script_tokens,
            "match_ratio": self.match_ratio,
            "min_matched_ratio": self.min_matched_ratio,
            "rejection_reason": self.rejection_reason,
            "cues": [cue.to_dict() for cue in self.cues],
        }


@dataclass(frozen=True)
class SceneContract:
    """Normalized, validated scene contract ready for deterministic binding."""

    contract_id: str
    version: str
    scenes: tuple[dict[str, Any], ...] = field(default_factory=tuple)

    @classmethod
    def from_scenes(
        cls,
        scenes: Sequence[Any],
        *,
        contract_id: str = "default",
        version: str = "1",
    ) -> SceneContract:
        normalized = validate_scene_contract(scenes)
        return cls(contract_id=contract_id, version=version, scenes=normalized)


def narration_key_family(key: str) -> str:
    """Collapse a numbered narration key onto its base family stem.

    Only ASCII digits after a trailing underscore are stripped so exact keys
    stay distinguishable and Unicode digits never diverge across runtimes.
    """
    return _NARRATION_KEY_FAMILY_RE.sub("", str(key))


def extract_ts_scene_kinds(ts_source: str) -> tuple[str, ...]:
    """Extract the literal ``SCENE_KINDS`` tuple from TypeScript runtime source.

    Reads ``export const SCENE_KINDS = [...] as const;`` so Python contract tests
    fail closed if the TypeScript renderer adds, renames, or reorders a scene kind.
    """
    match = _TS_SCENE_KINDS_BLOCK_RE.search(ts_source)
    if match is None:
        raise ContractValidationError(
            "Could not locate `export const SCENE_KINDS = [...] as const;` in TypeScript source."
        )
    kinds = tuple(_TS_STRING_LITERAL_RE.findall(match.group("body")))
    if not kinds:
        raise ContractValidationError("Extracted TypeScript SCENE_KINDS list is empty.")
    return kinds


def verify_scene_kinds_parity(
    other_kinds: Sequence[str],
    *,
    expected: Sequence[str] = SCENE_KINDS,
) -> tuple[str, ...]:
    """Assert exact set and order equality between two runtime ``SCENE_KINDS`` lists."""
    expected_tuple = tuple(expected)
    other_tuple = tuple(other_kinds)
    missing = [kind for kind in expected_tuple if kind not in other_tuple]
    extra = [kind for kind in other_tuple if kind not in expected_tuple]
    if missing or extra:
        parts: list[str] = []
        if missing:
            parts.append(f"missing={missing}")
        if extra:
            parts.append(f"extra={extra}")
        raise ContractValidationError(
            f"SCENE_KINDS cross-language drift detected ({', '.join(parts)})."
        )
    if other_tuple != expected_tuple:
        raise ContractValidationError(
            f"SCENE_KINDS order drift detected: expected {expected_tuple!r}, got {other_tuple!r}."
        )
    return other_tuple


def _condition_stem(key: str) -> str:
    stripped = _REPEAT_TOKEN_SUFFIX_RE.sub("", str(key))
    return narration_key_family(stripped)


def _scene_identifier(value: Any, *, path: str) -> str:
    if not isinstance(value, str):
        raise ContractValidationError(f"{path} must be a string.")
    text = value.strip()
    if not text:
        raise ContractValidationError(f"{path} cannot be empty.")
    return text


def _scene_json_value(value: Any, *, path: str) -> Any:
    """Rebuild nested scene values as plain JSON containers, rejecting lossy shapes."""
    if isinstance(value, Mapping):
        rebuilt: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise ContractValidationError(f"{path} keys must be strings.")
            rebuilt[key] = _scene_json_value(item, path=f"{path}.{key}")
        return rebuilt
    if isinstance(value, tuple):
        raise ContractValidationError(
            f"{path} must be declared as a list, not a tuple, so JSON round-trips stay exact."
        )
    if isinstance(value, (set, frozenset)):
        raise ContractValidationError(f"{path} must be an ordered list, not a set.")
    if isinstance(value, list):
        if not value:
            raise ContractValidationError(
                f"{path} must not be an empty list; omit the key instead."
            )
        if all(isinstance(item, (list, tuple)) and len(item) == 2 for item in value):
            raise ContractValidationError(
                f"{path} must not be a sequence of pairs; declare a list of objects "
                "with named keys instead."
            )
        return [
            _scene_json_value(item, path=f"{path}[{index}]")
            for index, item in enumerate(value)
        ]
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    raise ContractValidationError(
        f"{path} must be a string, number, boolean, null, list, or object; "
        f"got {type(value).__name__}."
    )


def validate_scene_contract(
    value: Any,
    *,
    allowed_kinds: Sequence[str] | None = None,
) -> tuple[dict[str, Any], ...]:
    """Validate a declared scene list and return deep-copied plain dicts.

    Enforces closed scene envelopes, unique anchors, unique narration-key
    ownership, closed option sets for ``$repeat`` and ``$require``, and
    reachable ``when_spoken`` conditions. When ``allowed_kinds`` is supplied,
    every scene's ``kind`` must appear in that closed runtime vocabulary.
    """
    if isinstance(value, (str, bytes, Mapping)) or not isinstance(value, (list, tuple)):
        raise ContractValidationError("Scene contract must be a list of scene objects.")

    allowed_kind_set = set(allowed_kinds) if allowed_kinds is not None else None

    scenes: list[dict[str, Any]] = []
    anchor_owner: dict[str, int] = {}
    narration_owner: dict[str, int] = {}
    allowed_scene_keys = set(SCENE_ENVELOPE_KEYS) | set(OPTIONAL_SCENE_KEYS)

    for index, scene in enumerate(value):
        path = f"scenes[{index}]"
        if not isinstance(scene, Mapping):
            raise ContractValidationError(
                f"{path} must be an object declaring {', '.join(SCENE_ENVELOPE_KEYS)}."
            )

        declared: set[str] = set()
        for key in scene:
            if not isinstance(key, str):
                raise ContractValidationError(f"{path} keys must be strings.")
            declared.add(key)

        missing = [key for key in SCENE_ENVELOPE_KEYS if key not in declared]
        if missing:
            raise ContractValidationError(
                f"{path} is missing required scene keys: {', '.join(missing)}."
            )

        unknown = sorted(declared - allowed_scene_keys)
        if unknown:
            raise ContractValidationError(
                f"{path} declares unknown scene keys: {', '.join(unknown)}. "
                f"Allowed keys are {', '.join(SCENE_ENVELOPE_KEYS)}, plus optional "
                f"{REPEAT_KEY} and {REQUIRE_KEY}."
            )

        repeat_first_keys: list[str] = []
        if REPEAT_KEY in scene:
            repeat = scene[REPEAT_KEY]
            if not isinstance(repeat, Mapping):
                raise ContractValidationError(
                    f"{path}.{REPEAT_KEY} must be an object with options from "
                    f"{', '.join(REPEAT_OPTIONS)}. Omit the key to declare no repeat."
                )
            repeat_unknown = sorted(set(repeat) - set(REPEAT_OPTIONS))
            if repeat_unknown:
                raise ContractValidationError(
                    f"{path}.{REPEAT_KEY} declares unknown option(s): "
                    f"{', '.join(repeat_unknown)}. Allowed options are "
                    f"{', '.join(REPEAT_OPTIONS)}."
                )
            repeat_path = repeat.get("path")
            if not isinstance(repeat_path, str) or not repeat_path.strip():
                raise ContractValidationError(
                    f"{path}.{REPEAT_KEY}.path must be a non-empty dotted path string."
                )
            if repeat.get("order", "desc") not in ("asc", "desc"):
                raise ContractValidationError(
                    f"{path}.{REPEAT_KEY}.order must be 'asc' or 'desc'."
                )
            repeat_limit = repeat.get("limit")
            if repeat_limit is not None and (
                not isinstance(repeat_limit, int)
                or isinstance(repeat_limit, bool)
                or repeat_limit < 0
            ):
                raise ContractValidationError(
                    f"{path}.{REPEAT_KEY}.limit must be a non-negative integer."
                )
            repeat_first = repeat.get("first_narration_keys")
            if repeat_first is not None:
                if not isinstance(repeat_first, list) or not all(
                    isinstance(entry, str) and entry.strip() for entry in repeat_first
                ):
                    raise ContractValidationError(
                        f"{path}.{REPEAT_KEY}.first_narration_keys must be a list of "
                        "non-empty narration keys."
                    )
                repeat_first_keys = [entry.strip() for entry in repeat_first]
            repeat_sort = repeat.get("sort_by")
            if repeat_sort is not None and (
                not isinstance(repeat_sort, str) or not repeat_sort.strip()
            ):
                raise ContractValidationError(
                    f"{path}.{REPEAT_KEY}.sort_by must be a non-empty field name."
                )

        kind = _scene_identifier(scene["kind"], path=f"{path}.kind")
        if allowed_kind_set is not None and kind not in allowed_kind_set:
            raise ContractValidationError(
                f"{path}.kind '{kind}' is not in allowed_kinds "
                f"({', '.join(allowed_kinds or ())})."
            )
        anchor = _scene_identifier(scene["anchor"], path=f"{path}.anchor")
        if anchor in anchor_owner:
            raise ContractValidationError(
                f"{path}.anchor '{anchor}' is already declared by "
                f"scenes[{anchor_owner[anchor]}]."
            )
        anchor_owner[anchor] = index

        raw_keys = scene["narration_keys"]
        if isinstance(raw_keys, tuple):
            raise ContractValidationError(
                f"{path}.narration_keys must be a list, not a tuple."
            )
        if not isinstance(raw_keys, list) or not raw_keys:
            raise ContractValidationError(
                f"{path}.narration_keys must be a non-empty list of narration keys."
            )

        narration_keys: list[str] = []
        for key_index, raw_key in enumerate(raw_keys):
            narration_key = _scene_identifier(
                raw_key, path=f"{path}.narration_keys[{key_index}]"
            )
            owner = narration_owner.get(narration_key)
            if owner == index:
                raise ContractValidationError(
                    f"{path}.narration_keys declares '{narration_key}' twice."
                )
            if owner is not None:
                raise ContractValidationError(
                    f"{path}.narration_keys declares '{narration_key}', which "
                    f"scenes[{owner}] already owns."
                )
            narration_owner[narration_key] = index
            narration_keys.append(narration_key)

        for first_key in repeat_first_keys:
            owner = narration_owner.get(first_key)
            if owner is not None and owner != index:
                raise ContractValidationError(
                    f"{path}.{REPEAT_KEY}.first_narration_keys declares '{first_key}', "
                    f"which scenes[{owner}] already owns."
                )
            narration_owner[first_key] = index

        props = scene["props"]
        if not isinstance(props, Mapping):
            raise ContractValidationError(
                f"{path}.props must be an object; use an empty object when no props exist."
            )

        row: dict[str, Any] = {
            "kind": kind,
            "anchor": anchor,
            "narration_keys": narration_keys,
            "props": _scene_json_value(props, path=f"{path}.props"),
        }

        if REPEAT_KEY in scene:
            row[REPEAT_KEY] = _scene_json_value(
                scene[REPEAT_KEY], path=f"{path}.{REPEAT_KEY}"
            )

        if REQUIRE_KEY in scene:
            required = scene[REQUIRE_KEY]
            if not isinstance(required, (list, tuple)) or not required:
                raise ContractValidationError(
                    f"{path}.{REQUIRE_KEY} must be a non-empty list of report paths or "
                    f"conditional blocks naming {', '.join(REQUIRE_OPTIONS)}."
                )
            owned_keys = narration_keys + repeat_first_keys
            for entry in required:
                if isinstance(entry, str):
                    if not entry.strip():
                        raise ContractValidationError(
                            f"{path}.{REQUIRE_KEY} declares an empty path."
                        )
                    continue
                if not isinstance(entry, Mapping) or set(entry) != set(REQUIRE_OPTIONS):
                    raise ContractValidationError(
                        f"{path}.{REQUIRE_KEY} conditional entries must name exactly "
                        f"{', '.join(REQUIRE_OPTIONS)}."
                    )
                condition = str(entry.get("when_spoken") or "").strip()
                if not condition:
                    raise ContractValidationError(
                        f"{path}.{REQUIRE_KEY}.when_spoken must be a non-empty narration key."
                    )
                conditional_paths = entry.get("paths")
                if not isinstance(conditional_paths, (list, tuple)) or not conditional_paths or not all(
                    isinstance(item, str) and item.strip() for item in conditional_paths
                ):
                    raise ContractValidationError(
                        f"{path}.{REQUIRE_KEY}.paths must be a non-empty list of path strings."
                    )
                if not any(
                    key == condition
                    or narration_key_family(key) == narration_key_family(condition)
                    or _condition_stem(key) == narration_key_family(condition)
                    for key in owned_keys
                ):
                    raise ContractValidationError(
                        f"{path}.{REQUIRE_KEY}.when_spoken names {condition!r}, which this "
                        f"scene does not own ({', '.join(owned_keys)})."
                    )
            row[REQUIRE_KEY] = _scene_json_value(
                list(required), path=f"{path}.{REQUIRE_KEY}"
            )

        scenes.append(row)

    return tuple(scenes)
