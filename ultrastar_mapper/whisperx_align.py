"""Optional WhisperX word alignment on an existing vocal stem."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable

from .transcribe import TranscribedSegment, TranscribedWord

logger = logging.getLogger(__name__)


def transcribe_with_whisperx(
    audio_path: str | Path,
    *,
    model_size: str,
    language: str | None,
    on_progress: Callable[[str], None] | None = None,
) -> list[TranscribedSegment]:
    """Run WhisperX when installed; raise ImportError otherwise."""

    import whisperx

    def _say(message: str) -> None:
        if on_progress is not None:
            on_progress(message)
        logger.info(message)

    device = "cuda"
    try:
        import torch

        if not torch.cuda.is_available():
            device = "cpu"
    except ImportError:
        device = "cpu"

    _say(f"[whisperx] loading model={model_size} device={device}")
    model = whisperx.load_model(model_size, device=device, compute_type="float16" if device == "cuda" else "int8")
    audio = whisperx.load_audio(str(audio_path))
    result = model.transcribe(audio, language=language)
    lang = language or result.get("language")
    _say(f"[whisperx] aligning words language={lang}")
    align_model, metadata = whisperx.load_align_model(language_code=lang, device=device)
    aligned = whisperx.align(
        result["segments"],
        align_model,
        metadata,
        audio,
        device,
        return_char_alignments=False,
    )

    segments: list[TranscribedSegment] = []
    for seg in aligned.get("segments", []):
        words: list[TranscribedWord] = []
        for w in seg.get("words") or []:
            text = str(w.get("word") or "").strip()
            if not text:
                continue
            start = float(w.get("start") or 0.0)
            end = float(w.get("end") or start)
            score = float(w.get("score") or 0.0)
            words.append(
                TranscribedWord(
                    text=text,
                    start=start,
                    end=end,
                    confidence=score,
                )
            )
        if not words:
            continue
        segments.append(
            TranscribedSegment(
                text=seg.get("text", "").strip(),
                start=float(seg.get("start") or words[0].start),
                end=float(seg.get("end") or words[-1].end),
                words=words,
            )
        )
    return segments
