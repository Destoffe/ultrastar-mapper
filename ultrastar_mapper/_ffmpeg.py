"""Locate FFmpeg shared DLLs (Windows) and make them visible to torchcodec.

torchaudio >= 2.8 delegates audio decoding to ``torchcodec``, which in turn
loads ``libtorchcodec_coreN.dll``. That DLL has hard runtime dependencies on
the FFmpeg shared libraries (``avcodec-NN.dll``, ``avformat-NN.dll``,
``avutil-NN.dll``, ``swresample-NN.dll``, ``swscale-NN.dll``).

The default winget package ``Gyan.FFmpeg`` is a **static** build that only
ships ``ffmpeg.exe`` / ``ffprobe.exe`` / ``ffplay.exe`` and **no DLLs**, which
makes torchcodec fail with::

    Could not load libtorchcodec ...
    FileNotFoundError: Could not find module 'libtorchcodec_core8.dll'
    (or one of its dependencies).

The user therefore needs the shared build (``Gyan.FFmpeg.Shared``). On
Windows that lives somewhere like::

    %LOCALAPPDATA%\\Microsoft\\WinGet\\Packages\\Gyan.FFmpeg.Shared_*\\
        ffmpeg-X.Y.Z-full_build-shared\\bin\\

This module locates that folder and:

* registers it via :func:`os.add_dll_directory` so torchcodec can find the
  FFmpeg DLLs from inside this Python process, and
* exposes :func:`augment_path_env` to push the same folder onto the ``PATH``
  of any child process we spawn (e.g. ``python -m demucs``).

It's a no-op on non-Windows platforms.
"""

from __future__ import annotations

import os
import sys
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def find_ffmpeg_shared_dir() -> Path | None:
    """Return the folder containing ``avcodec-*.dll`` (or ``None``)."""

    if sys.platform != "win32":
        return None

    candidates: list[Path] = []

    for env_var in ("FFMPEG_DIR", "FFMPEG_HOME", "FFMPEG_BIN"):
        value = os.environ.get(env_var)
        if value:
            candidates.append(Path(value))
            candidates.append(Path(value) / "bin")

    for entry in os.environ.get("PATH", "").split(os.pathsep):
        if entry:
            candidates.append(Path(entry))

    local_appdata = os.environ.get("LOCALAPPDATA")
    if local_appdata:
        winget_root = Path(local_appdata) / "Microsoft" / "WinGet" / "Packages"
        if winget_root.is_dir():
            for pkg in winget_root.glob("Gyan.FFmpeg.Shared*"):
                for build in pkg.glob("ffmpeg-*-full_build-shared"):
                    candidates.append(build / "bin")

    for cand in candidates:
        try:
            if not cand.is_dir():
                continue
        except OSError:
            continue
        if any(cand.glob("avcodec-*.dll")):
            return cand
    return None


@lru_cache(maxsize=1)
def register_dll_directory() -> Path | None:
    """Add the FFmpeg shared dir to the in-process DLL search path."""

    folder = find_ffmpeg_shared_dir()
    if folder is None:
        return None
    add = getattr(os, "add_dll_directory", None)
    if add is not None:
        try:
            add(str(folder))
        except (FileNotFoundError, OSError):
            return None
    return folder


def augment_path_env(env: dict[str, str] | None = None) -> dict[str, str]:
    """Return a copy of ``env`` with FFmpeg's shared bin prepended to PATH.

    Pass the result to :func:`subprocess.run` / :func:`subprocess.Popen` so
    the child process can find FFmpeg DLLs even when the parent shell hasn't
    refreshed its PATH yet.
    """

    base = dict(os.environ if env is None else env)
    folder = find_ffmpeg_shared_dir()
    if folder is None:
        return base
    folder_str = str(folder)
    current = base.get("PATH", "")
    if folder_str.lower() not in current.lower():
        base["PATH"] = (
            folder_str + (os.pathsep + current if current else "")
        )
    return base
