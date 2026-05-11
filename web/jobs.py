"""In-process job runner with on-disk manifests."""

from __future__ import annotations

import json
import logging
import shutil
import threading
import time
import traceback
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from queue import Queue
from typing import Literal

from ultrastar_mapper.pipeline import MapOptions, RealignOptions, map_song, realign_song
from ultrastar_mapper.parser import parse_ultrastar_file

from .youtube import DownloadResult, download

logger = logging.getLogger(__name__)

JobStatus = Literal["queued", "downloading", "mapping", "done", "error"]
JobKind = Literal["youtube", "local", "import"]


@dataclass
class JobRequest:
    kind: JobKind = "youtube"
    video_id: str = ""
    title: str = ""
    artist: str = ""
    language: str | None = None
    whisper_model: str = "small"
    whisper_preset: str = "balanced"
    use_whisperx: bool = False
    use_vocal_separation: bool = True
    bpm: float | None = None
    gap_ms: float | None = None
    download_video: bool = True
    download_cover: bool = True
    lyrics: str | None = None
    syllabify: bool = False
    local_audio_filename: str | None = None


@dataclass
class JobLog:
    _lines: list[tuple[int, str]] = field(default_factory=list)
    _next_seq: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def append(self, message: str) -> None:
        with self._lock:
            self._lines.append((self._next_seq, message))
            self._next_seq += 1

    def since(self, last_seq: int) -> list[tuple[int, str]]:
        with self._lock:
            return [(seq, msg) for seq, msg in self._lines if seq > last_seq]

    def latest_seq(self) -> int:
        with self._lock:
            return self._next_seq - 1

    def lines(self) -> list[str]:
        with self._lock:
            return [msg for _, msg in self._lines]


@dataclass
class Job:
    id: str
    request: JobRequest
    status: JobStatus = "queued"
    error: str | None = None
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None
    output_dir: Path | None = None
    audio_filename: str | None = None
    video_filename: str | None = None
    cover_filename: str | None = None
    txt_filename: str | None = None
    log: JobLog = field(default_factory=JobLog)
    pending_action: str | None = None
    realign_re_transcribe: bool = False
    _cancel: threading.Event = field(default_factory=threading.Event, repr=False)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "status": self.status,
            "error": self.error,
            "created_at": _iso(self.created_at),
            "started_at": _iso(self.started_at),
            "finished_at": _iso(self.finished_at),
            "request": {
                "kind": self.request.kind,
                "video_id": self.request.video_id,
                "title": self.request.title,
                "artist": self.request.artist,
                "language": self.request.language,
                "whisper_model": self.request.whisper_model,
                "whisper_preset": self.request.whisper_preset,
                "use_whisperx": self.request.use_whisperx,
                "use_vocal_separation": self.request.use_vocal_separation,
                "download_video": self.request.download_video,
                "download_cover": self.request.download_cover,
                "lyrics_supplied": bool(self.request.lyrics and self.request.lyrics.strip()),
                "syllabify": self.request.syllabify,
            },
            "output_dir": str(self.output_dir) if self.output_dir else None,
            "files": {
                "audio": self.audio_filename,
                "video": self.video_filename,
                "cover": self.cover_filename,
                "txt": self.txt_filename,
            },
            "latest_log_seq": self.log.latest_seq(),
            "alignment_summary": read_alignment_summary(self.output_dir),
        }


