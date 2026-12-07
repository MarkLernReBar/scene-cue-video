"""Behavioral tests for timestamp parsing, cue alignment, compile_render_plan, and CLI."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scene_cue_video import (
    CueAlignmentError,
    NarrationSegment,
    SceneBindingError,
    TimedWord,
    align_segments_report,
    align_segments_to_words,
    build_script_text,
    characters_to_segment_boundaries,
    characters_to_words,
    compile_render_plan,
    parse_asr_words,
    score_alignment_quality,
    strip_delivery_tags,
)
from scene_cue_video.cli import main as cli_main


def _make_words(tokens: list[str], *, step: float = 0.4, gap: float = 0.05) -> list[TimedWord]:
    words: list[TimedWord] = []
    t = 0.0
    for tok in tokens:
        words.append(TimedWord(word=tok, start=round(t, 4), end=round(t + step, 4)))
        t += step + gap
    return words


def test_characters_to_words_handles_whitespace_and_monotonic_clamp() -> None:
    text = "Hello\tworld\n\nNext"
    chars = list(text)
    starts = [i * 0.1 for i in range(len(chars))]
    ends = [(i + 1) * 0.1 for i in range(len(chars))]
    # Introduce a slightly out-of-order end timestamp on the final character.
    ends[-1] = starts[-1] - 0.05

    words = characters_to_words(chars, starts, ends)
    assert [w.word for w in words] == ["Hello", "world", "Next"]
    assert words[0].start == 0.0
    assert words[0].end == 0.5
    assert words[2].end >= words[2].start


def test_characters_to_segment_boundaries_recovers_paragraphs() -> None:
    text = "First beat.\n\nSecond beat."
    chars = list(text)
    starts = [i * 0.1 for i in range(len(chars))]
    ends = [(i + 1) * 0.1 for i in range(len(chars))]

    segments = characters_to_segment_boundaries(chars, starts, ends)
    assert len(segments) == 2
    assert segments[0]["text"] == "First beat."
    assert segments[0]["start_seconds"] == 0.0
    assert segments[0]["end_seconds"] == 1.1
    assert segments[1]["text"] == "Second beat."
    assert segments[1]["start_seconds"] == 1.3
    assert segments[1]["end_seconds"] == 2.5


def test_parse_asr_words_is_fail_closed_on_entry_type() -> None:
    raw = [
        {"type": "word", "text": "Revenue", "start": 0.0, "end": 0.4},
        {"type": "spacing", "text": " ", "start": 0.4, "end": 0.45},
        {"type": "audio_event", "text": "(laughter)", "start": 0.45, "end": 0.9},
        {"type": "future_non_word_event", "text": "chime", "start": 0.9, "end": 1.0},
        {"type": "word", "text": "grew.", "start": 1.0, "end": 1.35},
    ]
    parsed = parse_asr_words(raw)
    assert [w.word for w in parsed] == ["Revenue", "grew."]
    assert parsed[0].start == 0.0
    assert parsed[1].end == 1.35


def test_score_alignment_quality_penalizes_monotonic_breaks_and_large_gaps() -> None:
    clean_words = _make_words(["one", "two", "three", "four", "five"], step=0.35, gap=0.05)
    clean_quality = score_alignment_quality(5, clean_words)
    assert clean_quality.coverage == 1.0
    assert clean_quality.monotonic_breaks == 0
    assert clean_quality.large_gaps == 0
    assert clean_quality.score > 0.85

    broken_words = [
        TimedWord("one", 0.0, 0.5),
        TimedWord("two", 0.3, 0.8),   # monotonic break
        TimedWord("three", 3.0, 3.4),  # large gap (>1.4s)
    ]
    broken_quality = score_alignment_quality(5, broken_words)
    assert broken_quality.monotonic_breaks == 1
    assert broken_quality.large_gaps == 1
    assert broken_quality.score < clean_quality.score


def test_strip_delivery_tags_and_build_script_text() -> None:
    assert strip_delivery_tags("[warm] Welcome  [pause] back!") == "Welcome back!"
    script = build_script_text(
        [
            NarrationSegment("a", "First line."),
            NarrationSegment("b", "   "),
            NarrationSegment("c", "Second line."),
        ]
    )
    assert script == "First line.\n\nSecond line."


def test_align_segments_handles_delivery_tags_and_proportional_gap_split() -> None:
    segments = [
        {"key": "intro", "text": "[warm] Revenue reached $482,000"},
        {"key": "next", "text": "118% net retention holds strong"},
    ]
    # TTS/ASR verbalized "$482,000" as "four eighty two thousand" and "118%" as "one eighteen percent".
    words = _make_words(
        [
            "Revenue",
            "reached",
            "four",
            "eighty",
            "two",
            "thousand",
            "one",
            "eighteen",
            "percent",
            "net",
            "retention",
            "holds",
            "strong",
        ]
    )
    cues = align_segments_to_words(segments, words)
    assert len(cues) == 2
    assert cues[0].start_seconds == words[0].start
    # Both sides claimed 1 unmatched script token each, so the 7-word gap splits proportionally
    # (4 to left, 3 to right) rather than leaving words stranded.
    assert cues[0].end_seconds > words[1].end
    assert cues[1].start_seconds > cues[0].end_seconds
    assert cues[1].end_seconds == words[-1].end


def test_align_segments_allocates_unmatched_middle_segment_between_neighbors() -> None:
    segments = [
        {"key": "first", "text": "Welcome to our quarterly review"},
        {"key": "numeric_only", "text": "$3,795"},
        {"key": "last", "text": "Thanks for watching today"},
    ]
    words = _make_words(
        [
            "Welcome",
            "to",
            "our",
            "quarterly",
            "review",
            "three",
            "thousand",
            "seven",
            "ninety",
            "five",
            "Thanks",
            "for",
            "watching",
            "today",
        ]
    )
    cues = align_segments_to_words(segments, words)
    assert len(cues) == 3
    assert cues[0].end_seconds == words[4].end
    assert cues[1].start_seconds == words[4].end
    assert cues[1].end_seconds == words[10].start
    assert cues[1].duration_seconds > 0.0
    assert cues[2].start_seconds == words[10].start


def test_align_segments_leaves_unclaimed_pause_unassigned_and_extends_edges() -> None:
    segments = [
        {"key": "intro", "text": "$99 plan starts today"},
        {"key": "outro", "text": "Reach out before Q4"},
    ]
    # Leading spoken words before "plan" belong to intro (head > 0).
    # Middle filler word "um" sits between exact matches with tail=0 and head=0 -> stays unassigned.
    # Trailing spoken words after "before" belong to outro (tail > 0).
    words = _make_words(
        ["ninety", "nine", "dollars", "plan", "starts", "today", "um", "Reach", "out", "before", "quarter", "four"]
    )
    cues = align_segments_to_words(segments, words)
    assert len(cues) == 2
    assert cues[0].start_seconds == words[0].start
    assert cues[0].end_seconds == words[5].end
    # "um" (index 6) is unclaimed by either side and stays out of both spans.
    assert cues[1].start_seconds == words[7].start
    assert cues[1].end_seconds == words[-1].end


def test_align_segments_rejects_mismatched_or_truncated_audio() -> None:
    segments = [
        {"key": "intro", "text": "Annual recurring revenue grew across every enterprise region"},
    ]
    wrong_words = _make_words(["Weather", "forecast", "shows", "sunny", "skies", "tomorrow"])

    assert align_segments_to_words(segments, wrong_words) == []
    report = align_segments_report(segments, wrong_words)
    assert not report.accepted
    assert report.match_ratio == 0.0
    assert report.rejection_reason is not None


def test_compile_render_plan_end_to_end_and_cli_commands(tmp_path: Path) -> None:
    scenes = [
        {
            "kind": "Summary",
            "anchor": "summary",
            "narration_keys": ["intro"],
            "props": {
                "title": {"$bind": "account.name"},
                "arr": {"$bind": "metrics.arr", "format": "currency"},
            },
        },
        {
            "kind": "Bonus",
            "anchor": "bonus",
            "narration_keys": ["bonus"],
            "props": {"offer": {"$bind": "bonus.text"}},
        },
    ]
    report = {"account": {"name": "Helios"}, "metrics": {"arr": 120000}}
    segments = [{"key": "intro", "text": "Welcome Helios to your quarterly report"}]
    words = [
        w.to_dict()
        for w in _make_words(["Welcome", "Helios", "to", "your", "quarterly", "report"])
    ]

    plan = compile_render_plan(scenes, report, segments, words)
    assert len(plan.scenes) == 1
    assert len(plan.dropped_scenes) == 1
    assert plan.cues[0].anchor == "summary"
    assert plan.scenes[0]["props"]["arr"] == "$120,000"
    assert plan.total_duration_seconds == words[-1]["end"]

    # Wrong audio raises CueAlignmentError before binding runs.
    with pytest.raises(CueAlignmentError):
        compile_render_plan(
            scenes, report, segments, _make_words(["completely", "unrelated", "audio"])
        )

    # Missing report metric raises SceneBindingError.
    with pytest.raises(SceneBindingError):
        compile_render_plan(scenes, {"account": {"name": "Helios"}}, segments, words)

    # Verify CLI validate, align, and compile subcommands on real files.
    contract_path = tmp_path / "contract.json"
    report_path = tmp_path / "report.json"
    segments_path = tmp_path / "segments.json"
    words_path = tmp_path / "words.json"
    out_path = tmp_path / "plan.json"

    contract_path.write_text(json.dumps({"scenes": scenes}), encoding="utf-8")
    report_path.write_text(json.dumps(report), encoding="utf-8")
    segments_path.write_text(json.dumps(segments), encoding="utf-8")
    words_path.write_text(json.dumps(words), encoding="utf-8")

    assert cli_main(["validate", str(contract_path)]) == 0
    assert cli_main(["align", "--segments", str(segments_path), "--words", str(words_path)]) == 0
    assert (
        cli_main(
            [
                "compile",
                "--contract",
                str(contract_path),
                "--report",
                str(report_path),
                "--segments",
                str(segments_path),
                "--words",
                str(words_path),
                "--out",
                str(out_path),
            ]
        )
        == 0
    )
    compiled_json = json.loads(out_path.read_text(encoding="utf-8"))
    assert compiled_json["scenes"][0]["props"]["arr"] == "$120,000"
    assert compiled_json["cues"][0]["anchor"] == "summary"
