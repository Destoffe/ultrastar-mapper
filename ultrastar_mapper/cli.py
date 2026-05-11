"""Command-line interface: ``python -m ultrastar_mapper <audio>``."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from .pipeline import MapOptions, map_song


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="ultrastar-mapper",
        description=(
            "Generate an UltraStar/Karedi karaoke .txt from an audio file using "
            "Whisper for word-level transcription and pyin for pitch detection."
        ),
    )
    p.add_argument("audio", type=Path, help="Path to the input audio file (.mp3, .wav, .m4a, ...).")
    p.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="Path of the .txt file to write (default: alongside the audio).",
    )
    p.add_argument("-t", "--title", default=None, help="Song title (default: derived from filename).")
    p.add_argument("-a", "--artist", default="Unknown", help="Artist name.")
    p.add_argument(
        "-l",
        "--language",
        default=None,
        help="ISO 639-1 language hint for Whisper (e.g. en, de). Auto-detect if omitted.",
    )

    p.add_argument(
        "--bpm",
        type=float,
        default=None,
        help="Override the BPM written to the file (default: detected from audio).",
    )
    p.add_argument(
        "--gap-ms",
        type=float,
        default=None,
        help="Override #GAP in milliseconds (default: first word's start time).",
    )
    p.add_argument(
        "--phrase-pause",
        type=float,
        default=1.0,
        help="Insert a karaoke line break (-) when there is a silence longer than "
        "this many seconds between two words (default: 1.0).",
    )

    p.add_argument(
        "--whisper-model",
        default="small",
        choices=["tiny", "base", "small", "medium", "large-v2", "large-v3"],
        help="faster-whisper model size. Bigger = better lyrics but much slower (default: small).",
    )
    p.add_argument(
        "--whisper-preset",
        default="balanced",
        choices=["fast", "balanced", "adlib"],
        help="Transcription preset for speed vs ad-lib intros (default: balanced).",
    )
    p.add_argument(
        "--use-whisperx",
        action="store_true",
        help="Use optional WhisperX alignment when installed.",
    )
    p.add_argument(
        "--lyrics-file",
        type=Path,
        default=None,
        help="Path to pasted lyrics (one karaoke line per line).",
    )
    p.add_argument(
        "--syllabify",
        action="store_true",
        help="Split words into syllables when no lyrics file is supplied.",
    )
    p.add_argument(
        "--no-separate",
        action="store_true",
        help="Skip vocal separation. Faster but pitch & lyrics quality will suffer.",
    )
    p.add_argument(
        "--work-dir",
        type=Path,
        default=None,
        help="Directory for intermediate files (vocal stem, etc.).",
    )
    p.add_argument(
        "--no-copy-audio",
        action="store_true",
        help="Don't copy the audio file next to the output .txt.",
    )

    p.add_argument("-v", "--verbose", action="count", default=0, help="-v INFO, -vv DEBUG.")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    _configure_logging(args.verbose)

    audio = args.audio.expanduser().resolve()
    if not audio.is_file():
        print(f"error: audio file not found: {audio}", file=sys.stderr)
        return 1

    output = (args.output or audio.with_suffix(".txt")).expanduser().resolve()
    title = args.title or _humanize(audio.stem)
    lyrics = None
    if args.lyrics_file is not None:
        lyrics_path = args.lyrics_file.expanduser().resolve()
        if not lyrics_path.is_file():
            print(f"error: lyrics file not found: {lyrics_path}", file=sys.stderr)
            return 1
        lyrics = lyrics_path.read_text(encoding="utf-8")

    options = MapOptions(
        title=title,
        artist=args.artist,
        output_path=output,
        language=args.language,
        bpm=args.bpm,
        gap_ms=args.gap_ms,
        whisper_model=args.whisper_model,
        whisper_preset=args.whisper_preset,
        use_whisperx=args.use_whisperx,
        use_vocal_separation=not args.no_separate,
        work_dir=args.work_dir.expanduser().resolve() if args.work_dir else None,
        copy_audio_next_to_txt=not args.no_copy_audio,
        phrase_pause_seconds=args.phrase_pause,
        lyrics=lyrics,
        syllabify=args.syllabify,
    )

    song = map_song(audio, options)

    print(
        f"Wrote {output}\n"
        f"  title:   {song.title}\n"
        f"  artist:  {song.artist}\n"
        f"  bpm:     {song.bpm}\n"
        f"  gap_ms:  {song.gap_ms}\n"
        f"  phrases: {len(song.phrases)}\n"
        f"  notes:   {song.note_count()}"
    )
    return 0


def _configure_logging(verbosity: int) -> None:
    level = (
        logging.DEBUG
        if verbosity >= 2
        else logging.INFO
        if verbosity == 1
        else logging.WARNING
    )
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )


def _humanize(stem: str) -> str:
    return stem.replace("_", " ").replace("-", " ").strip() or "Untitled"


if __name__ == "__main__":
    raise SystemExit(main())
