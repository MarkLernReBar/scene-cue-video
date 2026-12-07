"""Whole-script timed transcript-to-section cue alignment and render-plan compilation.

Aligns ordered narration segments against a timed word stream using global
sequence matching (``difflib.SequenceMatcher`` with ``autojunk=False``):
- Strips non-spoken delivery tags (``[pause]``, ``[warm]``) before matching.
- Rejects mismatched or truncated transcripts below ``MIN_MATCHED_TOKEN_RATIO``.
- Splits contested spoken gaps proportionally to unmatched script tails/heads,
  leaves unclaimed pauses unassigned, and interpolates unmatched segments
  cleanly between their neighbors.
- Compiles validated scene contracts, bound props, and aligned cues into a
  single fail-closed ``RenderPlan``.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, NamedTuple

from .contracts import (
    AlignedCue,
    AlignmentReport,
    NarrationSegment,
    TimedWord,
    validate_scene_contract,
)
from .prop_binder import (
    DroppedScene,
    SceneBindingError,
    SceneBindingFailure,
    build_narration_owner_index,
    contains_binding_marker,
    resolve_owning_scene_index,
    resolve_scenes_for_render,
)

#: Minimum share of script tokens that must match the spoken word stream.
MIN_MATCHED_TOKEN_RATIO = 0.5

_DELIVERY_TAG = re.compile(r"\[[^\[\]]*\]")
_NON_WORD = re.compile(r"[^\w]")


class CueAlignmentError(ValueError):
    """Raised when timed words cannot be aligned to the narration script."""

    def __init__(self, report: AlignmentReport) -> None:
        self.report = report
        super().__init__(
            report.rejection_reason
            or (
                f"Cue alignment rejected: {report.matched_tokens}/{report.total_script_tokens} "
                f"tokens matched ({report.match_ratio:.2%} < {report.min_matched_ratio:.2%})."
            )
        )


@dataclass(frozen=True)
class RenderPlan:
    """Verified, replayable render payload binding resolved scenes to timed cues."""

    scenes: tuple[dict[str, Any], ...]
    cues: tuple[AlignedCue, ...]
    dropped_scenes: tuple[DroppedScene, ...]
    alignment: AlignmentReport

    @property
    def total_duration_seconds(self) -> float:
        if not self.cues:
            return 0.0
        return round(max(cue.end_seconds for cue in self.cues), 4)

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_duration_seconds": self.total_duration_seconds,
            "alignment": self.alignment.to_dict(),
            "scenes": list(self.scenes),
            "cues": [cue.to_dict() for cue in self.cues],
            "dropped_scenes": [scene.as_record() for scene in self.dropped_scenes],
        }


def strip_delivery_tags(text: str) -> str:
    """Return spoken text with bracketed delivery tags removed and whitespace collapsed."""
    return " ".join(_DELIVERY_TAG.sub(" ", str(text or "")).split())


def _normalize(token: str) -> str:
    return _NON_WORD.sub("", str(token or "").lower())


def _coerce_segments(
    segments: Sequence[NarrationSegment | Mapping[str, Any]],
) -> list[NarrationSegment]:
    cleaned: list[NarrationSegment] = []
    for index, segment in enumerate(segments or ()):
        if isinstance(segment, NarrationSegment):
            cleaned.append(segment)
        elif isinstance(segment, Mapping):
            key = str(segment.get("key") or f"segment_{index}")
            text = str(segment.get("text") or "").strip()
            cleaned.append(NarrationSegment(key=key, text=text))
    return cleaned


def _timed_words(words: Sequence[TimedWord | Mapping[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in words or ():
        if isinstance(item, TimedWord):
            token = _normalize(item.word)
            if token:
                out.append(
                    {"token": token, "start": float(item.start), "end": max(item.start, item.end)}
                )
            continue
        if not isinstance(item, Mapping):
            continue
        token = _normalize(str(item.get("word", "")))
        if not token:
            continue
        try:
            start = float(item["start"])
            end = float(item["end"])
        except (KeyError, TypeError, ValueError):
            continue
        out.append({"token": token, "start": start, "end": max(start, end)})
    return out


def _script_tokens(segments: Sequence[NarrationSegment]) -> tuple[list[str], list[int]]:
    tokens: list[str] = []
    owners: list[int] = []
    for index, segment in enumerate(segments):
        for raw in strip_delivery_tags(segment.text).split():
            token = _normalize(raw)
            if token:
                tokens.append(token)
                owners.append(index)
    return tokens, owners


def _token_map(script: list[str], spoken: list[str]) -> dict[int, int]:
    matcher = difflib.SequenceMatcher(a=script, b=spoken, autojunk=False)
    mapping: dict[int, int] = {}
    for block in matcher.get_matching_blocks():
        for offset in range(block.size):
            mapping[block.a + offset] = block.b + offset
    return mapping


class _Span(NamedTuple):
    first: int
    last: int
    head: int
    tail: int


def _matched_spans(
    owners: list[int], mapping: dict[int, int], segment_count: int
) -> list[_Span | None]:
    spans: list[_Span | None] = []
    for index in range(segment_count):
        positions = [pos for pos, owner in enumerate(owners) if owner == index]
        matched = [pos for pos in positions if pos in mapping]
        if not matched:
            spans.append(None)
            continue
        spans.append(
            _Span(
                first=mapping[matched[0]],
                last=mapping[matched[-1]],
                head=positions.index(matched[0]),
                tail=len(positions) - 1 - positions.index(matched[-1]),
            )
        )
    return spans


def _assign_gaps(
    spans: list[_Span | None], spoken_count: int
) -> list[list[int] | None]:
    bounds: list[list[int] | None] = [
        [span.first, span.last] if span else None for span in spans
    ]
    present = [i for i, span in enumerate(spans) if span is not None]
    if not present:
        return bounds

    for left, right in zip(present, present[1:]):
        if right - left > 1:
            continue
        left_span = spans[left]
        right_span = spans[right]
        assert left_span is not None and right_span is not None
        gap_start = left_span.last + 1
        gap_end = right_span.first - 1
        size = gap_end - gap_start + 1
        claimed = left_span.tail + right_span.head
        if size <= 0 or claimed == 0:
            continue
        to_left = round(size * left_span.tail / claimed)
        left_bounds = bounds[left]
        right_bounds = bounds[right]
        assert left_bounds is not None and right_bounds is not None
        if to_left:
            left_bounds[1] = gap_start + to_left - 1
        if to_left < size:
            right_bounds[0] = gap_start + to_left

    first_idx, last_idx = present[0], present[-1]
    first_span = spans[first_idx]
    last_span = spans[last_idx]
    first_bounds = bounds[first_idx]
    last_bounds = bounds[last_idx]
    if first_span is not None and first_bounds is not None and first_span.head and first_idx == 0:
        first_bounds[0] = 0
    if (
        last_span is not None
        and last_bounds is not None
        and last_span.tail
        and last_idx == len(spans) - 1
    ):
        last_bounds[1] = spoken_count - 1
    return bounds


def _segment_seconds(
    index: int,
    bounds: list[list[int] | None],
    timed: list[dict[str, Any]],
) -> tuple[float, float]:
    own = bounds[index]
    if own is not None:
        return float(timed[own[0]]["start"]), float(timed[own[1]]["end"])
    before = next((b for b in reversed(bounds[:index]) if b is not None), None)
    after = next((b for b in bounds[index + 1 :] if b is not None), None)
    start = float(timed[before[1]]["end"]) if before is not None else float(timed[0]["start"])
    end = float(timed[after[0]]["start"]) if after is not None else float(timed[-1]["end"])
    return start, max(start, end)


def align_segments_report(
    segments: Sequence[NarrationSegment | Mapping[str, Any]],
    words: Sequence[TimedWord | Mapping[str, Any]],
    *,
    min_matched_ratio: float = MIN_MATCHED_TOKEN_RATIO,
) -> AlignmentReport:
    """Align narration segments to timed words and return a full diagnostic report."""
    cleaned = _coerce_segments(segments)
    timed = _timed_words(words)
    if not cleaned:
        return AlignmentReport(
            accepted=False,
            cues=(),
            matched_tokens=0,
            total_script_tokens=0,
            match_ratio=0.0,
            min_matched_ratio=min_matched_ratio,
            rejection_reason="no narration segments supplied",
        )
    if not timed:
        return AlignmentReport(
            accepted=False,
            cues=(),
            matched_tokens=0,
            total_script_tokens=0,
            match_ratio=0.0,
            min_matched_ratio=min_matched_ratio,
            rejection_reason="no usable timed words supplied",
        )

    script, owners = _script_tokens(cleaned)
    if not script:
        return AlignmentReport(
            accepted=False,
            cues=(),
            matched_tokens=0,
            total_script_tokens=0,
            match_ratio=0.0,
            min_matched_ratio=min_matched_ratio,
            rejection_reason="narration segments contain no spoken tokens",
        )

    mapping = _token_map(script, [w["token"] for w in timed])
    ratio = len(mapping) / len(script)
    if ratio < min_matched_ratio:
        return AlignmentReport(
            accepted=False,
            cues=(),
            matched_tokens=len(mapping),
            total_script_tokens=len(script),
            match_ratio=round(ratio, 4),
            min_matched_ratio=min_matched_ratio,
            rejection_reason=(
                f"word alignment rejected: {len(mapping)} of {len(script)} script tokens "
                f"matched ({ratio:.2%} < {min_matched_ratio:.2%})"
            ),
        )

    bounds = _assign_gaps(_matched_spans(owners, mapping, len(cleaned)), len(timed))
    cues: list[AlignedCue] = []
    for index, segment in enumerate(cleaned):
        start, end = _segment_seconds(index, bounds, timed)
        cues.append(
            AlignedCue(
                key=segment.key,
                text=segment.text,
                start_seconds=round(start, 4),
                end_seconds=round(end, 4),
                duration_seconds=round(max(0.0, end - start), 4),
            )
        )

    return AlignmentReport(
        accepted=True,
        cues=tuple(cues),
        matched_tokens=len(mapping),
        total_script_tokens=len(script),
        match_ratio=round(ratio, 4),
        min_matched_ratio=min_matched_ratio,
    )


def align_segments_to_words(
    segments: Sequence[NarrationSegment | Mapping[str, Any]],
    words: Sequence[TimedWord | Mapping[str, Any]],
    *,
    min_matched_ratio: float = MIN_MATCHED_TOKEN_RATIO,
) -> list[AlignedCue]:
    """Attach start/end timestamps to each narration segment, or return ``[]`` on mismatch."""
    report = align_segments_report(
        segments, words, min_matched_ratio=min_matched_ratio
    )
    if not report.accepted:
        return []
    return list(report.cues)


def compile_render_plan(
    scenes: Sequence[Any],
    report_data: Mapping[str, Any],
    segments: Sequence[NarrationSegment | Mapping[str, Any]],
    words: Sequence[TimedWord | Mapping[str, Any]],
    *,
    min_matched_ratio: float = MIN_MATCHED_TOKEN_RATIO,
) -> RenderPlan:
    """Validate contract, align narration cues, resolve scene props, and bind cues to anchors.

    Fail-closed at every stage:
    1. Contract validation raises ``ContractValidationError``.
    2. Word-to-segment mismatch raises ``CueAlignmentError``.
    3. Missing data bindings, unowned narration keys, or all-dropped scenes
       raise ``SceneBindingError``.
    4. Any surviving ``$``-key marker raises ``SceneBindingError``.
    """
    validated_scenes = validate_scene_contract(scenes)
    coerced_segments = _coerce_segments(segments)

    alignment = align_segments_report(
        coerced_segments, words, min_matched_ratio=min_matched_ratio
    )
    if not alignment.accepted:
        raise CueAlignmentError(alignment)

    spoken_keys = [
        segment.key
        for segment in coerced_segments
        if strip_delivery_tags(segment.text)
    ]
    rendered_keys = [cue.key for cue in alignment.cues]

    resolution = resolve_scenes_for_render(
        validated_scenes,
        report_data,
        spoken_keys=spoken_keys,
        rendered_keys=rendered_keys,
    )

    if contains_binding_marker(resolution.scenes):
        raise SceneBindingError(
            [
                SceneBindingFailure(
                    scene_index=-1,
                    anchor="",
                    prop_path="",
                    binding_path="",
                    detail="resolved scene payload still contains an unresolved '$' marker",
                )
            ],
            dropped=resolution.dropped,
        )

    owners = build_narration_owner_index(resolution.scenes)
    anchored_cues: list[AlignedCue] = []
    for cue in alignment.cues:
        owner_idx = resolve_owning_scene_index(owners, cue.key)
        anchor = (
            str(resolution.scenes[owner_idx].get("anchor") or "")
            if owner_idx is not None
            else None
        )
        anchored_cues.append(
            AlignedCue(
                key=cue.key,
                text=cue.text,
                start_seconds=cue.start_seconds,
                end_seconds=cue.end_seconds,
                duration_seconds=cue.duration_seconds,
                anchor=anchor,
            )
        )

    return RenderPlan(
        scenes=tuple(resolution.scenes),
        cues=tuple(anchored_cues),
        dropped_scenes=resolution.dropped,
        alignment=alignment,
    )
