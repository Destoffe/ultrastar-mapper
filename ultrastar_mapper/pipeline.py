"""End-to-end pipeline that turns an audio file into an UltraStar/Karedi song.

Stages
------

1. **Vocal isolation** (optional, recommended). Run demucs to extract the
   vocal stem. Both transcription and pitch tracking work much better on
   isolated vocals.
2. **Tempo detection**. ``librosa.beat.beat_track`` on the full mix gives us
   the real-world BPM, which becomes the file's ``#BPM`` value.
3. **Word-level transcription**. faster-whisper produces ``(text, start, end)``
   tuples for every word it hears.
4. **Per-word pitch**. ``librosa.pyin`` on the vocal stem; we take the median
   voiced f0 inside each word's time range and convert it to an UltraStar
   pitch (semitones above C4).
5. **Beat quantization**. Word ``start`` / ``end`` seconds are converted to
   integer beats using the song's BPM and a ``#GAP`` derived from the first
   word's onset.
6. **Phrase detection**. Whisper segment boundaries become karaoke line
   breaks (``-`` markers).
7. **Serialize**. Write a Karedi-compatible ``.txt`` next to the audio file.
"""

from __future__ import annotations

import json
import logging
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .lyrics import (
    AlignedWord,
    AlignmentFitReport,
    align,
    alignment_diagnostics,
    assess_alignment_fit,
    build_alignment_summary,
    parse_lyrics,
    write_alignment_debug,
    write_alignment_meta,
    write_alignment_summary,
)
from .pitch import PitchTrace, compute_pitch_trace, estimate_tempo
from .separate import SeparationError, separate_vocals
from .syllabify import SyllableSpan, distribute_interval, split_word
from .transcribe import (
    TranscribedSegment,
    segments_from_json,
    segments_to_json,
    transcribe,
)
from .ultrastar import (
    Note,
    Phrase,
    UltraStarSong,
    hz_to_ultrastar_pitch,
    seconds_to_beats,
)

logger = logging.getLogger(__name__)


@dataclass
class MapOptions:
    """Inputs/knobs for :func:`map_song`."""

    title: str
    artist: str
    output_path: Path
    language: str | None = None
    bpm: float | None = None
    gap_ms: float | None = None
    whisper_model: str = "small"
    use_vocal_separation: bool = True
    work_dir: Path | None = None
    copy_audio_next_to_txt: bool = True
    min_note_duration: int = 1
    phrase_pause_seconds: float = 1.0
    video_path: Path | None = None
    cover_path: Path | None = None
    lyrics: str | None = None
    syllabify: bool = False
    whisper_preset: str = "balanced"
    use_whisperx: bool = False
    extra_headers: dict[str, str] = field(default_factory=dict)


@dataclass
class RealignOptions:
    """Inputs for :func:`realign_song` without repeating vocal separation."""

    title: str
    artist: str
    output_path: Path
    language: str | None = None
    bpm: float | None = None
    gap_ms: float | None = None
    whisper_model: str = "small"
    whisper_preset: str = "balanced"
    use_whisperx: bool = False
    work_dir: Path | None = None
    copy_audio_next_to_txt: bool = False
    min_note_duration: int = 1
    phrase_pause_seconds: float = 1.0
    video_path: Path | None = None
    cover_path: Path | None = None
    lyrics: str | None = None
    syllabify: bool = False
    re_transcribe: bool = False


