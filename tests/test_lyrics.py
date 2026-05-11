"""Tests for the lyric parser and forced-alignment.

These exercise pure-Python code only — no audio, no models.
"""

from __future__ import annotations

import pytest

from ultrastar_mapper.lyrics import (
    AlignedWord,
    LyricPhrase,
    _inject_intro_adlib_notes,
    align,
    alignment_diagnostics,
    assess_alignment_fit,
    build_alignment_summary,
    guard_interpolated_timing,
    parse_lyrics,
)
from ultrastar_mapper.transcribe import resolve_whisper_settings
from ultrastar_mapper.transcribe import TranscribedSegment, TranscribedWord


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _seg(words: list[tuple[str, float, float]]) -> TranscribedSegment:
    transcribed = [
        TranscribedWord(text=t, start=s, end=e, confidence=1.0)
        for t, s, e in words
    ]
    return TranscribedSegment(
        text=" ".join(t for t, _, _ in words),
        start=words[0][1],
        end=words[-1][2],
        words=transcribed,
    )


# ---------------------------------------------------------------------------
# parse_lyrics
# ---------------------------------------------------------------------------


def test_parse_lyrics_skips_section_markers_and_noise():
    text = """
    [Verse 1: LOAM]
    Look at the stars
    Look how they shine for you

    (Chorus)
    And everything you do
    You might also like
    Yeah, they were all yellow
    7 Embed
    """
    phrases = parse_lyrics(text)
    assert [len(p.words) for p in phrases] == [4, 6, 4, 5]
    assert phrases[0].words == ["Look", "at", "the", "stars"]
    assert phrases[-1].words[-1] == "yellow"


def test_parse_lyrics_returns_empty_for_blank_input():
    assert parse_lyrics("") == []
    assert parse_lyrics("   \n\n  ") == []
    assert parse_lyrics("[Intro]\n\n(Outro)") == []


def test_parse_lyrics_preserves_punctuation_and_case():
    phrases = parse_lyrics("D'you know what I mean?")
    assert phrases == [LyricPhrase(words=["D'you", "know", "what", "I", "mean?"])]


# ---------------------------------------------------------------------------
# align
# ---------------------------------------------------------------------------


def test_align_replaces_misheard_word_with_lyric_text():
    segments = [
        _seg([("look", 0.0, 0.3), ("at", 0.3, 0.4), ("STAR", 0.4, 0.7)])
    ]
    phrases = [LyricPhrase(words=["look", "at", "the", "stars"])]
    result = align(segments, phrases)
    assert [w.text for w in result] == ["look", "at", "the", "stars"]
    # `the` was inserted by the lyric (Whisper missed it) so it must be
    # marked as interpolated and lie between `at` and `stars`.
    assert result[2].interpolated is True
    assert result[1].end <= result[2].start <= result[2].end <= result[3].start
    # `stars` inherits the timing from Whisper's "STAR".
    assert result[3].start == pytest.approx(0.4)
    assert result[3].end == pytest.approx(0.7)


def test_align_drops_extra_whisper_words_picked_up_from_background():
    segments = [
        _seg(
            [
                ("yeah", 0.0, 0.2),
                ("oh", 0.2, 0.3),  # background "ohh" not in lyrics
                ("they", 0.3, 0.5),
                ("yellow", 0.5, 1.0),
            ]
        )
    ]
    phrases = [LyricPhrase(words=["yeah", "they", "all", "yellow"])]
    result = align(segments, phrases)
    assert [w.text for w in result] == ["yeah", "they", "all", "yellow"]
    # `oh` should not appear and should not have polluted timings: `they`
    # keeps its original start time.
    assert result[1].start == pytest.approx(0.3)


def test_align_marks_phrase_breaks_at_line_ends():
    segments = [
        _seg(
            [
                ("look", 0.0, 0.3),
                ("at", 0.3, 0.4),
                ("the", 0.4, 0.5),
                ("stars", 0.5, 1.0),
                ("look", 1.5, 1.7),
                ("how", 1.7, 1.9),
                ("they", 1.9, 2.1),
                ("shine", 2.1, 2.5),
            ]
        )
    ]
    phrases = [
        LyricPhrase(words=["Look", "at", "the", "stars"]),
        LyricPhrase(words=["Look", "how", "they", "shine"]),
    ]
    result = align(segments, phrases)
    breaks = [i for i, w in enumerate(result) if w.phrase_break_after]
    # Last word of phrase 1 (index 3) is a break; last overall word is NOT.
    assert breaks == [3]


