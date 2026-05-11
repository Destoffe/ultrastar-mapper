"""Word-level speech-to-text using ``faster-whisper``.

We run Whisper with ``word_timestamps=True`` so that each transcribed word
comes with the start/end times we need to lay it on the karaoke beat grid.

The voice-activity-detection (VAD) filter is enabled by default, which both
makes Whisper much more reliable on long musical passages and gives us natural
silences between phrases that we later use to insert ``-`` line breaks.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal

logger = logging.getLogger(__name__)

WhisperPreset = Literal["fast", "balanced", "adlib"]


@dataclass(frozen=True)
class WhisperSettings:
    model_size: str
    min_word_probability: float
    min_silence_duration_ms: int
    intro_relax_seconds: float
    intro_min_word_probability: float


_PRESETS: dict[WhisperPreset, WhisperSettings] = {
    "fast": WhisperSettings(
        model_size="base",
        min_word_probability=0.35,
        min_silence_duration_ms=700,
        intro_relax_seconds=0.0,
        intro_min_word_probability=0.35,
    ),
    "balanced": WhisperSettings(
        model_size="small",
        min_word_probability=0.3,
        min_silence_duration_ms=700,
        intro_relax_seconds=60.0,
        intro_min_word_probability=0.22,
    ),
    "adlib": WhisperSettings(
        model_size="medium",
        min_word_probability=0.25,
        min_silence_duration_ms=500,
        intro_relax_seconds=60.0,
        intro_min_word_probability=0.15,
    ),
}


def resolve_whisper_settings(
    preset: WhisperPreset = "balanced",
    *,
    model_size: str | None = None,
) -> WhisperSettings:
    settings = _PRESETS.get(preset, _PRESETS["balanced"])
    if model_size:
        return WhisperSettings(
            model_size=model_size,
            min_word_probability=settings.min_word_probability,
            min_silence_duration_ms=settings.min_silence_duration_ms,
            intro_relax_seconds=settings.intro_relax_seconds,
            intro_min_word_probability=settings.intro_min_word_probability,
        )
    return settings


@dataclass
class TranscribedWord:
    text: str
    start: float
    end: float
    confidence: float = 0.0


@dataclass
class TranscribedSegment:
    text: str
    start: float
    end: float
    words: list[TranscribedWord]


def transcribe(
    audio_path: str | Path,
    *,
    model_size: str = "small",
    language: str | None = None,
    device: str = "auto",
    compute_type: str = "auto",
    beam_size: int = 5,
    min_word_probability: float = 0.3,
    min_silence_duration_ms: int = 700,
    intro_relax_seconds: float = 60.0,
    intro_min_word_probability: float | None = None,
    whisper_preset: WhisperPreset = "balanced",
    use_whisperx: bool = False,
    on_progress: Callable[[str], None] | None = None,
) -> list[TranscribedSegment]:
    """Transcribe ``audio_path`` and return segments with word-level timing.

    Whisper is invoked with ``condition_on_previous_text=False`` because
    self-conditioning is the main source of "the further we get into the
    song, the weirder the lyrics" drift: one bad segment will steer every
    following segment. Words with confidence below ``min_word_probability``
    are dropped on the assumption that they are background-vocal pickups or
    hallucinations.

    If ``on_progress`` is provided it is called once with a load message,
    once with the detected language, and once per recognized segment with a
    line like ``[whisper 42%] 1:23 -> "kläderna är dyra"`` so callers can
    display live progress while Whisper streams its output.
    """

    settings = resolve_whisper_settings(whisper_preset, model_size=model_size)
    model_size = settings.model_size
    min_word_probability = settings.min_word_probability
    min_silence_duration_ms = settings.min_silence_duration_ms
    intro_relax_seconds = settings.intro_relax_seconds
    intro_min_word_probability = (
        intro_min_word_probability
        if intro_min_word_probability is not None
        else settings.intro_min_word_probability
    )

    if use_whisperx:
        try:
            from .whisperx_align import transcribe_with_whisperx

            return transcribe_with_whisperx(
                audio_path,
                model_size=model_size,
                language=language,
                on_progress=on_progress,
            )
        except ImportError as err:
            _emit(
                on_progress,
                f"[whisperx] unavailable ({err}); falling back to faster-whisper",
            )

    from faster_whisper import WhisperModel

    if device == "auto":
        device = _detect_device()
    if compute_type == "auto":
        compute_type = "float16" if device == "cuda" else "int8"

    _emit(
        on_progress,
        f"[whisper] loading model={model_size} device={device} compute={compute_type}",
    )
    logger.info(
        "Loading faster-whisper model=%s device=%s compute_type=%s",
        model_size,
        device,
        compute_type,
    )
    model = WhisperModel(model_size, device=device, compute_type=compute_type)

    segments_iter, info = model.transcribe(
        str(audio_path),
        language=language,
        word_timestamps=True,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": min_silence_duration_ms},
        beam_size=beam_size,
        condition_on_previous_text=False,
    )
    duration = float(getattr(info, "duration", 0.0) or 0.0)
    _emit(
        on_progress,
        f"[whisper] language={info.language} "
        f"prob={info.language_probability:.2f} duration={duration:.1f}s",
    )
    logger.info(
        "Whisper detected language=%s probability=%.2f",
        info.language,
        info.language_probability,
    )

    segments: list[TranscribedSegment] = []
    for s in segments_iter:
        if on_progress is not None:
            pct = ""
            if duration > 0:
                pct = f" {min(100, int(100 * float(s.end) / duration))}%"
            _emit(
                on_progress,
                f"[whisper{pct}] {_format_ts(float(s.start))} -> "
                f"{_format_ts(float(s.end))} {s.text.strip()!r}",
            )
        words: list[TranscribedWord] = []
        if not s.words:
            continue
        for w in s.words:
            text = (w.word or "").strip()
            if not text:
                continue
            confidence = float(getattr(w, "probability", 0.0) or 0.0)
            threshold = min_word_probability
            if intro_relax_seconds > 0 and float(w.start) <= intro_relax_seconds:
                threshold = min(threshold, intro_min_word_probability)
            if confidence < threshold:
                continue
            words.append(
                TranscribedWord(
                    text=text,
                    start=float(w.start),
                    end=float(w.end),
                    confidence=confidence,
                )
            )
        if not words:
            continue
        segments.append(
            TranscribedSegment(
                text=s.text.strip(),
                start=float(s.start),
                end=float(s.end),
                words=words,
            )
        )

    if on_progress is not None and duration > 0:
        _emit(on_progress, f"[whisper 100%] {len(segments)} segments")

    return segments


def _emit(callback: Callable[[str], None] | None, message: str) -> None:
    if callback is None:
        return
    try:
        callback(message)
    except Exception:
        logger.debug("on_progress callback raised", exc_info=True)


def _format_ts(seconds: float) -> str:
    if seconds < 0:
        seconds = 0.0
    minutes = int(seconds // 60)
    rest = seconds - minutes * 60
    return f"{minutes}:{rest:05.2f}"


def _detect_device() -> str:
    try:
        import torch

        if torch.cuda.is_available():
            return "cuda"
    except ImportError:
        pass
    return "cpu"


def segments_to_json(segments: list[TranscribedSegment]) -> list[dict]:
    """Serialize Whisper segments for reuse during lyric re-alignment."""

    return [
        {
            "text": seg.text,
            "start": seg.start,
            "end": seg.end,
            "words": [
                {
                    "text": word.text,
                    "start": word.start,
                    "end": word.end,
                    "confidence": word.confidence,
                }
                for word in seg.words
            ],
        }
        for seg in segments
    ]


def segments_from_json(payload: list[dict]) -> list[TranscribedSegment]:
    """Restore :class:`TranscribedSegment` objects from cached JSON."""

    segments: list[TranscribedSegment] = []
    for item in payload:
        words = [
            TranscribedWord(
                text=str(word["text"]),
                start=float(word["start"]),
                end=float(word["end"]),
                confidence=float(word.get("confidence", 0.0)),
            )
            for word in item.get("words", [])
        ]
        segments.append(
            TranscribedSegment(
                text=str(item.get("text", "")),
                start=float(item.get("start", words[0].start if words else 0.0)),
                end=float(item.get("end", words[-1].end if words else 0.0)),
                words=words,
            )
        )
    return segments