def map_song(
    audio_path: str | Path,
    options: MapOptions,
    *,
    on_progress: Callable[[str], None] | None = None,
) -> UltraStarSong:
    """Run the full pipeline and write an UltraStar .txt to ``options.output_path``.

    If ``on_progress`` is provided it is invoked with human-readable log
    lines as each phase progresses (vocal separation, tempo, transcription,
    pitch tracking, beat quantization, write). This is the same string that
    is also written via :mod:`logging`, so the web layer can tee it into the
    job log buffer for SSE streaming.
    """

    def _say(message: str) -> None:
        if on_progress is not None:
            try:
                on_progress(message)
            except Exception:
                logger.debug("on_progress callback raised", exc_info=True)
        logger.info(message)

    audio_path = Path(audio_path).resolve()
    if not audio_path.is_file():
        raise FileNotFoundError(audio_path)

    output_path = Path(options.output_path).resolve()
    work_dir = (
        Path(options.work_dir).resolve()
        if options.work_dir
        else output_path.parent / f".{audio_path.stem}_work"
    )
    work_dir.mkdir(parents=True, exist_ok=True)

    # 1. Vocal isolation -----------------------------------------------------
    vocals_path: Path
    if options.use_vocal_separation:
        _say("[1/6] vocal separation (demucs) ...")
        t0 = time.monotonic()
        try:
            vocals_path = separate_vocals(audio_path, work_dir, on_log=on_progress)
            _say(f"[1/6] vocals isolated in {time.monotonic() - t0:.1f}s")
        except SeparationError as err:
            _say(
                f"[1/6] vocal separation failed ({err}) - falling back to the full mix"
            )
            vocals_path = audio_path
    else:
        vocals_path = audio_path
        _say("[1/6] vocal separation skipped")

    # 2. Tempo --------------------------------------------------------------
    if options.bpm is not None:
        bpm = float(options.bpm)
        _say(f"[2/6] using user-supplied BPM={bpm:.2f}")
    else:
        _say("[2/6] tempo detection (librosa) ...")
        t0 = time.monotonic()
        bpm = estimate_tempo(audio_path)
        _say(f"[2/6] detected tempo {bpm:.2f} BPM ({time.monotonic() - t0:.1f}s)")

    # 3. Transcription ------------------------------------------------------
    _say(
        f"[3/6] transcribing preset={options.whisper_preset} "
        f"model={options.whisper_model} whisperx={options.use_whisperx} ..."
    )
    t0 = time.monotonic()
    segments = transcribe(
        vocals_path,
        model_size=options.whisper_model,
        language=options.language,
        whisper_preset=options.whisper_preset,  # type: ignore[arg-type]
        use_whisperx=options.use_whisperx,
        on_progress=on_progress,
    )
    _say(
        f"[3/6] transcription done in {time.monotonic() - t0:.1f}s "
        f"({len(segments)} segments)"
    )
    _persist_work_cache(
        work_dir,
        audio_path=audio_path,
        vocals_path=vocals_path,
        bpm=bpm,
        options=options,
        segments=segments,
    )
    if not segments:
        raise RuntimeError(
            "Whisper produced no transcribed words. Try a larger model "
            "(--whisper-model medium/large-v3) or skip vocal separation."
        )

    # 3.5 Lyric force-alignment (optional) ---------------------------------
    aligned_words: list[AlignedWord]
    first_phrase_word_count: int | None = None
    if options.lyrics and options.lyrics.strip():
        lyric_phrases = parse_lyrics(options.lyrics)
        if not lyric_phrases:
            _say("[3.5/6] pasted lyrics were empty after cleanup - ignoring")
            aligned_words = _aligned_from_whisper(
                segments, options.phrase_pause_seconds
            )
        else:
            first_phrase_word_count = len(lyric_phrases[0].words)
            _say(
                f"[3.5/6] aligning {sum(len(p.words) for p in lyric_phrases)} "
                f"lyric words against {sum(len(s.words) for s in segments)} "
                f"whisper words ..."
            )
            aligned_words = align(segments, lyric_phrases)
            fit = assess_alignment_fit(segments, lyric_phrases, aligned_words)
            interp = sum(1 for w in aligned_words if w.interpolated)
            _say(
                f"[3.5/6] anchored {len(aligned_words) - interp}/"
                f"{len(aligned_words)} words; {interp} interpolated"
            )
            for line in alignment_diagnostics(aligned_words, lyric_phrases, fit=fit):
                _say(line)
            write_alignment_debug(work_dir / "alignment_debug.json", aligned_words)
            write_alignment_meta(work_dir / "alignment_meta.json", aligned_words)
    else:
        aligned_words = _aligned_from_whisper(segments, options.phrase_pause_seconds)

    if not aligned_words:
        raise RuntimeError("No aligned words to write to the karaoke file.")

    # 4. Pitch --------------------------------------------------------------
    _say(f"[4/6] computing pyin pitch trace ...")
    t0 = time.monotonic()
    pitch_trace = compute_pitch_trace(vocals_path)
    _say(f"[4/6] pyin trace done in {time.monotonic() - t0:.1f}s")

    # 5. Beat quantization, syllabification & phrase detection -------------
    lyrics_supplied = bool(options.lyrics and options.lyrics.strip())
    use_syllabify = options.syllabify and not lyrics_supplied
    if lyrics_supplied and options.syllabify:
        _say(
            "[5/6] pasted lyrics keep one note per lyric word; "
            "syllable splitting is disabled"
        )
    syl_label = "syllables" if use_syllabify else "whole words"
    _say(f"[5/6] quantizing onto beat grid ({syl_label}) ...")
    if options.gap_ms is not None:
        gap_ms = float(options.gap_ms)
        _say(f"[5/6] using user-supplied GAP={gap_ms:.0f} ms")
    else:
        gap_seconds = _estimate_gap_seconds(
            aligned_words,
            segments,
            pitch_trace=pitch_trace,
            first_phrase_word_count=first_phrase_word_count,
        )
        gap_ms = gap_seconds * 1000.0
        _say(
            f"[5/6] estimated GAP={gap_ms:.0f} ms "
            f"(first lyric word at {aligned_words[0].start:.2f}s)"
        )
        if lyrics_supplied:
            lyric_phrases_for_diag = parse_lyrics(options.lyrics or "")
            fit = assess_alignment_fit(segments, lyric_phrases_for_diag, aligned_words)
            for line in alignment_diagnostics(
                aligned_words,
                lyric_phrases_for_diag,
                gap_seconds=gap_seconds,
                bpm=bpm,
                fit=fit,
            ):
                _say(line)
            write_alignment_summary(
                work_dir / "alignment_summary.json",
                build_alignment_summary(
                    aligned_words,
                    lyric_phrases_for_diag,
                    gap_seconds=gap_seconds,
                    gap_ms=gap_ms,
                    bpm=bpm,
                    fit=fit,
                ),
            )

    phrases = _build_phrases_from_aligned(
        aligned_words=aligned_words,
        pitch_trace=pitch_trace,
        bpm=bpm,
        gap_ms=gap_ms,
        min_note_duration=options.min_note_duration,
        syllabify=use_syllabify,
        language=options.language,
    )

    # 6. Serialize ----------------------------------------------------------
    _say(f"[6/6] writing {output_path.name} ...")
    if options.copy_audio_next_to_txt:
        target = output_path.parent / audio_path.name
        if target.resolve() != audio_path:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(audio_path, target)

    video_filename = _resolve_companion(options.video_path, output_path, options.copy_audio_next_to_txt)
    cover_filename = _resolve_companion(options.cover_path, output_path, options.copy_audio_next_to_txt)

    song = UltraStarSong(
        title=options.title,
        artist=options.artist,
        audio_filename=audio_path.name,
        bpm=round(bpm, 3),
        gap_ms=round(gap_ms, 2),
        language=options.language,
        phrases=phrases,
        video_filename=video_filename,
        cover_filename=cover_filename,
    )
    song.write(output_path)
    _say(
        f"[6/6] wrote {output_path.name} "
        f"({len(song.phrases)} phrases, {song.note_count()} notes)"
    )
    return song