class JobStore:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir).resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._queue: Queue[Job] = Queue()
        self._load_from_disk()
        self._worker = threading.Thread(target=self._run, name="job-worker", daemon=True)
        self._worker.start()

    def submit(self, request: JobRequest) -> Job:
        job_id = uuid.uuid4().hex[:12]
        job = Job(id=job_id, request=request, output_dir=self.data_dir / job_id)
        with self._lock:
            self._jobs[job_id] = job
        self._save_manifest(job)
        self._queue.put(job)
        return job

    def register_imported(self, job: Job) -> Job:
        with self._lock:
            self._jobs[job.id] = job
        self._save_manifest(job)
        return job

    def realign(
        self,
        job_id: str,
        *,
        lyrics: str | None = None,
        gap_ms: float | None = None,
        bpm: float | None = None,
        whisper_preset: str | None = None,
        whisper_model: str | None = None,
        use_whisperx: bool | None = None,
        re_transcribe: bool = False,
    ) -> Job:
        job = self.get(job_id)
        if job is None:
            raise KeyError(job_id)
        if job.request.kind not in {"youtube", "local"}:
            raise ValueError("only mapped jobs can be re-aligned")
        if not job.audio_filename or job.output_dir is None:
            raise ValueError("job has no mapped audio output")
        if lyrics is not None:
            job.request.lyrics = lyrics or None
        if gap_ms is not None:
            job.request.gap_ms = gap_ms
        if bpm is not None:
            job.request.bpm = bpm
        if whisper_preset is not None:
            job.request.whisper_preset = whisper_preset
        if whisper_model is not None:
            job.request.whisper_model = whisper_model
        if use_whisperx is not None:
            job.request.use_whisperx = use_whisperx
        job.status = "queued"
        job.error = None
        job.finished_at = None
        job.pending_action = "realign"
        job.realign_re_transcribe = re_transcribe
        job._cancel.clear()
        job.log.append("[info] queued lyric re-alignment")
        self._save_manifest(job)
        self._queue.put(job)
        return job

    def retry(self, job_id: str) -> Job:
        job = self.get(job_id)
        if job is None:
            raise KeyError(job_id)
        if job.status != "error":
            raise ValueError("only failed jobs can be retried")
        job.status = "queued"
        job.error = None
        job.finished_at = None
        job.pending_action = None
        job._cancel.clear()
        job.log.append("[info] retrying job")
        self._save_manifest(job)
        self._queue.put(job)
        return job

    def cancel(self, job_id: str) -> Job:
        job = self.get(job_id)
        if job is None:
            raise KeyError(job_id)
        if job.status in {"done", "error"}:
            return job
        job._cancel.set()
        job.status = "error"
        job.error = "cancelled by user"
        job.finished_at = time.time()
        job.log.append("[info] job cancelled")
        self._save_manifest(job)
        return job

    def delete(self, job_id: str) -> None:
        with self._lock:
            job = self._jobs.pop(job_id, None)
        out_dir = self.data_dir / job_id
        if out_dir.is_dir():
            shutil.rmtree(out_dir, ignore_errors=True)

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is not None:
                return job
        return self._load_job(job_id)

    def list(self) -> list[Job]:
        with self._lock:
            for child in self.data_dir.iterdir():
                if not child.is_dir():
                    continue
                job_id = child.name
                if job_id not in self._jobs:
                    loaded = self._load_job(job_id)
                    if loaded is not None:
                        self._jobs[job_id] = loaded
            return sorted(self._jobs.values(), key=lambda j: j.created_at, reverse=True)

    def _load_from_disk(self) -> None:
        for child in self.data_dir.iterdir():
            if not child.is_dir():
                continue
            job = self._load_job(child.name)
            if job is not None:
                self._jobs[job.id] = job

    def _load_job(self, job_id: str) -> Job | None:
        manifest = self.data_dir / job_id / "job.json"
        if not manifest.is_file():
            return None
        try:
            payload = json.loads(manifest.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return None
        request_payload = payload.get("request", {})
        request = JobRequest(
            kind=request_payload.get("kind", "youtube"),
            video_id=request_payload.get("video_id", ""),
            title=request_payload.get("title", ""),
            artist=request_payload.get("artist", ""),
            language=request_payload.get("language"),
            whisper_model=request_payload.get("whisper_model", "small"),
            whisper_preset=request_payload.get("whisper_preset", "balanced"),
            use_whisperx=bool(request_payload.get("use_whisperx", False)),
            use_vocal_separation=bool(request_payload.get("use_vocal_separation", True)),
            bpm=request_payload.get("bpm"),
            gap_ms=request_payload.get("gap_ms"),
            download_video=bool(request_payload.get("download_video", True)),
            download_cover=bool(request_payload.get("download_cover", True)),
            lyrics=request_payload.get("lyrics"),
            syllabify=bool(request_payload.get("syllabify", False)),
            local_audio_filename=request_payload.get("local_audio_filename"),
        )
        job = Job(
            id=job_id,
            request=request,
            status=payload.get("status", "done"),
            error=payload.get("error"),
            created_at=float(payload.get("created_at", time.time())),
            started_at=_float_or_none(payload.get("started_at")),
            finished_at=_float_or_none(payload.get("finished_at")),
            output_dir=self.data_dir / job_id,
            audio_filename=payload.get("audio_filename"),
            video_filename=payload.get("video_filename"),
            cover_filename=payload.get("cover_filename"),
            txt_filename=payload.get("txt_filename"),
        )
        for line in payload.get("log", []):
            job.log.append(str(line))
        return job

    def _save_manifest(self, job: Job) -> None:
        if job.output_dir is None:
            return
        job.output_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "id": job.id,
            "status": job.status,
            "error": job.error,
            "created_at": job.created_at,
            "started_at": job.started_at,
            "finished_at": job.finished_at,
            "request": asdict(job.request),
            "audio_filename": job.audio_filename,
            "video_filename": job.video_filename,
            "cover_filename": job.cover_filename,
            "txt_filename": job.txt_filename,
            "log": job.log.lines(),
        }
        (job.output_dir / "job.json").write_text(
            json.dumps(payload, indent=2),
            encoding="utf-8",
        )

    def _run(self) -> None:
        while True:
            job = self._queue.get()
            try:
                if job.pending_action == "realign":
                    job.pending_action = None
                    self._realign(job)
                else:
                    self._execute(job)
            except Exception as err:
                logger.exception("Job %s crashed: %s", job.id, err)
                job.status = "error"
                job.error = repr(err)
                job.log.append(f"[fatal] {err}\n{traceback.format_exc()}")
                job.finished_at = time.time()
                self._save_manifest(job)

    def _execute(self, job: Job) -> None:
        if job._cancel.is_set():
            return
        job.started_at = time.time()
        out_dir = job.output_dir or (self.data_dir / job.id)
        out_dir.mkdir(parents=True, exist_ok=True)

        if job.request.kind == "import":
            self._execute_import(job, out_dir)
            self._save_manifest(job)
            return

        if job.request.kind == "local":
            self._execute_local(job, out_dir)
            self._save_manifest(job)
            return

        job.status = "downloading"
        job.log.append(f"[info] downloading youtube id {job.request.video_id} ...")
        self._save_manifest(job)
        try:
            dl = download(
                job.request.video_id,
                out_dir,
                download_video=job.request.download_video,
                download_cover=job.request.download_cover,
                on_log=lambda line, log=job.log: log.append(line),
            )
        except Exception as err:
            job.status = "error"
            job.error = f"download failed: {err}"
            job.log.append(f"[error] {job.error}")
            job.finished_at = time.time()
            return

        job.audio_filename = dl.audio_path.name
        job.video_filename = dl.video_path.name if dl.video_path else None
        job.cover_filename = dl.cover_path.name if dl.cover_path else None
        job.log.append(f"[info] downloaded {dl.audio_path.name}")
        self._map_audio(job, out_dir, dl.audio_path, dl.video_path, dl.cover_path, dl)
        self._save_manifest(job)

    def _execute_local(self, job: Job, out_dir: Path) -> None:
        audio_name = job.request.local_audio_filename or job.audio_filename
        if not audio_name:
            job.status = "error"
            job.error = "local job missing audio file"
            job.finished_at = time.time()
            return
        audio_path = out_dir / audio_name
        for _ in range(120):
            if audio_path.is_file():
                break
            time.sleep(0.25)
        if not audio_path.is_file():
            job.status = "error"
            job.error = f"audio file not found: {audio_name}"
            job.finished_at = time.time()
            return
        job.audio_filename = audio_name
        job.log.append(f"[info] using uploaded audio {audio_name}")
        self._map_audio(job, out_dir, audio_path, None, None, None)

    def _execute_import(self, job: Job, out_dir: Path) -> None:
        job.status = "done"
        if not job.txt_filename:
            job.status = "error"
            job.error = "import job missing txt file"
        elif not job.audio_filename:
            job.log.append("[warn] imported txt without audio; editor playback may fail")
        else:
            job.log.append(f"[info] imported {job.txt_filename} for editing")
        job.finished_at = time.time()

    def _map_audio(
        self,
        job: Job,
        out_dir: Path,
        audio_path: Path,
        video_path: Path | None,
        cover_path: Path | None,
        dl: DownloadResult | None,
    ) -> None:
        job.status = "mapping"
        title = job.request.title or (_fallback_title(dl) if dl else audio_path.stem)
        artist = job.request.artist or (_fallback_artist(dl) if dl else "Unknown")
        txt_path = out_dir / f"{_sanitize(title)}.txt"
        options = MapOptions(
            title=title,
            artist=artist,
            output_path=txt_path,
            language=job.request.language,
            whisper_model=job.request.whisper_model,
            whisper_preset=job.request.whisper_preset,
            use_whisperx=job.request.use_whisperx,
            use_vocal_separation=job.request.use_vocal_separation,
            bpm=job.request.bpm,
            gap_ms=job.request.gap_ms,
            video_path=video_path,
            cover_path=cover_path,
            work_dir=out_dir / "_work",
            lyrics=job.request.lyrics,
            syllabify=job.request.syllabify,
        )
        job.log.append(
            f"[info] mapping preset={options.whisper_preset} "
            f"whisper={options.whisper_model} ..."
        )
        try:
            song = map_song(
                audio_path,
                options,
                on_progress=lambda line, log=job.log: log.append(line),
            )
        except Exception as err:
            job.status = "error"
            job.error = f"mapping failed: {err}"
            job.log.append(f"[error] {job.error}")
            job.finished_at = time.time()
            return

        job.txt_filename = txt_path.name
        job.log.append(
            f"[info] wrote {txt_path.name} ({len(song.phrases)} phrases, "
            f"{song.note_count()} notes)"
        )
        job.status = "done"
        job.finished_at = time.time()

    def _realign(self, job: Job) -> None:
        if job._cancel.is_set():
            return
        out_dir = job.output_dir or (self.data_dir / job.id)
        if not job.audio_filename:
            job.status = "error"
            job.error = "re-align failed: missing audio file"
            job.finished_at = time.time()
            return
        audio_path = out_dir / job.audio_filename
        if not audio_path.is_file():
            job.status = "error"
            job.error = f"re-align failed: audio not found ({job.audio_filename})"
            job.finished_at = time.time()
            return
        job.status = "mapping"
        job.started_at = time.time()
        self._save_manifest(job)
        title = job.request.title or audio_path.stem
        artist = job.request.artist or "Unknown"
        txt_path = out_dir / (job.txt_filename or f"{_sanitize(title)}.txt")
        options = RealignOptions(
            title=title,
            artist=artist,
            output_path=txt_path,
            language=job.request.language,
            whisper_model=job.request.whisper_model,
            whisper_preset=job.request.whisper_preset,
            use_whisperx=job.request.use_whisperx,
            bpm=job.request.bpm,
            gap_ms=job.request.gap_ms,
            work_dir=out_dir / "_work",
            lyrics=job.request.lyrics,
            syllabify=job.request.syllabify,
            re_transcribe=job.realign_re_transcribe,
        )
        job.log.append("[info] re-aligning lyrics from cached work artifacts ...")
        try:
            song = realign_song(
                audio_path,
                options,
                on_progress=lambda line, log=job.log: log.append(line),
            )
        except Exception as err:
            job.status = "error"
            job.error = f"re-align failed: {err}"
            job.log.append(f"[error] {job.error}")
            job.finished_at = time.time()
            return
        job.txt_filename = txt_path.name
        job.log.append(
            f"[info] re-aligned {txt_path.name} ({len(song.phrases)} phrases, "
            f"{song.note_count()} notes)"
        )
        job.status = "done"
        job.finished_at = time.time()


