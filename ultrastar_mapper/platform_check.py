"""Runtime capability checks for local ML / FFmpeg dependencies."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class PlatformCheck:
    name: str
    ok: bool
    detail: str


@dataclass
class PlatformReport:
    checks: list[PlatformCheck] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "ok": all(c.ok for c in self.checks),
            "checks": [
                {"name": c.name, "ok": c.ok, "detail": c.detail}
                for c in self.checks
            ],
        }


def run_platform_checks() -> PlatformReport:
    report = PlatformReport()
    report.checks.append(_check_ffmpeg())
    report.checks.append(_check_torchcodec())
    report.checks.append(_check_demucs())
    report.checks.append(_check_cuda())
    report.checks.append(_check_whisperx())
    return report


def _check_ffmpeg() -> PlatformCheck:
    import shutil
    import sys

    try:
        if sys.platform != "win32":
            path = shutil.which("ffmpeg")
            if path:
                return PlatformCheck("ffmpeg", True, path)
            return PlatformCheck("ffmpeg", False, "ffmpeg not found on PATH")

        from ._ffmpeg import find_ffmpeg_shared_dir

        path = find_ffmpeg_shared_dir()
        if path:
            return PlatformCheck("ffmpeg_shared", True, str(path))
        return PlatformCheck(
            "ffmpeg_shared",
            False,
            "FFmpeg shared bin not found; install Gyan.FFmpeg.Shared and restart the server.",
        )
    except Exception as err:
        return PlatformCheck("ffmpeg", False, str(err))


def _check_demucs() -> PlatformCheck:
    try:
        import demucs

        version = getattr(demucs, "__version__", "installed")
        return PlatformCheck("demucs", True, str(version))
    except Exception as err:
        return PlatformCheck(
            "demucs",
            False,
            f"{err} (turn off vocal separation in the job form if needed)",
        )


def _check_torchcodec() -> PlatformCheck:
    try:
        from ._ffmpeg import register_dll_directory

        register_dll_directory()
        import torchcodec

        version = getattr(torchcodec, "__version__", "unknown")
        return PlatformCheck("torchcodec", True, str(version))
    except Exception as err:
        return PlatformCheck(
            "torchcodec",
            False,
            f"{err} (Demucs may fall back to the full mix)",
        )


def _check_cuda() -> PlatformCheck:
    try:
        import torch

        if torch.cuda.is_available():
            name = torch.cuda.get_device_name(0)
            return PlatformCheck("cuda", True, name)
        return PlatformCheck("cuda", True, "not available (CPU mode)")
    except Exception as err:
        return PlatformCheck("cuda", False, str(err))


def _check_whisperx() -> PlatformCheck:
    try:
        import whisperx  # noqa: F401

        return PlatformCheck("whisperx", True, "optional alignment backend available")
    except Exception:
        return PlatformCheck(
            "whisperx",
            False,
            "not installed (enable only when pip install whisperx is available)",
        )
