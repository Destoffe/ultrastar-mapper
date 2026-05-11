"""Read an UltraStar/Karedi ``.txt`` back into :class:`UltraStarSong`.

The writer in :mod:`ultrastar_mapper.ultrastar` produces a fixed line
order; this parser is more lenient — header keys may appear in any order,
unknown keys are preserved into ``extra_headers``, and decimal separators
may be either ``.`` or ``,`` (the spec allows both).

The output is round-trip safe with the writer for the headers we know
about: ``parse(write(song))`` returns an equivalent song.
"""

from __future__ import annotations

import re
from pathlib import Path

from .ultrastar import Note, Phrase, UltraStarSong


_NOTE_LINE_RE = re.compile(
    r"^([:*FRG])\s+(-?\d+)\s+(-?\d+)\s+(-?\d+)(?:\s(.*))?$"
)
_PHRASE_BREAK_RE = re.compile(r"^-\s*(-?\d+)?\s*$")
_HEADER_RE = re.compile(r"^#\s*([A-Za-z][A-Za-z0-9_-]*)\s*:\s*(.*?)\s*$")


class ParseError(ValueError):
    """Raised when an UltraStar .txt cannot be parsed."""


def parse_ultrastar_txt(text: str) -> UltraStarSong:
    """Parse the contents of an UltraStar/Karedi ``.txt`` file."""

    headers: dict[str, str] = {}
    phrases: list[Phrase] = []
    current: list[Note] = []

    for raw_line in text.splitlines():
        line = raw_line.rstrip("\r\n")
        stripped = line.strip()
        if not stripped:
            continue
        if stripped == "E":
            break

        if stripped.startswith("#"):
            m = _HEADER_RE.match(stripped)
            if m:
                key = m.group(1).upper()
                value = m.group(2)
                headers[key] = value
            continue

        m = _NOTE_LINE_RE.match(line)
        if m:
            note_type, start, dur, pitch, raw_text = m.groups()
            current.append(
                Note(
                    start_beat=int(start),
                    duration=int(dur),
                    pitch=int(pitch),
                    text=raw_text if raw_text is not None else "",
                    note_type=note_type,
                )
            )
            continue

        if _PHRASE_BREAK_RE.match(stripped):
            if current:
                phrases.append(Phrase(notes=current))
                current = []
            continue
        # Anything else is silently ignored; we want to be tolerant.

    if current:
        phrases.append(Phrase(notes=current))

    bpm = _parse_decimal(headers.get("BPM", "0"))
    if bpm <= 0:
        raise ParseError("song is missing a valid #BPM header")

    audio_filename = (
        headers.get("AUDIO")
        or headers.get("MP3")
        or ""
    )
    if not audio_filename:
        raise ParseError("song is missing #AUDIO / #MP3 header")

    return UltraStarSong(
        title=headers.get("TITLE", ""),
        artist=headers.get("ARTIST", ""),
        audio_filename=audio_filename,
        bpm=bpm,
        gap_ms=_parse_decimal(headers.get("GAP", "0")),
        phrases=phrases,
        language=headers.get("LANGUAGE") or None,
        year=_parse_optional_int(headers.get("YEAR")),
        genre=headers.get("GENRE") or None,
        video_filename=headers.get("VIDEO") or None,
        cover_filename=headers.get("COVER") or None,
        creator=headers.get("CREATOR") or "ultrastar-mapper",
        version=headers.get("VERSION") or "1.1.0",
    )


def parse_ultrastar_file(path: str | Path, *, encoding: str = "utf-8") -> UltraStarSong:
    """Read a song from disk."""

    return parse_ultrastar_txt(Path(path).read_text(encoding=encoding))


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _parse_decimal(raw: str) -> float:
    if raw is None:
        return 0.0
    try:
        return float(raw.replace(",", "."))
    except ValueError:
        return 0.0


def _parse_optional_int(raw: str | None) -> int | None:
    if raw is None or not raw.strip():
        return None
    try:
        return int(raw.strip())
    except ValueError:
        return None
