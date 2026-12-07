"""Pure-Python TTS character-to-word timestamp parsing and alignment quality scoring."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .contracts import NarrationSegment, TimedWord


@dataclass(frozen=True)
class AlignmentQuality:
    """Quality diagnostics for a timed word sequence."""

    score: float
    coverage: float
    pace: float
    smooth: float
    words_per_minute: float
    monotonic_breaks: int
    large_gaps: int

    def to_dict(self) -> dict[str, float | int]:
        return {
            "score": self.score,
            "coverage": self.coverage,
            "pace": self.pace,
            "smooth": self.smooth,
            "words_per_minute": self.words_per_minute,
            "monotonic_breaks": self.monotonic_breaks,
            "large_gaps": self.large_gaps,
        }


def characters_to_words(
    characters: Sequence[str],
    start_times: Sequence[float],
    end_times: Sequence[float],
) -> list[TimedWord]:
    """Convert character-level TTS alignment arrays into word-level ``TimedWord`` entries.

    Treats any whitespace character (space, newline, tab) as a word boundary and
    clamps each word's end timestamp so ``end >= start``.
    """
    if not characters or not start_times or not end_times:
        return []
    count = min(len(characters), len(start_times), len(end_times))
    if count == 0:
        return []

    words: list[TimedWord] = []
    current_word = ""
    word_start: float | None = None

    for idx in range(count):
        char = str(characters[idx])
        if char.isspace():
            if current_word and word_start is not None:
                raw_end = float(end_times[idx - 1]) if idx > 0 else float(start_times[idx])
                words.append(
                    TimedWord(
                        word=current_word,
                        start=round(word_start, 4),
                        end=round(max(word_start, raw_end), 4),
                    )
                )
            current_word = ""
            word_start = None
        else:
            if word_start is None:
                word_start = float(start_times[idx])
            current_word += char

    if current_word and word_start is not None:
        raw_end = float(end_times[count - 1])
        words.append(
            TimedWord(
                word=current_word,
                start=round(word_start, 4),
                end=round(max(word_start, raw_end), 4),
            )
        )

    return words


def characters_to_segment_boundaries(
    characters: Sequence[str],
    start_times: Sequence[float],
    end_times: Sequence[float],
    *,
    separator: str = "\n\n",
) -> list[dict[str, Any]]:
    """Recover per-segment timing by splitting character alignment on paragraph separators."""
    if not characters or not start_times or not end_times or not separator:
        return []

    count = min(len(characters), len(start_times), len(end_times))
    sep_len = len(separator)
    segments: list[dict[str, Any]] = []
    seg_start_idx = 0

    idx = 0
    while idx <= count - sep_len:
        if all(str(characters[idx + j]) == separator[j] for j in range(sep_len)):
            _append_segment_boundary(
                segments, characters, start_times, end_times, seg_start_idx, idx
            )
            idx += sep_len
            seg_start_idx = idx
            continue
        idx += 1

    if seg_start_idx < count:
        _append_segment_boundary(
            segments, characters, start_times, end_times, seg_start_idx, count
        )

    return segments


def _append_segment_boundary(
    segments: list[dict[str, Any]],
    characters: Sequence[str],
    start_times: Sequence[float],
    end_times: Sequence[float],
    start_idx: int,
    end_idx: int,
) -> None:
    text = "".join(str(c) for c in characters[start_idx:end_idx]).strip()
    if not text:
        return

    first_char = start_idx
    while first_char < end_idx and str(characters[first_char]).isspace():
        first_char += 1

    last_char = end_idx - 1
    while last_char > first_char and str(characters[last_char]).isspace():
        last_char -= 1

    if first_char >= end_idx:
        return

    start_sec = round(float(start_times[first_char]), 4)
    end_sec = round(max(start_sec, float(end_times[last_char])), 4)
    segments.append(
        {
            "text": text,
            "start_seconds": start_sec,
            "end_seconds": end_sec,
            "duration_seconds": round(max(0.0, end_sec - start_sec), 4),
        }
    )


def parse_asr_words(raw_entries: Sequence[Any]) -> list[TimedWord]:
    """Extract spoken ``TimedWord`` entries from an ASR word list using a fail-closed filter.

    Only entries with ``type == "word"`` (or untyped ``{"word", "start", "end"}``
    objects) are kept. Spacing markers, audio events (laughter, applause), and
    unknown future event types are discarded so non-speech tokens cannot shift
    downstream scene boundaries.
    """
    words: list[TimedWord] = []
    for entry in raw_entries or ():
        if isinstance(entry, TimedWord):
            words.append(entry)
            continue
        if not isinstance(entry, Mapping):
            continue
        if "type" in entry and entry.get("type") != "word":
            continue
        raw_text = entry.get("word") if "word" in entry else entry.get("text")
        token = str(raw_text or "").strip()
        if not token:
            continue
        raw_start = entry.get("start")
        raw_end = entry.get("end")
        if raw_start is None or raw_end is None:
            continue
        try:
            start = float(raw_start)
            end = float(raw_end)
        except (TypeError, ValueError):
            continue
        words.append(
            TimedWord(
                word=token,
                start=round(start, 4),
                end=round(max(start, end), 4),
            )
        )
    return words


def build_script_text(
    segments: Sequence[NarrationSegment | Mapping[str, Any]],
    *,
    separator: str = "\n\n",
) -> str:
    """Join non-empty narration segments into a single TTS input script."""
    parts: list[str] = []
    for segment in segments:
        raw_text = segment.text if isinstance(segment, NarrationSegment) else segment.get("text", "")
        cleaned = str(raw_text or "").strip()
        if cleaned:
            parts.append(cleaned)
    return separator.join(parts)


def score_alignment_quality(
    expected_word_count: int,
    words: Sequence[TimedWord | Mapping[str, Any]],
    *,
    target_wpm: float = 148.0,
    large_gap_seconds: float = 1.4,
) -> AlignmentQuality:
    """Score timed-word alignment on coverage, speaking pace, and timing smoothness."""
    parsed = parse_asr_words(words)
    if not parsed:
        return AlignmentQuality(
            score=0.0,
            coverage=0.0,
            pace=0.0,
            smooth=0.0,
            words_per_minute=0.0,
            monotonic_breaks=0,
            large_gaps=0,
        )

    word_count = len(parsed)
    duration_seconds = max(item.end for item in parsed)
    if duration_seconds <= 0.0:
        duration_seconds = 0.01
    wpm = (word_count * 60.0) / duration_seconds

    coverage_ratio = min(1.0, word_count / max(1, expected_word_count))
    pace_score = max(0.0, 1.0 - (abs(wpm - target_wpm) / 95.0))

    monotonic_breaks = 0
    large_gaps = 0
    prev_end = parsed[0].end
    for item in parsed[1:]:
        if item.start < prev_end:
            monotonic_breaks += 1
        if item.start - prev_end > large_gap_seconds:
            large_gaps += 1
        prev_end = max(prev_end, item.end)

    smooth_score = max(0.0, 1.0 - ((monotonic_breaks * 0.15) + (large_gaps * 0.08)))
    total_score = (coverage_ratio * 0.52) + (pace_score * 0.33) + (smooth_score * 0.15)

    return AlignmentQuality(
        score=round(total_score, 4),
        coverage=round(coverage_ratio, 4),
        pace=round(pace_score, 4),
        smooth=round(smooth_score, 4),
        words_per_minute=round(wpm, 2),
        monotonic_breaks=monotonic_breaks,
        large_gaps=large_gaps,
    )
