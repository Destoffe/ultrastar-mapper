"""FastAPI app: serves the SPA and the JSON / SSE API.

Run in development::

    uvicorn web.app:app --reload --host 127.0.0.1 --port 8000

In production we build the SPA (``cd frontend && npm run build``) and the
generated ``frontend/dist`` folder is mounted as static files so a single
uvicorn process serves both API and UI.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import os
import zipfile
from pathlib import Path
from typing import AsyncIterator

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ultrastar_mapper.parser import ParseError, parse_ultrastar_file
from ultrastar_mapper.platform_check import run_platform_checks
from ultrastar_mapper.ultrastar import Note, Phrase, UltraStarSong

from .jobs import Job, JobRequest, JobStore, import_txt_job, read_alignment_summary
from .youtube import YoutubeError, search, yt_dlp_available

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("ULTRASTAR_DATA_DIR") or PROJECT_ROOT / "data" / "jobs")
FRONTEND_DIST = Path(os.environ.get("ULTRASTAR_FRONTEND_DIST") or PROJECT_ROOT / "frontend" / "dist")

app = FastAPI(title="ultrastar-mapper", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

store = JobStore(DATA_DIR)
_PLATFORM = run_platform_checks()


@app.on_event("startup")
def log_platform_checks() -> None:
    for check in _PLATFORM.checks:
        level = logging.INFO if check.ok else logging.WARNING
        logger.log(level, "platform %s: %s", check.name, check.detail)


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class RealignJobRequest(BaseModel):
    lyrics: str | None = None
    gap_ms: float | None = None
    bpm: float | None = None
    whisper_preset: str | None = None
    whisper_model: str | None = None
    use_whisperx: bool | None = None
    re_transcribe: bool = False


class CreateJobRequest(BaseModel):
    video_id: str = Field(min_length=4, max_length=64)
    title: str = ""
    artist: str = ""
    language: str | None = None
    whisper_model: str = "small"
    whisper_preset: str = "balanced"
    use_whisperx: bool = False
    use_vocal_separation: bool = True
    download_video: bool = True
    download_cover: bool = True
    bpm: float | None = None
    gap_ms: float | None = None
    lyrics: str = ""
    syllabify: bool = False


class EditableNote(BaseModel):
    """A single note in the JSON shape exposed to the SPA editor."""

    id: int
    type: str = ":"
    start_beat: int
    duration: int
    pitch: int
    text: str = ""
    interpolated: bool = False


class EditablePhrase(BaseModel):
    index: int
    notes: list[EditableNote] = Field(default_factory=list)


class EditableSong(BaseModel):
    title: str = ""
    artist: str = ""
    audio_filename: str = ""
    video_filename: str | None = None
    cover_filename: str | None = None
    bpm: float
    gap_ms: float
    language: str | None = None
    year: int | None = None
    genre: str | None = None
    phrases: list[EditablePhrase] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Health / config
# ---------------------------------------------------------------------------


@app.get("/api/health")
def health() -> dict:
    return {
        "status": "ok",
        "yt_dlp": yt_dlp_available(),
        "data_dir": str(DATA_DIR),
        "platform": _PLATFORM.to_dict(),
        "windows_note": (
            "On Windows, install Gyan.FFmpeg.Shared, keep the venv active, "
            "and restart the backend after PATH or DLL changes. Turn off "
            "Demucs if vocal separation fails."
        ),
    }


# ---------------------------------------------------------------------------
# YouTube search
# ---------------------------------------------------------------------------


@app.get("/api/youtube/search")
def youtube_search(q: str = Query(..., min_length=1, max_length=200), limit: int = 10) -> dict:
    try:
        results = search(q, limit=limit)
    except YoutubeError as err:
        raise HTTPException(status_code=502, detail=str(err)) from err
    return {"query": q, "results": [r.to_dict() for r in results]}


# ---------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------


@app.post("/api/jobs")
def create_job(body: CreateJobRequest) -> dict:
    if not yt_dlp_available():
        raise HTTPException(
            status_code=503,
            detail="yt-dlp not installed. Run `pip install -r requirements-web.txt`.",
        )
    request = JobRequest(
        video_id=body.video_id,
        title=body.title,
        artist=body.artist,
        language=body.language or None,
        whisper_model=body.whisper_model,
        whisper_preset=body.whisper_preset,
        use_whisperx=body.use_whisperx,
        use_vocal_separation=body.use_vocal_separation,
        bpm=body.bpm,
        gap_ms=body.gap_ms,
        download_video=body.download_video,
        download_cover=body.download_cover,
        lyrics=body.lyrics or None,
        syllabify=body.syllabify,
    )
    job = store.submit(request)
    return job.to_dict()


@app.post("/api/jobs/local")
async def create_local_job(
    audio: UploadFile = File(...),
    title: str = Form(""),
    artist: str = Form("Unknown"),
    language: str | None = Form(None),
    whisper_model: str = Form("small"),
    whisper_preset: str = Form("balanced"),
    use_whisperx: bool = Form(False),
    use_vocal_separation: bool = Form(True),
    bpm: float | None = Form(None),
    gap_ms: float | None = Form(None),
    lyrics: str = Form(""),
    syllabify: bool = Form(False),
) -> dict:
    safe_name = Path(audio.filename or "audio.mp3").name
    request = JobRequest(
        kind="local",
        title=title or Path(safe_name).stem,
        artist=artist,
        language=language or None,
        whisper_model=whisper_model,
        whisper_preset=whisper_preset,
        use_whisperx=use_whisperx,
        use_vocal_separation=use_vocal_separation,
        bpm=bpm,
        gap_ms=gap_ms,
        lyrics=lyrics or None,
        syllabify=syllabify,
        local_audio_filename=safe_name,
    )
    job = store.submit(request)
    out_dir = job.output_dir
    if out_dir is None:
        raise HTTPException(status_code=500, detail="job output directory missing")
    (out_dir / safe_name).write_bytes(await audio.read())
    job.audio_filename = safe_name
    store._save_manifest(job)
    return job.to_dict()


@app.post("/api/jobs/import")
async def create_import_job(
    txt: UploadFile = File(...),
    audio: UploadFile | None = File(None),
    title: str = Form(""),
    artist: str = Form("Unknown"),
) -> dict:
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        txt_path = tmp_dir / Path(txt.filename or "song.txt").name
        txt_path.write_bytes(await txt.read())
        audio_path = None
        if audio is not None:
            audio_path = tmp_dir / Path(audio.filename or "audio.mp3").name
            audio_path.write_bytes(await audio.read())
        job = import_txt_job(
            store,
            title=title or txt_path.stem,
            artist=artist,
            txt_path=txt_path,
            audio_path=audio_path,
            video_path=None,
            cover_path=None,
        )
    return job.to_dict()


@app.get("/api/jobs")
def list_jobs() -> dict:
    return {"jobs": [j.to_dict() for j in store.list()]}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str) -> dict:
    job = _require(job_id)
    return job.to_dict()


@app.post("/api/jobs/{job_id}/realign")
def realign_job(job_id: str, body: RealignJobRequest) -> dict:
    try:
        job = store.realign(
            job_id,
            lyrics=body.lyrics,
            gap_ms=body.gap_ms,
            bpm=body.bpm,
            whisper_preset=body.whisper_preset,
            whisper_model=body.whisper_model,
            use_whisperx=body.use_whisperx,
            re_transcribe=body.re_transcribe,
        )
    except KeyError as err:
        raise HTTPException(status_code=404, detail="job not found") from err
    except ValueError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    return job.to_dict()


@app.post("/api/jobs/{job_id}/retry")
def retry_job(job_id: str) -> dict:
    try:
        job = store.retry(job_id)
    except KeyError as err:
        raise HTTPException(status_code=404, detail="job not found") from err
    except ValueError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    return job.to_dict()


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: str) -> dict:
    try:
        job = store.cancel(job_id)
    except KeyError as err:
        raise HTTPException(status_code=404, detail="job not found") from err
    return job.to_dict()


@app.delete("/api/jobs/{job_id}")
def delete_job(job_id: str) -> dict:
    if store.get(job_id) is None:
        raise HTTPException(status_code=404, detail="job not found")
    store.delete(job_id)
    return {"ok": True}


@app.get("/api/jobs/{job_id}/logs")
def download_logs(job_id: str) -> FileResponse:
    job = _require(job_id)
    if job.output_dir is None:
        raise HTTPException(status_code=404, detail="job has no output yet")
    path = job.output_dir / "job.log"
    if not path.is_file():
        path.write_text("\n".join(job.log.lines()) + "\n", encoding="utf-8")
    return FileResponse(path, filename=f"{job_id}.log", media_type="text/plain")


@app.get("/api/jobs/{job_id}/alignment")
def get_alignment(job_id: str) -> dict:
    job = _require(job_id)
    summary = read_alignment_summary(job.output_dir)
    if summary is None:
        raise HTTPException(status_code=404, detail="alignment summary not available")
    return summary


@app.get("/api/jobs/{job_id}/events")
async def job_events(job_id: str) -> StreamingResponse:
    """Server-Sent Events stream of log lines + status changes."""

    job = _require(job_id)

    async def event_stream() -> AsyncIterator[bytes]:
        last_seq = -1
        last_status: str | None = None
        while True:
            new_lines = job.log.since(last_seq)
            for seq, message in new_lines:
                last_seq = seq
                yield _sse("log", {"seq": seq, "message": message})
            if job.status != last_status:
                last_status = job.status
                yield _sse("status", {"status": job.status, "error": job.error})
            if job.status in ("done", "error"):
                yield _sse("end", job.to_dict())
                return
            await asyncio.sleep(0.25)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@app.get("/api/jobs/{job_id}/files/{kind}")
def download_file(job_id: str, kind: str) -> FileResponse:
    job = _require(job_id)
    if job.output_dir is None:
        raise HTTPException(status_code=404, detail="job has no output yet")
    if kind in {"alignment_debug", "alignment_summary", "alignment_meta", "logs"}:
        if kind == "logs":
            path = job.output_dir / "job.log"
            if not path.is_file():
                path.write_text("\n".join(job.log.lines()) + "\n", encoding="utf-8")
            return FileResponse(path, filename=f"{job_id}.log", media_type="text/plain")
        path = job.output_dir / "_work" / f"{kind}.json"
        if not path.is_file():
            raise HTTPException(status_code=404, detail=f"no {kind} file for this job")
        return FileResponse(path, filename=path.name)

    name = {
        "audio": job.audio_filename,
        "video": job.video_filename,
        "cover": job.cover_filename,
        "txt": job.txt_filename,
    }.get(kind)
    if not name:
        raise HTTPException(status_code=404, detail=f"no {kind} file for this job")
    path = job.output_dir / name
    if not path.is_file():
        raise HTTPException(status_code=404, detail=f"{name} not found on disk")
    return FileResponse(path, filename=name)


@app.get("/api/jobs/{job_id}/song")
def get_song(job_id: str) -> dict:
    """Parse the on-disk .txt and return its JSON view for the editor."""

    job = _require(job_id)
    txt_path = _require_song_path(job_id)
    try:
        song = parse_ultrastar_file(txt_path)
    except ParseError as err:
        raise HTTPException(status_code=500, detail=f"failed to parse song: {err}") from err
    return _song_to_dict(song, job=job, song_model=song)


@app.put("/api/jobs/{job_id}/song")
def put_song(job_id: str, body: EditableSong) -> dict:
    """Validate the edited song and write it back to the same .txt file."""

    txt_path = _require_song_path(job_id)
    job = _require(job_id)

    try:
        song = _song_from_editable(body, fallback_audio=job.audio_filename or "")
        round_tripped = parse_ultrastar_file_text(song.to_txt())  # validates writer output
    except (ParseError, ValueError) as err:
        raise HTTPException(status_code=400, detail=str(err)) from err

    song.write(txt_path)
    job.log.append(
        f"[edit] saved {txt_path.name} "
        f"({len(round_tripped.phrases)} phrases, {round_tripped.note_count()} notes)"
    )
    return _song_to_dict(round_tripped, job=job, song_model=round_tripped)


@app.get("/api/jobs/{job_id}/zip")
def download_zip(job_id: str) -> StreamingResponse:
    job = _require(job_id)
    if job.status != "done":
        raise HTTPException(status_code=409, detail=f"job is {job.status}")
    out = job.output_dir
    if out is None:
        raise HTTPException(status_code=404, detail="no output directory")

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in (job.audio_filename, job.video_filename, job.cover_filename, job.txt_filename):
            if not name:
                continue
            path = out / name
            if path.is_file():
                archive.write(path, arcname=name)
    buffer.seek(0)
    filename = f"{job.id}-{job.txt_filename or 'song'}.zip"
    return StreamingResponse(
        buffer,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------------------------------------------------------------------------
# Static SPA (production)
# ---------------------------------------------------------------------------


if FRONTEND_DIST.is_dir():
    app.mount(
        "/",
        StaticFiles(directory=str(FRONTEND_DIST), html=True),
        name="spa",
    )
else:
    @app.get("/")
    def root() -> dict:
        return {
            "message": (
                "ultrastar-mapper API is running. Build the SPA "
                "(cd frontend && npm run build) or run `npm run dev` "
                "in another terminal during development."
            ),
            "endpoints": [
                "/api/health",
                "/api/youtube/search?q=",
                "/api/jobs",
            ],
        }


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _alignment_flags(job: Job | None, song: UltraStarSong | None = None) -> list[bool]:
    if job is None or job.output_dir is None:
        return []
    path = job.output_dir / "_work" / "alignment_meta.json"
    if not path.is_file():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    flags = [bool(item.get("interpolated", False)) for item in payload]
    if song is None:
        return flags
    note_texts = [note.text.lstrip() for phrase in song.phrases for note in phrase.notes]
    if len(note_texts) != len(flags):
        return [False] * len(note_texts)
    meta_texts = [str(item.get("text", "")).lstrip() for item in payload]
    if meta_texts != note_texts:
        return [False] * len(note_texts)
    return flags


def _require(job_id: str) -> Job:
    job = store.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    return job


def _require_song_path(job_id: str) -> Path:
    job = _require(job_id)
    if job.output_dir is None or not job.txt_filename:
        raise HTTPException(status_code=409, detail="job has no song .txt yet")
    path = job.output_dir / job.txt_filename
    if not path.is_file():
        raise HTTPException(status_code=404, detail=f"{job.txt_filename} not found on disk")
    return path


def _song_to_dict(
    song: UltraStarSong,
    *,
    job: Job | None = None,
    song_model: UltraStarSong | None = None,
) -> dict:
    """Project an :class:`UltraStarSong` to the JSON shape used by the editor."""

    flags = _alignment_flags(job, song_model or song)
    next_id = 0
    phrases_payload: list[dict] = []
    for phrase_idx, phrase in enumerate(song.phrases):
        notes_payload: list[dict] = []
        for note in phrase.notes:
            notes_payload.append(
                {
                    "id": next_id,
                    "type": note.note_type,
                    "start_beat": int(note.start_beat),
                    "duration": int(note.duration),
                    "pitch": int(note.pitch),
                    "text": note.text,
                    "interpolated": flags[next_id] if next_id < len(flags) else False,
                }
            )
            next_id += 1
        phrases_payload.append({"index": phrase_idx, "notes": notes_payload})

    return {
        "title": song.title,
        "artist": song.artist,
        "audio_filename": song.audio_filename,
        "video_filename": song.video_filename,
        "cover_filename": song.cover_filename,
        "bpm": song.bpm,
        "gap_ms": song.gap_ms,
        "language": song.language,
        "year": song.year,
        "genre": song.genre,
        "phrases": phrases_payload,
    }


_VALID_NOTE_TYPES = {":", "*", "F", "R", "G"}


def _song_from_editable(payload: EditableSong, *, fallback_audio: str) -> UltraStarSong:
    """Convert validated SPA payload into an :class:`UltraStarSong`."""

    if payload.bpm <= 0:
        raise ValueError("bpm must be positive")

    audio = payload.audio_filename or fallback_audio
    if not audio:
        raise ValueError("audio_filename is required")

    phrases: list[Phrase] = []
    for phrase in payload.phrases:
        notes: list[Note] = []
        for note in phrase.notes:
            if note.type not in _VALID_NOTE_TYPES:
                raise ValueError(f"invalid note type: {note.type!r}")
            if note.duration < 0:
                raise ValueError("note duration must be >= 0")
            notes.append(
                Note(
                    start_beat=int(note.start_beat),
                    duration=int(note.duration),
                    pitch=int(note.pitch),
                    text=note.text or "",
                    note_type=note.type,
                )
            )
        if notes:
            phrases.append(Phrase(notes=notes))

    return UltraStarSong(
        title=payload.title or "",
        artist=payload.artist or "",
        audio_filename=audio,
        bpm=float(payload.bpm),
        gap_ms=float(payload.gap_ms),
        phrases=phrases,
        language=payload.language or None,
        year=payload.year,
        genre=payload.genre or None,
        video_filename=payload.video_filename or None,
        cover_filename=payload.cover_filename or None,
    )


def parse_ultrastar_file_text(text: str) -> UltraStarSong:
    """Re-parse a song's text body to validate writer output."""

    from ultrastar_mapper.parser import parse_ultrastar_txt

    return parse_ultrastar_txt(text)


def _sse(event: str, payload: dict) -> bytes:
    body = json.dumps(payload, ensure_ascii=False)
    return f"event: {event}\ndata: {body}\n\n".encode("utf-8")