def test_align_interpolates_when_whisper_has_nothing_useful():
    segments = [_seg([("zzz", 0.0, 0.2)])]
    phrases = [LyricPhrase(words=["one", "two", "three"])]
    result = align(segments, phrases)
    assert [w.text for w in result] == ["one", "two", "three"]
    # Times must be monotonically non-decreasing.
    for prev, curr in zip(result, result[1:]):
        assert prev.start <= curr.start
        assert prev.end <= curr.end
    assert all(w.interpolated for w in result)


def test_align_hyphenated_intro_anchors_to_repeated_whisper_oh():
    oh_words = [(f"oh", 33.0 + i * 0.35, 33.0 + i * 0.35 + 0.25) for i in range(8)]
    segments = [
        _seg(oh_words + [("the", 36.0, 36.2), ("morning", 36.2, 36.6), ("light", 36.6, 37.0)])
    ]
    phrases = [
        LyricPhrase(words=["Oh-oh-oh-oh-oh,"]),
        LyricPhrase(words=["The", "morning", "light"]),
    ]
    result = align(segments, phrases)
    oh_notes = [w for w in result if w.text.lower().startswith("oh")]
    assert len(oh_notes) >= 5
    assert all(not w.interpolated for w in oh_notes)
    assert oh_notes[0].start == pytest.approx(33.0, abs=1.5)
    morning = next(w for w in result if w.text == "morning")
    assert morning.start >= oh_notes[-1].end


def test_resolve_whisper_settings_adlib_relaxes_intro_thresholds():
    settings = resolve_whisper_settings("adlib")
    assert settings.model_size == "medium"
    assert settings.intro_min_word_probability < 0.3


def test_build_alignment_summary_includes_phrase_zero():
    aligned = [
        AlignedWord(text="Oh", start=1.0, end=1.5, interpolated=False),
        AlignedWord(text="The", start=2.0, end=2.2, phrase_break_after=True),
        AlignedWord(text="morning", start=2.2, end=2.6),
    ]
    phrases = [LyricPhrase(words=["Oh"]), LyricPhrase(words=["The", "morning"])]
    summary = build_alignment_summary(aligned, phrases, gap_ms=1000.0, bpm=120.0)
    assert summary["phrase0"]["anchored"] == 1
    assert summary["first_anchor"]["text"] == "Oh"


def test_alignment_diagnostics_reports_phrase_interpolation():
    aligned = [
        AlignedWord(text="Oh-oh", start=1.0, end=2.0, interpolated=True),
        AlignedWord(text="The", start=2.0, end=2.2, phrase_break_after=True),
        AlignedWord(text="morning", start=2.2, end=2.6),
    ]
    phrases = [LyricPhrase(words=["Oh-oh"]), LyricPhrase(words=["The", "morning"])]
    lines = alignment_diagnostics(aligned, phrases, gap_seconds=1.0, bpm=120.0)
    assert any("phrase 0" in line for line in lines)
    assert any("first anchor" in line for line in lines)


def test_assess_alignment_fit_flags_divergent_lyrics():
    segments = [
        _seg(
            [
                ("yeah", 0.0, 0.2),
                ("oh", 0.2, 0.3),
                ("they", 0.3, 0.5),
                ("yellow", 0.5, 1.0),
            ]
        )
    ]
    phrases = [
        LyricPhrase(
            words=[
                "completely",
                "different",
                "lyrics",
                "than",
                "whisper",
                "heard",
                "here",
            ]
        )
    ]
    aligned = align(segments, phrases)
    fit = assess_alignment_fit(segments, phrases, aligned)
    assert fit.quality in {"caution", "poor"}
    assert fit.unreliable is True
    assert fit.warnings


def test_guard_interpolated_timing_caps_long_guessed_runs():
    phrase = [
        AlignedWord(text="start", start=0.0, end=0.4, interpolated=False),
        AlignedWord(text="a", start=0.4, end=4.0, interpolated=True),
        AlignedWord(text="b", start=4.0, end=8.0, interpolated=True),
        AlignedWord(text="end", start=8.0, end=8.4, interpolated=False, phrase_break_after=True),
    ]
    guarded = guard_interpolated_timing(phrase)
    assert guarded[1].end - guarded[1].start <= 0.56
    assert guarded[2].start < guarded[3].start


def test_inject_intro_adlib_notes_prepends_early_whisper_hits():
    aligned = [
        AlignedWord(text="morning", start=2.0, end=2.5, interpolated=False),
    ]
    whisper = [
        TranscribedWord(text="oh", start=0.4, end=0.7, confidence=1.0),
        TranscribedWord(text="oh", start=1.0, end=1.3, confidence=1.0),
        TranscribedWord(text="morning", start=2.0, end=2.5, confidence=1.0),
    ]
    out = _inject_intro_adlib_notes(aligned, whisper)
    assert len(out) == 3
    assert out[0].text == "oh"
    assert out[-1].text == "morning"
