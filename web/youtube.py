"""Thin wrapper around `yt-dlp` for searching and downloading from YouTube.

We invoke ``yt-dlp`` as a subprocess (the same pattern the mapper uses for
demucs in :mod:`ultrastar_mapper.separate`). This keeps memory bounded, lets
us redirect output line-by-line into the job log, and avoids pulling yt-dlp's
internals into the main process.

The Python package is *also* a dependency, but we don't import its API here:
we only require the ``yt-dlp`` console entry point to be installed in the
same environment so the subprocess call resolves.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

logger = logging.getLogger(__name__)


class YoutubeError(RuntimeError):
    """Raised when yt-dlp fails or its output cannot be parsed."""


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SearchResult:
    video_id: str
    title: str
    channel: str
    duration: int | None
    thumbnail: str | None
    url: str

    def to_dict(self) -> dict:
        return {
            "video_id": self.video_id,
            "title": self.title,
            "channel": self.channel,
            "duration": self.duration,
            "thumbnail": self.thumbnail,
            "url": self.url,
        }


def search(query: str, *, limit: int = 10, timeout_s: float = 60.0) -> list[SearchResult]:
    """Run ``ytsearch{limit}:<query>`` via yt-dlp and parse the JSON results."""

    if not query.strip():
        return []
    limit = max(1, min(int(limit), 50))

    cmd = [
        *_yt_dlp_cmd(),
        f"ytsearch{limit}:{query}",
        "--flat-playlist",
        "--dump-json",
        "--no-warnings",
        "--no-playlist",
    ]
    logger.info("yt-dlp search: %s", " ".join(cmd))

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            check=False,
        )
    except FileNotFoundError as err:
        raise YoutubeError(
            "yt-dlp is not installed. `pip install -r requirements-web.txt`."
        ) from err
    except subprocess.TimeoutExpired as err:
        raise YoutubeError(f"yt-dlp search timed out after {timeout_s:.0f}s") from err

    if proc.returncode != 0:
        raise YoutubeError(
            f"yt-dlp search failed (exit {proc.returncode}): {proc.stderr.strip()}"
        )

    return list(_parse_search_lines(proc.stdout.splitlines()))


def _parse_search_lines(lines: Iterable[str]) -> Iterable[SearchResult]:
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        video_id = entry.get("id")
        if not video_id:
            continue
        thumbnails = entry.get("thumbnails") or []
        thumb = None
        if isinstance(thumbnails, list) and thumbnails:
            thumb = thumbnails[-1].get("url")
        thumb = thumb or entry.get("thumbnail")
        yield SearchResult(
            video_id=str(video_id),
            title=str(entry.get("title") or ""),
            channel=str(
                entry.get("channel") or entry.get("uploader") or entry.get("playlist_uploader") or ""
            ),
            duration=_safe_int(entry.get("duration")),
            thumbnail=thumb,
            url=str(entry.get("webpage_url") or entry.get("url") or f"https://www.youtube.com/watch?v={video_id}"),
        )


# ---------------------------------------------------------------------------
# Download
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DownloadResult:
    audio_path: Path
    video_path: Path | None
    cover_path: Path | None
    metadata: dict


def download(
    video_id: str,
    out_dir: Path | str,
    *,
    download_video: bool = True,
    download_cover: bool = True,
    on_log: Callable[[str], None] | None = None,
    timeout_s: float = 1800.0,
) -> DownloadResult:
    """Download audio (and optionally video + cover) for ``video_id``.

    The files are saved under ``out_dir`` with deterministic basenames:
    ``audio.<ext>``, ``video.<ext>``, ``cover.<ext>``. The yt-dlp metadata
    dump is parsed and returned so the caller can fill in title / artist
    fields without a second network round-trip.
    """

    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    metadata = _dump_metadata(video_id, timeout_s=timeout_s)

    audio_path = _run_audio_download(
        video_id, out_dir, on_log=on_log, timeout_s=timeout_s
    )

    video_path: Path | None = None
    if download_video:
        try:
            video_path = _run_video_download(
                video_id, out_dir, on_log=on_log, timeout_s=timeout_s
            )
        except YoutubeError as err:
            logger.warning("Video download failed (%s) - continuing without #VIDEO.", err)
            if on_log:
                on_log(f"[warn] video download failed: {err}")

    cover_path: Path | None = None
    if download_cover:
        try:
            cover_path = _run_cover_download(
                video_id, out_dir, on_log=on_log, timeout_s=timeout_s
            )
        except YoutubeError as err:
            logger.warning("Cover download failed (%s) - continuing without #COVER.", err)
            if on_log:
                on_log(f"[warn] cover download failed: {err}")

    return DownloadResult(
        audio_path=audio_path,
        video_path=video_path,
        cover_path=cover_path,
        metadata=metadata,
    )


def _dump_metadata(video_id: str, *, timeout_s: float) -> dict:
    cmd = [
        *_yt_dlp_cmd(),
        "--no-warnings",
        "--skip-download",
        "--dump-single-json",
        _video_url(video_id),
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            check=False,
        )
    except FileNotFoundError as err:
        raise YoutubeError("yt-dlp not installed.") from err
    except subprocess.TimeoutExpired as err:
        raise YoutubeError("yt-dlp metadata dump timed out") from err
    if proc.returncode != 0:
        raise YoutubeError(
            f"yt-dlp metadata dump failed (exit {proc.returncode}): {proc.stderr.strip()}"
        )
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as err:
        raise YoutubeError("yt-dlp returned invalid JSON metadata") from err


def _run_audio_download(
    video_id: str,
    out_dir: Path,
    *,
    on_log: Callable[[str], None] | None,
    timeout_s: float,
) -> Path:
    template = str(out_dir / "audio.%(ext)s")
    cmd = [
        *_yt_dlp_cmd(),
        "-f",
        "bestaudio/best",
        "-x",
        "--audio-format",
        "mp3",
        "--audio-quality",
        "0",
        "--no-playlist",
        "--no-warnings",
        "--newline",
        "-o",
        template,
        _video_url(video_id),
    ]
    _stream_subprocess(cmd, on_log=on_log, timeout_s=timeout_s, label="audio")
    audio = _first_existing_file(out_dir, "audio.*")
    if audio is None:
        raise YoutubeError("yt-dlp finished but no audio file was produced")
    return audio


def _run_video_download(
    video_id: str,
    out_dir: Path,
    *,
    on_log: Callable[[str], None] | None,
    timeout_s: float,
) -> Path:
    template = str(out_dir / "video.%(ext)s")
    cmd = [
        *_yt_dlp_cmd(),
        "-f",
        "bestvideo*+bestaudio/best",
        "--merge-output-format",
        "mp4",
        "--no-playlist",
        "--no-warnings",
        "--newline",
        "-o",
        template,
        _video_url(video_id),
    ]
    _stream_subprocess(cmd, on_log=on_log, timeout_s=timeout_s, label="video")
    video = _first_existing_file(out_dir, "video.*")
    if video is None:
        raise YoutubeError("yt-dlp finished but no video file was produced")
    return video


def _run_cover_download(
    video_id: str,
    out_dir: Path,
    *,
    on_log: Callable[[str], None] | None,
    timeout_s: float,
) -> Path:
    template = str(out_dir / "cover.%(ext)s")
    cmd = [
        *_yt_dlp_cmd(),
        "--skip-download",
        "--write-thumbnail",
        "--convert-thumbnails",
        "jpg",
        "--no-playlist",
        "--no-warnings",
        "-o",
        template,
        _video_url(video_id),
    ]
    _stream_subprocess(cmd, on_log=on_log, timeout_s=timeout_s, label="cover")
    cover = _first_existing_file(out_dir, "cover.*")
    if cover is None:
        raise YoutubeError("yt-dlp finished but no cover image was produced")
    return cover


# ---------------------------------------------------------------------------
# Subprocess helpers
# ---------------------------------------------------------------------------


def _stream_subprocess(
    cmd: list[str],
    *,
    on_log: Callable[[str], None] | None,
    timeout_s: float,
    label: str,
) -> None:
    """Run ``cmd`` and forward each stdout/stderr line to ``on_log``."""

    logger.info("yt-dlp %s: %s", label, " ".join(cmd))
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
    except FileNotFoundError as err:
        raise YoutubeError("yt-dlp not installed.") from err

    assert proc.stdout is not None
    try:
        for raw in proc.stdout:
            line = raw.rstrip()
            if not line:
                continue
            if on_log:
                on_log(line)
            else:
                logger.debug("yt-dlp %s | %s", label, line)
        proc.wait(timeout=timeout_s)
    except subprocess.TimeoutExpired as err:
        proc.kill()
        raise YoutubeError(f"yt-dlp {label} download timed out") from err

    if proc.returncode != 0:
        raise YoutubeError(f"yt-dlp {label} failed (exit {proc.returncode})")


def _yt_dlp_cmd() -> list[str]:
    """Return the command prefix to invoke yt-dlp.

    Prefer the python module form so we always pick up the version installed
    in the current venv, falling back to a ``yt-dlp`` executable on PATH.
    """

    return [sys.executable, "-m", "yt_dlp"]


def _video_url(video_id: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]{6,20}", video_id):
        raise YoutubeError(f"refusing suspicious video id: {video_id!r}")
    return f"https://www.youtube.com/watch?v={video_id}"


def _first_existing_file(folder: Path, pattern: str) -> Path | None:
    candidates = sorted(folder.glob(pattern))
    for path in candidates:
        if path.is_file():
            return path
    return None


def _safe_int(value: object) -> int | None:
    try:
        if value is None:
            return None
        return int(value)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Diagnostics
# ---------------------------------------------------------------------------


def yt_dlp_available() -> bool:
    """Return ``True`` when ``yt-dlp`` can be invoked in the current env."""

    if shutil.which("yt-dlp") is not None:
        return True
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "yt_dlp", "--version"],
            capture_output=True,
            text=True,
            timeout=15,
            env=os.environ,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == 0
