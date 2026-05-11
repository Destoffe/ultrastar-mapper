"""ultrastar-mapper: turn an audio file into an UltraStar/Karedi karaoke song.

Only the pure-Python format model is imported eagerly here. The pipeline
(which pulls in heavy ML dependencies like torch / faster-whisper / librosa)
is exposed lazily via :pyfunc:`__getattr__` so that simply importing the
format helpers (e.g. for unit tests or programmatic consumers) does not
require those packages to be installed.
"""

from __future__ import annotations

from ._ffmpeg import register_dll_directory as _register_ffmpeg_dlls
from .ultrastar import (
    Note,
    Phrase,
    UltraStarSong,
    beats_to_seconds,
    hz_to_ultrastar_pitch,
    seconds_to_beats,
)

__all__ = [
    "MapOptions",
    "map_song",
    "Note",
    "Phrase",
    "UltraStarSong",
    "beats_to_seconds",
    "hz_to_ultrastar_pitch",
    "seconds_to_beats",
]

__version__ = "0.1.0"

_register_ffmpeg_dlls()


def __getattr__(name: str):  # PEP 562 lazy imports
    if name in {"MapOptions", "map_song"}:
        from . import pipeline

        return getattr(pipeline, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
