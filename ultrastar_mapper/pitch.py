"""Tempo and pitch estimation.

We use ``librosa.pyin`` for monophonic f0 tracking on the vocal stem. For
each interval we take the *median* of the voiced f0 frames in that range,
which is robust against octave errors and brief unvoiced consonants.

The :class:`PitchTrace` data class lets the caller compute the f0 trace
**once** and then sample many intervals (e.g. one per syllable) without
re-running pyin every time. The classic
:func:`estimate_word_pitches` is kept as a thin convenience wrapper for the
existing pipeline path.

For tempo we use ``librosa.beat.beat_track`` on the full mix.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import numpy as np

logger = logging.getLogger(__name__)


@dataclass
class PitchTrace:
    """A pyin f0 trace computed once and queried many times."""

    f0: np.ndarray
    times: np.ndarray

    def median_in(self, start: float, end: float) -> float | None:
        """Return the median voiced f0 in ``[start, end]`` (Hz), or ``None``."""

        if end <= start:
            return None
        mask = (self.times >= start) & (self.times <= end)
        candidates = self.f0[mask]
        candidates = candidates[~np.isnan(candidates)]
        if candidates.size == 0:
            return None
        return float(np.median(candidates))

    def earliest_voiced_onset(
        self,
        *,
        max_seconds: float = 60.0,
        min_voiced_frames: int = 3,
    ) -> float | None:
        """Return the first sustained voiced frame time within ``max_seconds``."""

        voiced = 0
        for time_s, f0_hz in zip(self.times, self.f0):
            if float(time_s) > max_seconds:
                break
            if np.isnan(f0_hz):
                voiced = 0
                continue
            voiced += 1
            if voiced >= min_voiced_frames:
                return float(time_s)
        return None


def compute_pitch_trace(
    vocals_path: str | Path,
    *,
    fmin_hz: float = 80.0,
    fmax_hz: float = 700.0,
    hop_length: int = 512,
    frame_length: int = 2048,
) -> PitchTrace:
    """Run pyin on the entire vocal stem and return a sampleable trace."""

    import librosa

    y, sr = librosa.load(str(vocals_path), sr=None, mono=True)
    logger.info("Running pyin on %.1fs of audio (sr=%d) ...", len(y) / sr, sr)

    f0, _voiced_flag, _voiced_probs = librosa.pyin(
        y,
        fmin=fmin_hz,
        fmax=fmax_hz,
        sr=sr,
        frame_length=frame_length,
        hop_length=hop_length,
    )
    times = librosa.times_like(f0, sr=sr, hop_length=hop_length)
    return PitchTrace(f0=f0, times=times)


def estimate_word_pitches(
    vocals_path: str | Path,
    word_intervals: Sequence[tuple[float, float]],
    *,
    fmin_hz: float = 80.0,
    fmax_hz: float = 700.0,
    hop_length: int = 512,
    frame_length: int = 2048,
) -> list[float | None]:
    """Median voiced f0 per ``(start, end)`` interval, or ``None`` if no voice."""

    trace = compute_pitch_trace(
        vocals_path,
        fmin_hz=fmin_hz,
        fmax_hz=fmax_hz,
        hop_length=hop_length,
        frame_length=frame_length,
    )
    return [trace.median_in(start, end) for start, end in word_intervals]


def estimate_tempo(audio_path: str | Path) -> float:
    """Return the estimated real-world tempo of ``audio_path`` in BPM."""

    import librosa

    y, sr = librosa.load(str(audio_path), sr=None, mono=True)
    tempo, _beats = librosa.beat.beat_track(y=y, sr=sr)
    if hasattr(tempo, "item"):
        tempo = tempo.item()
    elif isinstance(tempo, np.ndarray):
        tempo = float(tempo.flat[0])
    return float(tempo)