def read_alignment_summary(output_dir: Path | None) -> dict | None:
    if output_dir is None:
        return None
    path = output_dir / "_work" / "alignment_summary.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def import_txt_job(
    store: JobStore,
    *,
    title: str,
    artist: str,
    txt_path: Path,
    audio_path: Path | None,
    video_path: Path | None,
    cover_path: Path | None,
) -> Job:
    job_id = uuid.uuid4().hex[:12]
    out_dir = store.data_dir / job_id
    out_dir.mkdir(parents=True, exist_ok=True)
    dest_txt = out_dir / txt_path.name
    shutil.copy2(txt_path, dest_txt)
    parse_ultrastar_file(dest_txt)
    audio_name = None
    if audio_path is not None:
        audio_name = audio_path.name
        shutil.copy2(audio_path, out_dir / audio_name)
    video_name = None
    if video_path is not None:
        video_name = video_path.name
        shutil.copy2(video_path, out_dir / video_name)
    cover_name = None
    if cover_path is not None:
        cover_name = cover_path.name
        shutil.copy2(cover_path, out_dir / cover_name)
    request = JobRequest(kind="import", title=title, artist=artist)
    job = Job(
        id=job_id,
        request=request,
        status="done",
        output_dir=out_dir,
        txt_filename=dest_txt.name,
        audio_filename=audio_name,
        video_filename=video_name,
        cover_filename=cover_name,
        finished_at=time.time(),
    )
    job.log.append(f"[info] imported {dest_txt.name}")
    return store.register_imported(job)


def _float_or_none(value: object) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _iso(timestamp: float | None) -> str | None:
    if timestamp is None:
        return None
    return datetime.fromtimestamp(timestamp, tz=timezone.utc).isoformat()


def _fallback_title(dl: DownloadResult) -> str:
    md = dl.metadata or {}
    return str(md.get("track") or md.get("title") or "Untitled")


def _fallback_artist(dl: DownloadResult) -> str:
    md = dl.metadata or {}
    return str(md.get("artist") or md.get("uploader") or md.get("channel") or "Unknown")


_SAFE_RE = (
    "abcdefghijklmnopqrstuvwxyz"
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    "0123456789-_ "
)


def _sanitize(name: str) -> str:
    cleaned = "".join(c if c in _SAFE_RE else "_" for c in name).strip()
    return cleaned or "song"
