"""UltraStar/Karedi .txt data model, writer, and unit conversions.

The format is fully defined here: https://github.com/UltraStar-Deluxe/format

Key conventions implemented in this module:

* `#BPM` is implicitly *quadrupled* by the spec, so one beat in the file equals
  ``60 / (BPM * 4)`` seconds. We expose `seconds_to_beats` to handle the math.
* `#GAP` is the offset (in milliseconds) from the start of the audio file to
  beat 0. Note start beats are therefore relative to that offset.
* `pitch` is encoded as the number of semitones above C4 (MIDI 60). So 0 = C4,
  9 = A4, -2 = A#3.
* A phrase / line break in the lyrics is a `-` line followed by the start beat
  of the next note. The file ends with a single `E` line.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class Note:
    """A single sung note (or syllable) in an UltraStar song."""

    start_beat: int
    duration: int
    pitch: int
    text: str
    note_type: str = ":"  # ":" regular, "*" golden, "F" freestyle, "R" rap, "G" golden rap

    def to_line(self) -> str:
        return (
            f"{self.note_type} {self.start_beat} {self.duration} "
            f"{self.pitch} {self.text}"
        )


@dataclass
class Phrase:
    """A group of notes that should be displayed together as one karaoke line."""

    notes: list[Note] = field(default_factory=list)


@dataclass
class UltraStarSong:
    """In-memory representation of an UltraStar .txt file."""

    title: str
    artist: str
    audio_filename: str
    bpm: float
    gap_ms: float
    phrases: list[Phrase] = field(default_factory=list)
    language: str | None = None
    year: int | None = None
    genre: str | None = None
    video_filename: str | None = None
    cover_filename: str | None = None
    creator: str = "ultrastar-mapper"
    version: str = "1.1.0"

    # ---- serialization ----------------------------------------------------

    def to_txt(self) -> str:
        lines: list[str] = []
        lines.append(f"#VERSION:{self.version}")
        lines.append(f"#TITLE:{self.title}")
        lines.append(f"#ARTIST:{self.artist}")
        lines.append(f"#MP3:{self.audio_filename}")
        lines.append(f"#AUDIO:{self.audio_filename}")
        if self.video_filename:
            lines.append(f"#VIDEO:{self.video_filename}")
        if self.cover_filename:
            lines.append(f"#COVER:{self.cover_filename}")
        lines.append(f"#BPM:{_format_decimal(self.bpm)}")
        lines.append(f"#GAP:{_format_decimal(self.gap_ms)}")
        if self.language:
            lines.append(f"#LANGUAGE:{self.language}")
        if self.year:
            lines.append(f"#YEAR:{self.year}")
        if self.genre:
            lines.append(f"#GENRE:{self.genre}")
        lines.append(f"#CREATOR:{self.creator}")

        for phrase_idx, phrase in enumerate(self.phrases):
            for note in phrase.notes:
                lines.append(note.to_line())
            is_last_phrase = phrase_idx == len(self.phrases) - 1
            if not is_last_phrase:
                next_phrase = self.phrases[phrase_idx + 1]
                if next_phrase.notes:
                    lines.append(f"- {next_phrase.notes[0].start_beat}")
        lines.append("E")
        return "\n".join(lines) + "\n"

    def write(self, path: str | Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.to_txt(), encoding="utf-8")
        return path

    # ---- helpers ----------------------------------------------------------

    def iter_notes(self) -> Iterable[Note]:
        for phrase in self.phrases:
            yield from phrase.notes

    def note_count(self) -> int:
        return sum(len(p.notes) for p in self.phrases)


# ---------------------------------------------------------------------------
# Unit conversions
# ---------------------------------------------------------------------------


def seconds_to_beats(seconds: float, bpm: float, gap_ms: float = 0.0) -> float:
    """Convert absolute time (seconds in audio) to UltraStar beats.

    Beats are counted relative to the offset given by ``gap_ms`` and the file's
    BPM is implicitly quadrupled, hence the ``* 4`` factor.
    """
    relative = seconds - gap_ms / 1000.0
    return relative * bpm * 4.0 / 60.0


def beats_to_seconds(beats: float, bpm: float, gap_ms: float = 0.0) -> float:
    """Inverse of :func:`seconds_to_beats`."""
    return beats * 60.0 / (bpm * 4.0) + gap_ms / 1000.0


def hz_to_ultrastar_pitch(hz: float) -> int:
    """Convert a frequency in Hz to UltraStar pitch (semitones above C4).

    Returns 0 for non-finite or non-positive inputs (silent / unvoiced frames).
    """
    if hz is None or hz <= 0 or not math.isfinite(hz):
        return 0
    midi = 69.0 + 12.0 * math.log2(hz / 440.0)
    return int(round(midi)) - 60


def _format_decimal(value: float) -> str:
    """Format a number as either an int or a short decimal (no trailing zeros)."""
    if value is None:
        return "0"
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.3f}".rstrip("0").rstrip(".")
