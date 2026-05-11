"""Tests for :mod:`ultrastar_mapper.parser`."""

from __future__ import annotations

from pathlib import Path

import pytest

from ultrastar_mapper.parser import ParseError, parse_ultrastar_txt
from ultrastar_mapper.ultrastar import Note, Phrase, UltraStarSong


def _sample_song() -> UltraStarSong:
    return UltraStarSong(
        title="Hello",
        artist="World",
        audio_filename="hello.mp3",
        bpm=120,
        gap_ms=500,
        language="English",
        year=2024,
        genre="Test",
        video_filename="hello.mp4",
        cover_filename="hello.jpg",
        phrases=[
            Phrase(notes=[
                Note(start_beat=0, duration=4, pitch=0, text="Hel"),
                Note(start_beat=4, duration=4, pitch=2, text="lo"),
            ]),
            Phrase(notes=[
                Note(start_beat=12, duration=4, pitch=4, text="World"),
                Note(start_beat=16, duration=8, pitch=4, text="~"),
            ]),
            Phrase(notes=[
                Note(start_beat=30, duration=2, pitch=7, text="!", note_type="*"),
            ]),
        ],
    )


def test_parse_round_trips_writer_output():
    song = _sample_song()
    text = song.to_txt()

    parsed = parse_ultrastar_txt(text)

    assert parsed.title == song.title
    assert parsed.artist == song.artist
    assert parsed.audio_filename == song.audio_filename
    assert parsed.bpm == song.bpm
    assert parsed.gap_ms == song.gap_ms
    assert parsed.language == song.language
    assert parsed.year == song.year
    assert parsed.genre == song.genre
    assert parsed.video_filename == song.video_filename
    assert parsed.cover_filename == song.cover_filename
    assert len(parsed.phrases) == len(song.phrases)
    for parsed_phrase, original_phrase in zip(parsed.phrases, song.phrases):
        assert len(parsed_phrase.notes) == len(original_phrase.notes)
        for parsed_note, original_note in zip(
            parsed_phrase.notes, original_phrase.notes
        ):
            assert parsed_note == original_note

    assert parsed.to_txt() == text


def test_parse_preserves_leading_lyric_space():
    song = UltraStarSong(
        title="X", artist="Y", audio_filename="x.mp3", bpm=100, gap_ms=0,
        phrases=[Phrase(notes=[
            Note(0, 4, 0, "Hel"),
            Note(4, 4, 2, " lo"),
        ])],
    )
    parsed = parse_ultrastar_txt(song.to_txt())
    assert parsed.phrases[0].notes[1].text == " lo"


def test_parse_supports_all_note_types():
    text = (
        "#TITLE:T\n#ARTIST:A\n#MP3:a.mp3\n#BPM:120\n#GAP:0\n"
        ": 0 1 0 a\n"
        "* 1 1 0 b\n"
        "F 2 1 0 c\n"
        "R 3 1 0 d\n"
        "G 4 1 0 e\n"
        "E\n"
    )
    parsed = parse_ultrastar_txt(text)
    types = [n.note_type for n in parsed.phrases[0].notes]
    assert types == [":", "*", "F", "R", "G"]


def test_parse_decimal_with_comma_for_bpm():
    text = "#TITLE:T\n#ARTIST:A\n#MP3:a.mp3\n#BPM:120,5\n#GAP:0\n: 0 1 0 a\nE\n"
    parsed = parse_ultrastar_txt(text)
    assert parsed.bpm == pytest.approx(120.5)


def test_parse_requires_bpm_and_audio():
    with pytest.raises(ParseError):
        parse_ultrastar_txt("#TITLE:t\n#ARTIST:a\n#MP3:a.mp3\nE\n")
    with pytest.raises(ParseError):
        parse_ultrastar_txt("#TITLE:t\n#ARTIST:a\n#BPM:120\n#GAP:0\nE\n")


def test_parse_phrase_break_splits_notes():
    text = (
        "#TITLE:T\n#ARTIST:A\n#MP3:a.mp3\n#BPM:120\n#GAP:0\n"
        ": 0 4 0 a\n"
        ": 4 4 0 b\n"
        "- 12\n"
        ": 12 4 0 c\n"
        "E\n"
    )
    parsed = parse_ultrastar_txt(text)
    assert len(parsed.phrases) == 2
    assert [n.text for n in parsed.phrases[0].notes] == ["a", "b"]
    assert [n.text for n in parsed.phrases[1].notes] == ["c"]


def test_parse_example_coldplay_yellow():
    """Parse the hand-crafted reference song without losing notes."""

    example_path = (
        Path(__file__).resolve().parent.parent
        / "Example"
        / "Coldplay - Yellow.txt"
    )
    text = example_path.read_text(encoding="utf-8")
    song = parse_ultrastar_txt(text)

    assert song.title == "Yellow"
    assert song.artist == "Coldplay"
    assert song.audio_filename == "Coldplay - Yellow.mp3"
    assert song.video_filename == "Coldplay - Yellow.avi"
    assert song.cover_filename == "Coldplay - Yellow.jpg"
    assert song.bpm == pytest.approx(552.0)
    assert song.gap_ms == pytest.approx(33700.0)
    assert song.language == "English"
    assert song.year == 2001
    assert song.genre == "Britpop"

    expected_note_count = sum(
        1 for line in text.splitlines() if line and line[0] in ":*FRG"
    )
    assert song.note_count() == expected_note_count

    expected_dash_count = sum(
        1 for line in text.splitlines() if line.startswith("-")
    )
    assert len(song.phrases) == expected_dash_count + 1

    first_note = song.phrases[0].notes[0]
    assert first_note.start_beat == 0
    assert first_note.duration == 7
    assert first_note.pitch == 13
    assert first_note.text == "Look"
