"""Pipeline phrase-building tests (no audio / ML)."""

from __future__ import annotations

import numpy as np
import pytest

from ultrastar_mapper.lyrics import AlignedWord
from ultrastar_mapper.pitch import PitchTrace
from ultrastar_mapper.pipeline import _build_phrases_from_aligned, _estimate_gap_seconds
from ultrastar_mapper.transcribe import TranscribedSegment, TranscribedWord


def _flat_pitch_trace() -> PitchTrace:
    times = np.linspace(0.0, 10.0, 101)
    f0 = np.full_like(times, 220.0)
    return PitchTrace(f0=f0, times=times)


def test_build_phrases_whole_word_emits_one_note_per_aligned_word():
    words = [
        AlignedWord(text="Kläderna", start=0.0, end=0.4),
        AlignedWord(text="är", start=0.4, end=0.6),
        AlignedWord(text="dyra,", start=0.6, end=1.0),
    ]
    phrases = _build_phrases_from_aligned(
        aligned_words=words,
        pitch_trace=_flat_pitch_trace(),
        bpm=120.0,
        gap_ms=0.0,
        min_note_duration=1,
        syllabify=False,
        language="sv",
    )
    notes = [n for p in phrases for n in p.notes]
    assert len(notes) == 3
    assert [n.text for n in notes] == ["Kläderna", " är", " dyra,"]


def test_estimate_gap_uses_vocal_onset_when_phrase_has_no_anchors():
    aligned = [
        AlignedWord(text="Oh-oh-oh", start=20.0, end=21.0, interpolated=True),
    ]
    segments = [
        TranscribedSegment(
            text="oh",
            start=12.0,
            end=12.3,
            words=[TranscribedWord(text="oh", start=12.0, end=12.3)],
        )
    ]
    times = np.linspace(0.0, 30.0, 301)
    f0 = np.full_like(times, np.nan)
    f0[120:150] = 220.0
    trace = PitchTrace(f0=f0, times=times)
    gap = _estimate_gap_seconds(
        aligned,
        segments,
        pitch_trace=trace,
        first_phrase_word_count=1,
    )
    assert gap == pytest.approx(12.0, abs=0.2)


def test_estimate_gap_uses_earlier_whisper_anchor_before_first_lyric():
    aligned = [
        AlignedWord(text="Kläderna", start=14.61, end=14.9, interpolated=False),
        AlignedWord(text="är", start=14.9, end=15.1, interpolated=False),
    ]
    segments = [
        TranscribedSegment(
            text="kläderna är",
            start=10.0,
            end=15.1,
            words=[
                TranscribedWord(text="kläderna", start=10.0, end=10.4),
                TranscribedWord(text="är", start=14.9, end=15.1),
            ],
        )
    ]
    gap = _estimate_gap_seconds(
        aligned,
        segments,
        first_phrase_word_count=2,
    )
    assert gap == pytest.approx(10.0)


def test_build_phrases_keeps_pasted_lyric_word_whole():
    words = [AlignedWord(text="Stabila", start=1.0, end=1.6)]
    phrases = _build_phrases_from_aligned(
        aligned_words=words,
        pitch_trace=_flat_pitch_trace(),
        bpm=120.0,
        gap_ms=0.0,
        min_note_duration=1,
        syllabify=False,
        language="sv",
    )
    notes = [n for p in phrases for n in p.notes]
    assert len(notes) == 1
    assert notes[0].text == "Stabila"


def test_build_phrases_syllabify_keeps_continuations_on_same_word():
    words = [AlignedWord(text="Kläderna", start=0.0, end=0.6)]
    phrases = _build_phrases_from_aligned(
        aligned_words=words,
        pitch_trace=_flat_pitch_trace(),
        bpm=120.0,
        gap_ms=0.0,
        min_note_duration=1,
        syllabify=True,
        language="sv",
    )
    notes = [n for p in phrases for n in p.notes]
    assert len(notes) >= 2
    assert notes[0].text.startswith("Klä")
    assert all(not n.text.startswith(" ") for n in notes[1:])
