"""Vocal / instrumental separation using `demucs`.

This step is optional but greatly improves both the speech-recognition and the
pitch-detection results, because both stages can then operate on the isolated
vocal stem without having to fight against drums, bass and guitars.

Demucs is invoked via its CLI in a subprocess to keep memory usage bounded and
to avoid pulling its torch graph into the main process when we don't need it.
"""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

from ._ffmpeg import augment_path_env, find_ffmpeg_shared_dir

logger = logging.getLogger(__name__)


class SeparationError(RuntimeError):
    """Raised when vocal separation fails for any reason."""


def separate_vocals(
    audio_path: str | Path,
    work_dir: str | Path,
    *,
    model: str = "htdemucs",
    on_log: Callable[[str], None] | None = None,
) -> Path:
    """Run demucs and return the path to the resulting vocal stem (.wav).

    Parameters
    ----------
    audio_path:
        The mixed audio file (mp3, wav, m4a, ...).
    work_dir:
        A directory that will hold demucs' output tree.
    model:
        Demucs model name. ``htdemucs`` is the default 4-stem hybrid model and
        works well for most popular music.
    """

    audio_path = Path(audio_path).resolve()
    work_dir = Path(work_dir).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)

    try:
        import demucs  # noqa: F401  (just an import test)
    except ImportError as err:
        raise SeparationError(
            "demucs is not installed. Either `pip install demucs` or run the "
            "pipeline with --no-separate to skip vocal isolation."
        ) from err

    cmd = [
        sys.executable,
        "-m",
        "demucs",
        "--two-stems=vocals",
        "-n",
        model,
        "-o",
        str(work_dir),
        str(audio_path),
    ]
    logger.info("Running demucs: %s", " ".join(cmd))

    ffmpeg_dir = find_ffmpeg_shared_dir()
    if ffmpeg_dir is None and sys.platform == "win32":
        logger.warning(
            "Could not locate the FFmpeg *shared* build (avcodec-*.dll). "
            "torchaudio>=2.8 / torchcodec needs it to decode mp3 etc. "
            "On Windows install it with `winget install Gyan.FFmpeg.Shared`."
        )
    elif ffmpeg_dir is not None:
        logger.debug("Using FFmpeg shared DLLs from %s", ffmpeg_dir)

    env = augment_path_env()
    try:
        _run_demucs_streaming(cmd, env=env, on_log=on_log)
    except subprocess.CalledProcessError as err:
        raise SeparationError(f"demucs failed with exit code {err.returncode}") from err

    vocals = work_dir / model / audio_path.stem / "vocals.wav"
    if not vocals.is_file():
        # Demucs sometimes lowercases or alters the stem dir name on edge
        # cases; do a small search before giving up.
        candidates = list(work_dir.rglob("vocals.wav"))
        if not candidates:
            raise SeparationError(
                f"demucs did not produce a vocals.wav under {work_dir}"
            )
        vocals = candidates[0]

    logger.info("Vocal stem: %s", vocals)
    return vocals


def cleanup_work_dir(work_dir: str | Path) -> None:
    """Remove a previously created demucs work directory if it exists."""
    work_dir = Path(work_dir)
    if work_dir.is_dir():
        shutil.rmtree(work_dir, ignore_errors=True)


# Matches a tqdm-style progress bar line like ``  42%|####  | 1.2/3.0 [...]``.
_TQDM_RE = re.compile(r"\s*\d+%\|")


def _run_demucs_streaming(
    cmd: list[str],
    *,
    env: dict[str, str],
    on_log: Callable[[str], None] | None,
) -> None:
    """Run ``cmd`` and forward output lines, throttling tqdm progress updates."""

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        env=env,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    assert proc.stdout is not None

    last_progress_at = 0.0
    last_progress_text = ""
    try:
        while True:
            chunk = proc.stdout.readline()
            if chunk == "" and proc.poll() is not None:
                break
            if not chunk:
                continue
            # Demucs / tqdm uses '\r' to overwrite the same line. Split on
            # both '\r' and '\n' so we see the *latest* update of each bar.
            for raw in chunk.replace("\r", "\n").split("\n"):
                line = raw.rstrip()
                if not line:
                    continue
                if _TQDM_RE.match(line):
                    now = time.monotonic()
                    last_progress_text = f"[demucs] {line.strip()}"
                    if now - last_progress_at >= 1.5:
                        last_progress_at = now
                        _emit(on_log, last_progress_text)
                else:
                    _emit(on_log, f"[demucs] {line}")
    finally:
        proc.wait()
        # If the very last progress update was throttled away, surface it now
        # so users see "100%" instead of stopping at 80%.
        if last_progress_text and time.monotonic() - last_progress_at >= 0.05:
            _emit(on_log, last_progress_text)
        if proc.returncode != 0:
            raise subprocess.CalledProcessError(proc.returncode, cmd)


def _emit(callback: Callable[[str], None] | None, message: str) -> None:
    if callback is not None:
        try:
            callback(message)
        except Exception:  # never let logging crash the pipeline
            logger.debug("on_log callback raised", exc_info=True)
    else:
        logger.info(message)