def realign_song(
    audio_path: str | Path,
    options: RealignOptions,
    *,
    on_progress: Callable[[str], None] | None = None,
) -> UltraStarSong:
    """Re-run lyric alignment (and optionally Whisper) using cached work artifacts."""

    def _say(message: str) -> None:
        if on_progress is not None:
            try:
                on_progress(message)
            except Exception:
                logger.debug("on_progress callback raised", exc_info=True)
        logger.info(message)

    audio_path = Path(audio_path).resolve()
    if not audio_path.is_file():
        raise FileNotFoundError(audio_path)

    output_path = Path(options.output_path).resolve()
    work_dir = (
        Path(options.work_dir).resolve()
        if options.work_dir
        else output_path.parent / f".{audio_path.stem}_work"
    )
    work_dir.mkdir(parents=True, exist_ok=True)
    cache = _load_work_cache(work_dir)

    vocals_path = _resolve_cached_path(work_dir, cache.get("vocals_path")) or audio_path
    if options.bpm is not None:
        bpm = float(options.bpm)
        _say(f"[realign] using user-supplied BPM={bpm:.2f}")
    elif cache.get("bpm") is not None:
        bpm = float(cache["bpm"])
        _say(f"[realign] reusing cached BPM={bpm:.2f}")
    else:
        _say("[realign] tempo detection (librosa) ...")
        bpm = estimate_tempo(audio_path)

    segments: list[TranscribedSegment]
    if options.re_transcribe or not _load_whisper_cache(work_dir):
        _say(
            f"[realign] transcribing preset={options.whisper_preset} "
            f"model={options.whisper_model} whisperx={options.use_whisperx} ..."
        )
        segments = transcribe(
            vocals_path,
            model_size=options.whisper_model,
            language=options.language,
            whisper_preset=options.whisper_preset,  # type: ignore[arg-type]
            use_whisperx=options.use_whisperx,
            on_progress=on_progress,
        )
        _persist_work_cache(
            work_dir,
            audio_path=audio_path,
            vocals_path=vocals_path,
            bpm=bpm,
            options=options,
            segments=segments,
        )
    else:
        _say("[realign] reusing cached Whisper segments")
        segments = _load_whisper_cache(work_dir) or []

    if not segments:
        raise RuntimeError("No Whisper segments available for re-alignment.")

    aligned_words, first_phrase_word_count, lyrics_supplied, fit = _align_words(
        options,
        segments,
        _say,
        work_dir,
    )
    if not aligned_words:
        raise RuntimeError("No aligned words to write to the karaoke file.")

    _say("[realign] computing pyin pitch trace ...")
    pitch_trace = compute_pitch_trace(vocals_path)

    use_syllabify = options.syllabify and not lyrics_supplied
    if options.gap_ms is not None:
        gap_ms = float(options.gap_ms)
        _say(f"[realign] using user-supplied GAP={gap_ms:.0f} ms")
    else:
        gap_seconds = _estimate_gap_seconds(
            aligned_words,
            segments,
            pitch_trace=pitch_trace,
            first_phrase_word_count=first_phrase_word_count,
        )
        gap_ms = gap_seconds * 1000.0
        _say(f"[realign] estimated GAP={gap_ms:.0f} ms")
        if lyrics_supplied:
            lyric_phrases_for_diag = parse_lyrics(options.lyrics or "")
            if fit is None:
                fit = assess_alignment_fit(segments, lyric_phrases_for_diag, aligned_words)
            write_alignment_summary(
                work_dir / "alignment_summary.json",
                build_alignment_summary(
                    aligned_words,
                    lyric_phrases_for_diag,
                    gap_seconds=gap_seconds,
                    gap_ms=gap_ms,
                    bpm=bpm,
                    fit=fit,
                ),
            )

    phrases = _build_phrases_from_aligned(
        aligned_words=aligned_words,
        pitch_trace=pitch_trace,
        bpm=bpm,
        gap_ms=gap_ms,
        min_note_duration=options.min_note_duration,
        syllabify=use_syllabify,
        language=options.language,
    )

    _say(f"[realign] writing {output_path.name} ...")
    video_filename = _resolve_companion(
        options.video_path,
        output_path,
        options.copy_audio_next_to_txt,
    )
    cover_filename = _resolve_companion(
        options.cover_path,
        output_path,
        options.copy_audio_next_to_txt,
    )
    song = UltraStarSong(
        title=options.title,
        artist=options.artist,
        audio_filename=audio_path.name,
        bpm=round(bpm, 3),
        gap_ms=round(gap_ms, 2),
        language=options.language,
        phrases=phrases,
        video_filename=video_filename,
        cover_filename=cover_filename,
    )
    song.write(output_path)
    _say(
        f"[realign] wrote {output_path.name} "
        f"({len(song.phrases)} phrases, {song.note_count()} notes)"
    )
    return song


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _align_words(
    options: MapOptions | RealignOptions,
    segments: list[TranscribedSegment],
    say: Callable[[str], None],
    work_dir: Path,
) -> tuple[list[AlignedWord], int | None, bool, AlignmentFitReport | None]:
    first_phrase_word_count: int | None = None
    fit: AlignmentFitReport | None = None
    lyrics_supplied = bool(options.lyrics and options.lyrics.strip())
    if lyrics_supplied:
        lyric_phrases = parse_lyrics(options.lyrics or "")
        if not lyric_phrases:
            say("[align] pasted lyrics were empty after cleanup - ignoring")
            aligned_words = _aligned_from_whisper(segments, options.phrase_pause_seconds)
            lyrics_supplied = False
        else:
            first_phrase_word_count = len(lyric_phrases[0].words)
            say(
                f"[align] aligning {sum(len(p.words) for p in lyric_phrases)} "
                f"lyric words against {sum(len(s.words) for s in segments)} "
                f"whisper words ..."
            )
            aligned_words = align(segments, lyric_phrases)
            fit = assess_alignment_fit(segments, lyric_phrases, aligned_words)
            interp = sum(1 for w in aligned_words if w.interpolated)
            say(
                f"[align] anchored {len(aligned_words) - interp}/"
                f"{len(aligned_words)} words; {interp} interpolated"
            )
            for line in alignment_diagnostics(aligned_words, lyric_phrases, fit=fit):
                say(line)
            write_alignment_debug(work_dir / "alignment_debug.json", aligned_words)
            write_alignment_meta(work_dir / "alignment_meta.json", aligned_words)
    else:
        aligned_words = _aligned_from_whisper(segments, options.phrase_pause_seconds)
    return aligned_words, first_phrase_word_count, lyrics_supplied, fit


