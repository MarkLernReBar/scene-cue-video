"""Fail-closed resolver for contract-declared scene prop bindings.

Walks declared scene contracts against structured report data before rendering:
- Resolves ``$bind``, ``$each``, ``$repeat``, and ``$require`` markers.
- Walks only the declaration tree, never re-evaluating resolved report data.
- Derives whole-scene applicability from spoken narration keys before resolving
  props, then verifies every rendered key reaches a surviving scene and at least
  one scene survives for non-empty contracts.
- Collects every binding failure in one pass and raises ``SceneBindingError`` once.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .contracts import (
    ASSET_CARRIER_KEYS,
    ASSET_KINDS,
    BIND_KEY,
    EACH_KEY,
    FORMATS,
    MARKER_OPTIONS,
    MAX_DECLARATION_DEPTH,
    RELATIVE_ROOT,
    REPEAT_KEY,
    REPEAT_OPTIONS,
    REPEAT_ORDINAL_TOKEN,
    REPEAT_RANK_TOKEN,
    REPEAT_SOURCE_TOKEN,
    REQUIRE_KEY,
    REQUIRE_OPTIONS,
    narration_key_family,
)

#: Sentinel scene index for failures belonging to the scene list as a whole.
DECLARATION_SCENE_INDEX = -1
DECLARATION_CONTRACT_PATH = "scenes"
UNDECLARED_SCENES_CONTRACT_PATH = "scenes:undeclared"

REPEAT_OPTION_SET = frozenset(REPEAT_OPTIONS)
REQUIRE_OPTION_SET = frozenset(REQUIRE_OPTIONS)


class _Sentinel:
    __slots__ = ("_name",)

    def __init__(self, name: str) -> None:
        self._name = name

    def __repr__(self) -> str:
        return self._name


_MISS = _Sentinel("<miss>")
_ABSENT = _Sentinel("<absent>")
_FAILED = _Sentinel("<failed>")


@dataclass(frozen=True)
class SceneBindingFailure:
    """One binding or declaration failure pinpointing the exact contract path."""

    scene_index: int
    anchor: str
    prop_path: str
    binding_path: str
    detail: str

    @property
    def is_declaration_failure(self) -> bool:
        return self.scene_index == DECLARATION_SCENE_INDEX

    @property
    def contract_path(self) -> str:
        if self.is_declaration_failure:
            return DECLARATION_CONTRACT_PATH
        return f"scenes[{self.scene_index}].{self.prop_path}"

    def __str__(self) -> str:
        if self.is_declaration_failure:
            return (
                f"{DECLARATION_CONTRACT_PATH}: the declared scene list as a whole "
                f"- {self.detail}"
            )
        binding = f" binding path {self.binding_path!r}" if self.binding_path else ""
        return (
            f"{self.contract_path}: scene {self.scene_index} "
            f"(anchor {self.anchor!r}) prop path {self.prop_path}{binding} "
            f"- {self.detail}"
        )


@dataclass(frozen=True)
class DroppedScene:
    """Receipt recording a declared scene omitted because nothing narrates it."""

    scene_index: int
    anchor: str
    narration_keys: tuple[str, ...]
    reason: str

    def as_record(self) -> dict[str, Any]:
        return {
            "scene_index": self.scene_index,
            "anchor": self.anchor,
            "narration_keys": list(self.narration_keys),
            "reason": self.reason,
        }


@dataclass(frozen=True)
class SceneResolution:
    """Surviving resolved scenes and receipts for any scenes dropped by narration."""

    scenes: list[Any]
    dropped: tuple[DroppedScene, ...]


class SceneBindingError(Exception):
    """All binding failures collected from one contract resolution pass."""

    def __init__(
        self,
        failures: Iterable[SceneBindingFailure],
        *,
        dropped: Iterable[DroppedScene] = (),
    ) -> None:
        self.failures: tuple[SceneBindingFailure, ...] = tuple(failures)
        self.dropped: tuple[DroppedScene, ...] = tuple(dropped)
        count = len(self.failures)
        super().__init__(
            f"{count} scene prop binding failure(s):\n  "
            + "\n  ".join(str(failure) for failure in self.failures)
        )

    @property
    def errors(self) -> list[str]:
        return [str(failure) for failure in self.failures]


def _dollar_keys(mapping: Mapping[Any, Any]) -> list[str]:
    return sorted(str(key) for key in mapping if str(key).startswith("$"))


def contains_binding_marker(value: Any) -> bool:
    """Return True if any dict anywhere inside ``value`` still has a ``$``-prefixed key.

    Iterative rather than recursive so deep payloads never trigger RecursionError.
    """
    stack: list[Any] = [value]
    while stack:
        current = stack.pop()
        if isinstance(current, Mapping):
            if any(str(key).startswith("$") for key in current):
                return True
            stack.extend(current.values())
        elif isinstance(current, (list, tuple)):
            stack.extend(current)
    return False


def _thousands(value: float, places: int) -> str:
    text = f"{value:,.{places}f}"
    if places:
        text = text.rstrip("0").rstrip(".")
    return text


def format_bound_value(name: str, value: float) -> str:
    """Format one numeric scalar using the closed format vocabulary."""
    number = float(value)
    if name == "currency":
        rounded = round(number)
        if rounded < 0:
            return f"-${_thousands(abs(rounded), 0)}"
        return f"${_thousands(rounded, 0)}"
    if name == "integer":
        return _thousands(round(number), 0)
    if name == "number":
        return _thousands(number, 2)
    if name == "percent":
        return f"{_thousands(number * 100, 1)}%"
    if name == "percent_points":
        return f"{_thousands(number, 1)}%"
    raise ValueError(f"unknown format {name!r}")


def build_narration_owner_index(scenes: Sequence[Any]) -> dict[str, int]:
    """Map declared narration keys to owning scene indices (first owner wins)."""
    owners: dict[str, int] = {}
    for index, scene in enumerate(scenes):
        if not isinstance(scene, Mapping):
            continue
        keys = scene.get("narration_keys")
        if not isinstance(keys, (list, tuple)):
            continue
        for raw_key in keys:
            key = str(raw_key or "").strip()
            if not key or key in owners:
                continue
            owners[key] = index
    return owners


def resolve_owning_scene_index(
    owners: Mapping[str, int], segment_key: Any
) -> int | None:
    """Resolve one narration key to its owning scene index: exact match first, then family."""
    key = str(segment_key or "").strip()
    if not key:
        return None
    exact = owners.get(key)
    if exact is not None:
        return exact
    return owners.get(narration_key_family(key))


def _condition_is_spoken(condition: str, spoken_keys: frozenset[str]) -> bool:
    if condition in spoken_keys:
        return True
    family = narration_key_family(condition)
    return any(narration_key_family(key) == family for key in spoken_keys)


def _dropped_scene(index: int, scene: Mapping[Any, Any]) -> DroppedScene:
    keys = scene.get("narration_keys")
    if not isinstance(keys, (list, tuple)):
        keys = ()
    owned = tuple(str(key) for key in keys if str(key or "").strip())
    return DroppedScene(
        scene_index=index,
        anchor=str(scene.get("anchor") or ""),
        narration_keys=owned,
        reason="no spoken narration key resolves to this scene",
    )


class _Resolver:
    """Single resolution pass over a scene list, accumulating every binding failure."""

    def __init__(self, report_data: Any) -> None:
        self.root: Mapping[Any, Any] = report_data if isinstance(report_data, Mapping) else {}
        self.failures: list[SceneBindingFailure] = []
        self.dropped: list[DroppedScene] = []

    def _fail(
        self,
        index: int,
        scene: Mapping[Any, Any],
        prop_path: str,
        binding_path: str,
        detail: str,
    ) -> _Sentinel:
        self.failures.append(
            SceneBindingFailure(
                scene_index=index,
                anchor=str(scene.get("anchor") or "") if isinstance(scene, Mapping) else "",
                prop_path=prop_path,
                binding_path=binding_path,
                detail=detail,
            )
        )
        return _FAILED

    def _fail_declaration(self, detail: str) -> None:
        self.failures.append(
            SceneBindingFailure(
                scene_index=DECLARATION_SCENE_INDEX,
                anchor="",
                prop_path="",
                binding_path="",
                detail=detail,
            )
        )

    def resolve_scenes(
        self,
        scenes: Sequence[Any],
        spoken_keys: frozenset[str] | None,
        rendered_keys: Sequence[Any],
    ) -> list[Any]:
        owners = build_narration_owner_index(scenes)
        surviving: set[int] | None = None
        if spoken_keys is not None:
            surviving = {
                owner_idx
                for owner_idx in (
                    resolve_owning_scene_index(owners, key) for key in spoken_keys
                )
                if owner_idx is not None
            }

        resolved: list[Any] = []
        for index, scene in enumerate(scenes):
            if not isinstance(scene, Mapping):
                resolved.append(scene)
                continue
            if surviving is not None and index not in surviving:
                self.dropped.append(_dropped_scene(index, scene))
                continue

            if REQUIRE_KEY in scene:
                self._check_required_paths(scene[REQUIRE_KEY], index, scene, spoken_keys)

            row = dict(scene)
            row.pop(REQUIRE_KEY, None)
            if "props" in row:
                row["props"] = self._resolve_props(row["props"], index, row)
            resolved.append(row)

        if surviving is not None:
            self._check_rendered_keys_survive(scenes, owners, surviving, rendered_keys)
            self._check_the_floor(scenes, resolved)
        return resolved

    def _check_required_paths(
        self,
        required: Any,
        index: int,
        scene: Mapping[Any, Any],
        spoken_keys: frozenset[str] | None,
    ) -> None:
        if not isinstance(required, (list, tuple)):
            self._fail(
                index,
                scene,
                REQUIRE_KEY,
                "",
                "must be a list whose entries are report_data paths or conditional blocks "
                "naming 'paths' and 'when_spoken'.",
            )
            return

        for entry in required:
            if isinstance(entry, Mapping):
                unknown = sorted(set(entry) - REQUIRE_OPTION_SET)
                if unknown:
                    self._fail(
                        index,
                        scene,
                        REQUIRE_KEY,
                        "",
                        f"conditional entry declares unknown option(s) "
                        f"{', '.join(repr(name) for name in unknown)}; allowed options are "
                        f"{', '.join(REQUIRE_OPTIONS)}.",
                    )
                    continue
                condition = str(entry.get("when_spoken") or "").strip()
                if not condition:
                    self._fail(
                        index,
                        scene,
                        REQUIRE_KEY,
                        "",
                        "conditional entry needs a non-empty 'when_spoken' key.",
                    )
                    continue
                if spoken_keys is not None and not _condition_is_spoken(
                    condition, spoken_keys
                ):
                    continue
                paths = entry.get("paths")
            else:
                paths = [entry]

            if not isinstance(paths, (list, tuple)):
                self._fail(index, scene, REQUIRE_KEY, "", "'paths' must be a list.")
                continue

            for raw in paths:
                name = str(raw or "").strip()
                if not name:
                    self._fail(index, scene, REQUIRE_KEY, "", "declares an empty path.")
                    continue
                value = self._lookup(name, index, scene, REQUIRE_KEY, _MISS)
                if value is _MISS:
                    self._fail(
                        index,
                        scene,
                        REQUIRE_KEY,
                        name,
                        f"required path {name!r} did not resolve against report_data.",
                    )

    def _check_rendered_keys_survive(
        self,
        scenes: Sequence[Any],
        owners: Mapping[str, int],
        surviving: set[int],
        rendered_keys: Sequence[Any],
    ) -> None:
        anchors = {
            index: str(scene.get("anchor") or "")
            for index, scene in enumerate(scenes)
            if isinstance(scene, Mapping)
        }
        reasons: dict[str, str] = {}
        for raw_key in rendered_keys:
            key = str(raw_key or "").strip()
            if not key or key in reasons:
                continue
            owner_index = resolve_owning_scene_index(owners, key)
            if owner_index is None:
                reasons[key] = (
                    f"narration key {key!r} is owned by no declared scene; add it to "
                    "the owning scene's 'narration_keys'"
                )
            elif owner_index not in surviving:
                reasons[key] = (
                    f"narration key {key!r} resolves to scene {owner_index} "
                    f"(anchor {anchors.get(owner_index, '')!r}), which was dropped "
                    "because no spoken key matched it"
                )
        for key in sorted(reasons):
            self._fail_declaration(reasons[key])

    def _check_the_floor(self, scenes: Sequence[Any], resolved: Sequence[Any]) -> None:
        if not scenes or resolved:
            return
        anchors = ", ".join(repr(row.anchor) for row in self.dropped) or "none recorded"
        self._fail_declaration(
            f"all {len(scenes)} declared scenes were dropped because no spoken narration "
            f"key matched any of them (dropped anchors: {anchors})"
        )

    def _resolve_props(
        self, props: Any, index: int, scene: Mapping[Any, Any]
    ) -> Any:
        if not isinstance(props, Mapping):
            self._fail(
                index,
                scene,
                "props",
                "",
                f"'props' must be a plain object, got {type(props).__name__}",
            )
            return props
        if _dollar_keys(props):
            self._fail(
                index,
                scene,
                "props",
                "",
                "'props' must be a plain object, never a binding marker",
            )
            return props
        return self._resolve_mapping(props, index, scene, "props", _MISS, 1, False)

    def _resolve_mapping(
        self,
        mapping: Mapping[Any, Any],
        index: int,
        scene: Mapping[Any, Any],
        path: str,
        item: Any,
        depth: int,
        in_each: bool,
    ) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for key in mapping:
            name = str(key)
            resolved = self._resolve_value(
                mapping[key], index, scene, f"{path}.{name}", item, depth + 1, in_each
            )
            if resolved is _ABSENT or resolved is _FAILED:
                continue
            out[name] = resolved
        return out

    def _resolve_value(
        self,
        value: Any,
        index: int,
        scene: Mapping[Any, Any],
        path: str,
        item: Any,
        depth: int,
        in_each: bool,
    ) -> Any:
        if depth > MAX_DECLARATION_DEPTH:
            return self._fail(
                index,
                scene,
                path,
                "",
                f"declaration nests deeper than the {MAX_DECLARATION_DEPTH}-level cap",
            )
        if isinstance(value, Mapping):
            if _dollar_keys(value):
                return self._resolve_marker(
                    value, index, scene, path, item, depth, in_each
                )
            return self._resolve_mapping(value, index, scene, path, item, depth, in_each)
        if isinstance(value, (list, tuple)):
            out: list[Any] = []
            for position, element in enumerate(value):
                resolved = self._resolve_value(
                    element,
                    index,
                    scene,
                    f"{path}[{position}]",
                    item,
                    depth + 1,
                    in_each,
                )
                if resolved is _FAILED:
                    continue
                if resolved is _ABSENT:
                    self._fail(
                        index,
                        scene,
                        f"{path}[{position}]",
                        "",
                        "an optional binding at a list position has no key to omit; "
                        "declare optional markers as object values",
                    )
                    continue
                out.append(resolved)
            return out
        return value

    def _resolve_marker(
        self,
        marker: Mapping[Any, Any],
        index: int,
        scene: Mapping[Any, Any],
        path: str,
        item: Any,
        depth: int,
        in_each: bool,
    ) -> Any:
        dollar = _dollar_keys(marker)
        if len(dollar) != 1:
            return self._fail(
                index,
                scene,
                path,
                "",
                f"a binding marker must carry exactly one '$' key; found "
                f"{len(dollar)} ({', '.join(dollar)})",
            )
        name = dollar[0]
        if name not in MARKER_OPTIONS:
            return self._fail(
                index,
                scene,
                path,
                "",
                f"unknown binding marker {name!r}; allowed markers are "
                f"{BIND_KEY} and {EACH_KEY}",
            )
        allowed = MARKER_OPTIONS[name]
        unknown = sorted({str(key) for key in marker if str(key) != name} - allowed)
        if unknown:
            return self._fail(
                index,
                scene,
                path,
                "",
                f"binding marker {name!r} does not accept "
                f"{', '.join(repr(u) for u in unknown)}; allowed options are "
                f"{', '.join(sorted(allowed))}",
            )
        optional = marker.get("optional", False)
        if not isinstance(optional, bool):
            return self._fail(
                index,
                scene,
                path,
                "",
                f"'optional' must be a JSON boolean; got {type(optional).__name__}",
            )
        if name == BIND_KEY:
            return self._resolve_bind(marker, optional, index, scene, path, item)
        return self._resolve_each(
            marker, optional, index, scene, path, item, depth, in_each
        )

    def _resolve_bind(
        self,
        marker: Mapping[Any, Any],
        optional: bool,
        index: int,
        scene: Mapping[Any, Any],
        path: str,
        item: Any,
    ) -> Any:
        binding_path = marker[BIND_KEY]
        if not isinstance(binding_path, str) or not binding_path.strip():
            return self._fail(
                index, scene, path, "", f"'{BIND_KEY}' must be a non-empty path string"
            )
        value = self._lookup(binding_path, index, scene, path, item)
        if value is _FAILED:
            return _FAILED
        if value is _MISS:
            if optional:
                return _ABSENT
            return self._fail(
                index,
                scene,
                path,
                binding_path,
                "path did not resolve against report_data; declare 'optional': true "
                "if absence is legitimate",
            )
        if isinstance(value, (Mapping, list, tuple)):
            return self._fail(
                index,
                scene,
                path,
                binding_path,
                f"path resolved to a {type(value).__name__} and '{BIND_KEY}' binds a "
                f"scalar; use '{EACH_KEY}' to repeat a template over a list",
            )
        if "format" in marker:
            value = self._apply_format(
                marker["format"], value, index, scene, path, binding_path
            )
            if value is _FAILED:
                return _FAILED
        if "asset" not in marker:
            return value
        return self._wrap_asset(marker["asset"], value, index, scene, path, binding_path)

    def _wrap_asset(
        self,
        kind: Any,
        value: Any,
        index: int,
        scene: Mapping[Any, Any],
        path: str,
        binding_path: str,
    ) -> Any:
        if not isinstance(kind, str) or kind not in ASSET_KINDS:
            return self._fail(
                index,
                scene,
                path,
                binding_path,
                f"unknown asset kind {kind!r}; allowed values are "
                f"{', '.join(ASSET_KINDS)}",
            )
        src_key, kind_key = ASSET_CARRIER_KEYS
        return {src_key: value, kind_key: kind}

    def _apply_format(
        self,
        name: Any,
        value: Any,
        index: int,
        scene: Mapping[Any, Any],
        path: str,
        binding_path: str,
    ) -> Any:
        if not isinstance(name, str) or name not in FORMATS:
            return self._fail(
                index,
                scene,
                path,
                binding_path,
                f"unknown format {name!r}; allowed formats are {', '.join(FORMATS)}",
            )
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return self._fail(
                index,
                scene,
                path,
                binding_path,
                f"format {name!r} requires a number; path resolved to "
                f"{type(value).__name__}",
            )
        return format_bound_value(name, value)

    def _resolve_each(
        self,
        marker: Mapping[Any, Any],
        optional: bool,
        index: int,
        scene: Mapping[Any, Any],
        path: str,
        item: Any,
        depth: int,
        in_each: bool,
    ) -> Any:
        if in_each:
            return self._fail(
                index,
                scene,
                path,
                "",
                f"'{EACH_KEY}' may not nest inside another '{EACH_KEY}'",
            )
        binding_path = marker[EACH_KEY]
        if not isinstance(binding_path, str) or not binding_path.strip():
            return self._fail(
                index, scene, path, "", f"'{EACH_KEY}' must be a non-empty path string"
            )
        if "template" not in marker:
            return self._fail(
                index,
                scene,
                path,
                binding_path,
                f"'{EACH_KEY}' requires a 'template' object to render per element",
            )
        template = marker["template"]
        if not isinstance(template, Mapping) or _dollar_keys(template):
            return self._fail(
                index,
                scene,
                path,
                binding_path,
                "'template' must be a plain object, never a binding marker",
            )
        limit: int | None = None
        if "limit" in marker:
            raw_limit = marker["limit"]
            if isinstance(raw_limit, bool) or not isinstance(raw_limit, int) or raw_limit < 1:
                return self._fail(
                    index,
                    scene,
                    path,
                    binding_path,
                    f"'limit' must be a positive integer; got {raw_limit!r}",
                )
            limit = raw_limit

        value = self._lookup(binding_path, index, scene, path, item)
        if value is _FAILED:
            return _FAILED
        if value is _MISS:
            if optional:
                return _ABSENT
            return self._fail(
                index,
                scene,
                path,
                binding_path,
                "path did not resolve against report_data; declare 'optional': true "
                "if absence is legitimate",
            )
        if isinstance(value, (str, bytes, Mapping)) or not isinstance(value, (list, tuple)):
            return self._fail(
                index,
                scene,
                path,
                binding_path,
                f"'{EACH_KEY}' needs a list; path resolved to {type(value).__name__}",
            )
        if not value:
            return self._fail(
                index,
                scene,
                path,
                binding_path,
                "path resolved to an empty list, which is refused regardless of "
                "'optional' so an empty repeat cannot render a placeholder card",
            )
        elements = list(value)[:limit] if limit is not None else list(value)
        return [
            self._resolve_mapping(
                template, index, scene, f"{path}[{position}]", element, depth + 1, True
            )
            for position, element in enumerate(elements)
        ]

    def _lookup(
        self,
        binding_path: str,
        index: int,
        scene: Mapping[Any, Any],
        path: str,
        item: Any,
    ) -> Any:
        if "[" in binding_path or "]" in binding_path:
            return self._fail(
                index,
                scene,
                path,
                binding_path,
                "bracket syntax is not supported; index lists with dotted segments "
                "(for example 'accounts.0.name')",
            )
        segments = binding_path.split(".")
        if any(segment == "" for segment in segments):
            return self._fail(
                index,
                scene,
                path,
                binding_path,
                "path contains an empty segment (leading, trailing, or doubled dot)",
            )
        if RELATIVE_ROOT in segments[1:]:
            return self._fail(
                index,
                scene,
                path,
                binding_path,
                f"{RELATIVE_ROOT!r} is the relative root and may only be the first segment",
            )
        if segments[0] == RELATIVE_ROOT:
            if item is _MISS:
                return self._fail(
                    index,
                    scene,
                    path,
                    binding_path,
                    f"{RELATIVE_ROOT!r} is only defined inside an '{EACH_KEY}' template",
                )
            current: Any = item
            segments = segments[1:]
        else:
            current = self.root

        for segment in segments:
            if isinstance(current, Mapping):
                if segment not in current:
                    return _MISS
                current = current[segment]
                continue
            if isinstance(current, (list, tuple)):
                if segment.startswith("-"):
                    return self._fail(
                        index,
                        scene,
                        path,
                        binding_path,
                        f"negative list index {segment!r} is rejected",
                    )
                if not (segment.isascii() and segment.isdigit()):
                    return _MISS
                position = int(segment)
                if position >= len(current):
                    return _MISS
                current = current[position]
                continue
            return _MISS
        return current


def _repeat_source_list(report_data: Any, path: Any) -> list[Any] | None:
    if not isinstance(path, str) or not path.strip():
        return None
    current = report_data
    for segment in path.split("."):
        if not isinstance(current, Mapping):
            return None
        current = current.get(segment)
    return current if isinstance(current, list) else None


def _repeat_substitute(value: Any, source_index: int, ordinal: int) -> Any:
    if isinstance(value, str):
        return (
            value.replace(REPEAT_SOURCE_TOKEN, str(source_index))
            .replace(REPEAT_RANK_TOKEN, str(ordinal - 1))
            .replace(REPEAT_ORDINAL_TOKEN, str(ordinal))
        )
    if isinstance(value, Mapping):
        return {
            key: _repeat_substitute(item, source_index, ordinal)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_repeat_substitute(item, source_index, ordinal) for item in value]
    return value


def _repeat_failure(index: int, scene: Any, detail: str) -> SceneBindingFailure:
    return SceneBindingFailure(
        scene_index=index,
        anchor=str(scene.get("anchor") or "") if isinstance(scene, Mapping) else "",
        prop_path=REPEAT_KEY,
        binding_path="",
        detail=detail,
    )


def _expand_repeats(scenes: Sequence[Any], report_data: Any) -> list[Any]:
    expanded: list[Any] = []
    failures: list[SceneBindingFailure] = []

    for index, scene in enumerate(scenes):
        if not isinstance(scene, Mapping) or REPEAT_KEY not in scene:
            expanded.append(scene)
            continue

        spec = scene[REPEAT_KEY]
        if not isinstance(spec, Mapping):
            failures.append(
                _repeat_failure(
                    index, scene, f"{REPEAT_KEY} must be an object with option keys."
                )
            )
            continue
        unknown = sorted(set(spec) - REPEAT_OPTION_SET)
        if unknown:
            failures.append(
                _repeat_failure(
                    index,
                    scene,
                    f"{REPEAT_KEY} declares unknown option(s) "
                    f"{', '.join(repr(name) for name in unknown)}; allowed options are "
                    f"{', '.join(sorted(REPEAT_OPTION_SET))}.",
                )
            )
            continue

        source = _repeat_source_list(report_data, spec.get("path"))
        if source is None:
            failures.append(
                _repeat_failure(
                    index,
                    scene,
                    f"{REPEAT_KEY} names path {spec.get('path')!r}, which does not "
                    "resolve to a list in report_data.",
                )
            )
            continue

        order = spec.get("order", "desc")
        if order not in ("asc", "desc"):
            failures.append(
                _repeat_failure(index, scene, f"{REPEAT_KEY}.order must be 'asc' or 'desc'.")
            )
            continue

        positions = list(range(len(source)))
        sort_by = spec.get("sort_by")
        if sort_by is not None:
            if not isinstance(sort_by, str) or not sort_by.strip():
                failures.append(
                    _repeat_failure(
                        index, scene, f"{REPEAT_KEY}.sort_by must be a non-empty field name."
                    )
                )
                continue

            def _sort_key(
                position: int, _field: str = sort_by, _src: list[Any] = source
            ) -> float:
                element = _src[position]
                raw = element.get(_field) if isinstance(element, Mapping) else None
                try:
                    return float(raw)  # type: ignore[arg-type]
                except (TypeError, ValueError):
                    return 0.0

            positions.sort(key=_sort_key, reverse=(order == "desc"))

        limit = spec.get("limit")
        if limit is not None:
            if not isinstance(limit, int) or isinstance(limit, bool) or limit < 0:
                failures.append(
                    _repeat_failure(
                        index, scene, f"{REPEAT_KEY}.limit must be a non-negative integer."
                    )
                )
                continue
            positions = positions[:limit]

        first_keys = spec.get("first_narration_keys")
        if first_keys is not None and (
            not isinstance(first_keys, list)
            or not all(isinstance(entry, str) and entry.strip() for entry in first_keys)
        ):
            failures.append(
                _repeat_failure(
                    index,
                    scene,
                    f"{REPEAT_KEY}.first_narration_keys must be a list of non-empty "
                    "narration keys.",
                )
            )
            continue

        body = {key: value for key, value in scene.items() if key != REPEAT_KEY}
        for ordinal, source_index in enumerate(positions, start=1):
            row = _repeat_substitute(body, source_index, ordinal)
            if ordinal == 1 and first_keys:
                row["narration_keys"] = list(row.get("narration_keys") or []) + [
                    str(entry).strip() for entry in first_keys
                ]
            expanded.append(row)

    if failures:
        raise SceneBindingError(failures)
    return expanded


def _resolve(
    scenes: Any,
    report_data: Any,
    spoken_keys: frozenset[str] | None,
    rendered_keys: Sequence[Any],
) -> SceneResolution:
    if not scenes:
        return SceneResolution([], ())
    expanded = _expand_repeats(list(scenes), report_data)
    resolver = _Resolver(report_data)
    resolved = resolver.resolve_scenes(expanded, spoken_keys, rendered_keys)
    dropped = tuple(resolver.dropped)
    if resolver.failures:
        raise SceneBindingError(resolver.failures, dropped=dropped)
    return SceneResolution(resolved, dropped)


def resolve_scenes_for_render(
    scenes: Any,
    report_data: Any,
    *,
    spoken_keys: Iterable[Any],
    rendered_keys: Iterable[Any],
) -> SceneResolution:
    """Resolve a scene contract for one render, deriving whole-scene applicability.

    ``spoken_keys`` drives which scenes survive (from non-empty spoken narration
    segments). ``rendered_keys`` drives the precondition verifying every cue key
    the renderer will resolve reaches a surviving scene.
    """
    return _resolve(
        scenes,
        report_data,
        frozenset(str(key or "").strip() for key in spoken_keys if str(key or "").strip()),
        tuple(rendered_keys),
    )


def resolve_scene_props(scenes: Any, report_data: Any) -> list[Any]:
    """Resolve every declared binding in ``scenes`` against ``report_data``."""
    return _resolve(scenes, report_data, None, ()).scenes
