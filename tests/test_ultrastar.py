"""Pure-python tests for the format & math helpers (no audio / ML required)."""

from __future__ import annotations

import math

import pytest

from ultrastar_mapper.ultrastar import (
    Note,
    Phrase,
    UltraStarSong,
    beats_to_seconds,
    hz_to_ultrastar_pitch,
    seconds_to_beats,
)


def test_seconds_to_beats_roundtrip():
    bpm = 120.0
    gap_ms = 500.0
    for seconds in [0.5, 1.0, 2.345, 60.0]:
        beats = seconds_to_beats(seconds, bpm, gap_ms)
        round_tripped = beats_to_seconds(beats, bpm, gap_ms)
        assert round_tripped == pytest.approx(seconds, rel=1e-9, abs=1e-9)


def test_seconds_to_beats_zero_gap():
    # 1 beat == 60 / (bpm * 4) seconds, so at gap=0 second 1 should give bpm/15 beats
    assert seconds_to_beats(1.0, 120.0, 0.0) == pytest.approx(120.0 * 4 / 60)


def test_hz_to_ultrastar_pitch_known_values():
    # A4 = 440 Hz = MIDI 69 -> UltraStar pitch 9
    assert hz_to_ultrastar_pitch(440.0) == 9
    # C4 = 261.63 Hz -> 0
    assert hz_to_ultrastar_pitch(261.6256) == 0
    # A3 = 220 Hz -> -3
    assert hz_to_ultrastar_pitch(220.0) == -3


def test_hz_to_ultrastar_pitch_handles_invalid():
    assert hz_to_ultrastar_pitch(0) == 0
    assert hz_to_ultrastar_pitch(-1) == 0
    assert hz_to_ultrastar_pitch(float("nan")) == 0
    assert hz_to_ultrastar_pitch(float("inf")) == 0


def test_song_serialization_minimal():
    song = UltraStarSong(
        title="Hello",
        artist="World",
        audio_filename="hello.mp3",
        bpm=120,
        gap_ms=500,
        phrases=[
            Phrase(notes=[
                Note(start_beat=0, duration=4, pitch=0, text="Hel"),
                Note(start_beat=4, duration=4, pitch=2, text="lo"),
            ]),
            Phrase(notes=[
                Note(start_beat=12, duration=4, pitch=4, text="World"),
            ]),
        ],
    )
    text = song.to_txt()
    assert "#TITLE:Hello" in text
    assert "#ARTIST:World" in text
    assert "#MP3:hello.mp3" in text
    assert "#BPM:120" in text
    assert "#GAP:500" in text
    # Two regular notes, line break, then last note, then E
    assert ": 0 4 0 Hel" in text
    assert ": 4 4 2 lo" in text
    assert "- 12" in text
    assert ": 12 4 4 World" in text
    assert text.rstrip().endswith("E")


def test_song_serializes_video_and_cover_when_set():
    song = UltraStarSong(
        title="Demoner",
        artist="Dj BillyBool",
        audio_filename="song.mp3",
        bpm=160,
        gap_ms=0,
        video_filename="video.mp4",
        cover_filename="cover.jpg",
        phrases=[Phrase(notes=[Note(0, 4, 0, "hi")])],
    )
    text = song.to_txt()
    assert "#VIDEO:video.mp4" in text
    assert "#COVER:cover.jpg" in text
    # Ordering: AUDIO before VIDEO before BPM/GAP.
    audio_idx = text.index("#AUDIO:")
    video_idx = text.index("#VIDEO:")
    bpm_idx = text.index("#BPM:")
    assert audio_idx < video_idx < bpm_idx


def test_song_omits_video_and_cover_when_unset():
    song = UltraStarSong(
        title="X", artist="Y", audio_filename="x.mp3", bpm=100, gap_ms=0,
        phrases=[Phrase(notes=[Note(0, 1, 0, "a")])],
    )
    text = song.to_txt()
    assert "#VIDEO" not in text
    assert "#COVER" not in text


def test_song_no_trailing_dash_for_last_phrase():
    song = UltraStarSong(
        title="X", artist="Y", audio_filename="x.mp3", bpm=100, gap_ms=0,
        phrases=[
            Phrase(notes=[Note(0, 1, 0, "a")]),
        ],
    )
    text = song.to_txt()
    lines = [l for l in text.splitlines() if l.startswith("-")]
    assert lines == []