def _persist_work_cache(
    work_dir: Path,
    *,
    audio_path: Path,
    vocals_path: Path,
    bpm: float,
    options: MapOptions | RealignOptions,
    segments: list[TranscribedSegment],
) -> None:
    work_dir.mkdir(parents=True, exist_ok=True)
    (work_dir / "whisper_segments.json").write_text(
        json.dumps(segments_to_json(segments), indent=2),
        encoding="utf-8",
    )
    try:
        vocals_ref = str(vocals_path.relative_to(work_dir))
    except ValueError:
        vocals_ref = str(vocals_path)
    payload = {
        "audio_path": audio_path.name,
        "vocals_path": vocals_ref,
        "bpm": bpm,
        "language": options.language,
        "whisper_model": options.whisper_model,
        "whisper_preset": options.whisper_preset,
        "use_whisperx": options.use_whisperx,
    }
    (work_dir / "work_state.json").write_text(
        json.dumps(payload, indent=2),
        encoding="utf-8",
    )


def _load_work_cache(work_dir: Path) -> dict:
    path = work_dir / "work_state.json"
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def _load_whisper_cache(work_dir: Path) -> list[TranscribedSegment] | None:
    path = work_dir / "whisper_segments.json"
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    return segments_from_json(payload)


def _resolve_cached_path(work_dir: Path, raw: str | None) -> Path | None:
    if not raw:
        return None
    candidate = Path(raw)
    if candidate.is_file():
        return candidate.resolve()
    nested = work_dir / raw
    if nested.is_file():
        return nested.resolve()
    return None


def _estimate_gap_seconds(
    aligned_words: list[AlignedWord],
    whisper_segments: list[TranscribedSegment],
    *,
    pitch_trace: PitchTrace | None = None,
    first_phrase_word_count: int | None = None,
) -> float:
    """Pick a #GAP that lines up with the earliest reliable vocal onset.

    Using only the first aligned lyric word is brittle: Whisper can anchor
    that token late, which pushes beat 0 too far into the song and makes the
    opening phrase look empty or out of sync. We therefore take the minimum
    of several conservative candidates from the first phrase and the early
    Whisper word stream.
    """

    if not aligned_words:
        return 0.0

    phrase_words = aligned_words
    if first_phrase_word_count and first_phrase_word_count > 0:
        phrase_words = aligned_words[:first_phrase_word_count]

    candidates: list[float] = []
    anchored = [w.start for w in phrase_words if not w.interpolated]
    if anchored:
        candidates.extend(anchored)

    whisper_words = [w for s in whisper_segments for w in s.words]
    if whisper_words:
        if anchored:
            first_anchor = min(anchored)
            candidates.extend(
                w.start for w in whisper_words if w.start <= first_anchor + 0.5
            )
        else:
            candidates.append(whisper_words[0].start)

    if pitch_trace is not None:
        onset = pitch_trace.earliest_voiced_onset()
        if onset is not None:
            candidates.append(onset)

    if not candidates:
        return 0.0
    return max(0.0, min(candidates))


def _resolve_companion(
    source: Path | None, output_path: Path, copy_into_output_dir: bool
) -> str | None:
    """Return the basename to write into the song header for a side file.

    If ``copy_into_output_dir`` is true and the file is not already next to
    ``output_path``, copy it there so the resulting song folder is portable.
    Returns ``None`` if ``source`` is missing.
    """

    if source is None:
        return None
    src = Path(source)
    if not src.is_file():
        logger.warning("Companion file %s not found - skipping header.", src)
        return None
    if copy_into_output_dir:
        target = output_path.parent / src.name
        if target.resolve() != src.resolve():
            output_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, target)
    return src.name


def _aligned_from_whisper(
    segments: list[TranscribedSegment],
    phrase_pause_seconds: float,
) -> list[AlignedWord]:
    """Wrap raw Whisper words in :class:`AlignedWord` for the unified path.

    Phrase breaks are inserted at Whisper segment boundaries and at any
    intra-segment silence longer than ``phrase_pause_seconds``.
    """

    flat: list[tuple[str, float, float, bool]] = []  # (text, s, e, break_after)
    for seg_idx, seg in enumerate(segments):
        is_last_seg = seg_idx == len(segments) - 1
        prev_end: float | None = None
        for w_idx, w in enumerate(seg.words):
            break_after = False
            is_last_in_seg = w_idx == len(seg.words) - 1
            if is_last_in_seg and not is_last_seg:
                break_after = True
            flat.append((w.text, w.start, w.end, break_after))
            # If the *next* word in this segment is far away, retroactively
            # mark a break here.
            if (
                prev_end is not None
                and len(flat) >= 2
                and (w.start - prev_end) > phrase_pause_seconds
            ):
                t, s, e, _ = flat[-2]
                flat[-2] = (t, s, e, True)
            prev_end = w.end

    return [
        AlignedWord(text=t, start=s, end=e, phrase_break_after=b, interpolated=False)
        for t, s, e, b in flat
    ]


def _build_phrases_from_aligned(
    *,
    aligned_words: list[AlignedWord],
    pitch_trace: PitchTrace,
    bpm: float,
    gap_ms: float,
    min_note_duration: int,
    syllabify: bool,
    language: str | None,
) -> list[Phrase]:
    """Turn aligned (lyric or whisper) words into UltraStar phrases.

    For each word we either keep it whole or split it into syllables. Each
    resulting segment is then beat-quantized and pitched from the shared
    pyin trace; trailing ``~`` continuation notes inherit the pitch of the
    syllable they extend.
    """

    avg_syllable_dur = _average_syllable_duration(
        aligned_words, language=language, syllabify=syllabify
    )

    phrases: list[Phrase] = []
    current: list[Note] = []
    last_pitch_us = 0
    is_first_in_phrase = True

    for w in aligned_words:
        spans = _word_to_spans(
            w,
            language=language,
            syllabify=syllabify,
            avg_syllable_duration=avg_syllable_dur,
        )

        word_pitch_us: int | None = None  # pitch of the parent word for ~

        for span_idx, span in enumerate(spans):
            start_beat = max(
                0, int(round(seconds_to_beats(span.start, bpm, gap_ms)))
            )
            end_beat = int(round(seconds_to_beats(span.end, bpm, gap_ms)))
            duration = max(min_note_duration, end_beat - start_beat)

            if span.is_continuation and word_pitch_us is not None:
                pitch_us = word_pitch_us
            else:
                f0 = pitch_trace.median_in(span.start, span.end)
                pitch_us = (
                    hz_to_ultrastar_pitch(f0) if f0 is not None else last_pitch_us
                )
                word_pitch_us = pitch_us
            last_pitch_us = pitch_us

            # In UltraStar, a leading space on a note's text marks the start
            # of a new word. Only the FIRST span of each word may have one;
            # subsequent syllables and ~ continuations must not.
            is_word_start = span_idx == 0 and not span.is_continuation
            if is_first_in_phrase or not is_word_start:
                text = span.text
            else:
                text = f" {span.text}"
            current.append(
                Note(start_beat=start_beat, duration=duration, pitch=pitch_us, text=text)
            )
            is_first_in_phrase = False

        if w.phrase_break_after and current:
            phrases.append(Phrase(notes=current))
            current = []
            is_first_in_phrase = True

    if current:
        phrases.append(Phrase(notes=current))
    return phrases


def _word_to_spans(
    word: AlignedWord,
    *,
    language: str | None,
    syllabify: bool,
    avg_syllable_duration: float | None,
) -> list[SyllableSpan]:
    """Split (or not) a single word into time-distributed syllable spans."""

    if not syllabify:
        return [SyllableSpan(text=word.text, start=word.start, end=word.end)]

    parts = split_word(word.text, lang=language)
    return distribute_interval(
        parts,
        word.start,
        word.end,
        avg_syllable_duration=avg_syllable_duration,
    )


def _average_syllable_duration(
    aligned_words: list[AlignedWord],
    *,
    language: str | None,
    syllabify: bool,
) -> float | None:
    """Estimate seconds-per-syllable for held-note detection."""

    if not aligned_words:
        return None
    if not syllabify:
        return None

    total = 0.0
    syllables = 0
    for w in aligned_words:
        dur = max(0.0, w.end - w.start)
        if dur <= 0:
            continue
        n = max(1, len(split_word(w.text, lang=language)))
        total += dur
        syllables += n
    if syllables == 0:
        return None
    return total / syllables
