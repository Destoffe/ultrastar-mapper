# UltraStar Mapper

Turn a song into a playable [UltraStar](https://github.com/UltraStar-Deluxe/format) / [Karedi](https://github.com/Nianna/Karedi) karaoke chart (`.txt`) on your own machine. The app downloads or imports audio, isolates vocals, transcribes words with timestamps, estimates pitch and tempo, aligns pasted lyrics when you provide them, and gives you a browser-based piano-roll editor before you export.

Everything runs locally on `127.0.0.1`. Jobs, audio, and generated charts stay on disk under your data folder unless you move them yourself.

## Table of contents

- [What it does](#what-it-does)
- [Who it is for](#who-it-is-for)
- [Features](#features)
- [How it works](#how-it-works)
- [Requirements](#requirements)
- [Installation](#installation)
- [Run the web app](#run-the-web-app)
- [Using the web app](#using-the-web-app)
- [Pasted lyrics and alignment quality](#pasted-lyrics-and-alignment-quality)
- [Editor](#editor)
- [Job outputs](#job-outputs)
- [Configuration](#configuration)
- [API overview](#api-overview)
- [Optional WhisperX](#optional-whisperx)
- [Windows notes](#windows-notes)
- [Command-line usage](#command-line-usage)
- [Development and tests](#development-and-tests)
- [Limitations](#limitations)
- [Legal](#legal)
- [License](#license)

## What it does

UltraStar Mapper automates the tedious first pass of karaoke authoring:

1. **Ingest** audio from YouTube search, a local file upload, or an existing UltraStar `.txt` import.
2. **Prepare** the track with optional Demucs vocal separation, tempo detection, and Whisper transcription with word-level timing.
3. **Align** optional pasted lyrics to Whisper timestamps (one note per lyric word when lyrics are supplied).
4. **Pitch** each note using a shared `pyin` trace on the vocal stem.
5. **Quantize** timings onto the UltraStar beat grid using detected BPM and an estimated or manual `#GAP`.
6. **Review** in a built-in piano-roll editor with playback, timing tools, and save/export.
7. **Export** a standard UltraStar v1.1.0 `.txt` plus audio, video, cover, and zip bundles for your songs folder.

The result opens in Karedi, UltraStar Deluxe, and other compatible tools. Expect a cleanup pass for syllables, golden notes, and tricky passages; the goal is a strong starting chart, not a perfect final file on the first run.

## Who it is for

- **Home karaoke authors** who want a local YouTube-to-chart workflow without cloud uploads.
- **Mappers** who already have lyrics and want timing anchored to what Whisper actually hears in the vocal.
- **Editors** who want to fix drift, GAP, and phrase timing in a browser before dropping files into an UltraStar songs directory.

The web app and API are the primary workflow. A small Python CLI remains available for scripting and automation.

## Features

| Area | What you get |
| --- | --- |
| **YouTube** | Search, pick a video, download audio and optional video/cover, then map in one job. |
| **Local audio** | Upload MP3/WAV (and other formats FFmpeg can read) with the same mapping options. |
| **Import** | Bring in an existing `.txt` (and optional audio) to edit without re-running the full pipeline. |
| **Lyrics** | Paste official or cleaned lyrics; the mapper force-aligns them to Whisper word times. |
| **Alignment diagnostics** | Per-phrase anchor counts, fit quality (`good` / `caution` / `poor`), warnings, and debug JSON. |
| **Re-align** | Re-run lyric alignment from cached vocals and Whisper output without re-downloading YouTube media. |
| **Editor** | Piano roll, note editing, BPM and GAP controls, phrase shifts, alignment panel, shortcuts. |
| **Jobs** | Persistent job history on disk, logs, retry/cancel/delete, zip and per-file downloads. |
| **Health checks** | Startup checks for FFmpeg, TorchCodec, Demucs, CUDA, and optional WhisperX. |

## How it works

```text
┌─────────────────────────────────────────────────────────────┐
│ 1. Vocal isolation (optional)     Demucs htdemucs           │
│ 2. Tempo detection                  librosa beat_track → #BPM │
│ 3. Word transcription               faster-whisper (+ opt.  │
│                                     WhisperX) → word times    │
│ 3.5 Lyric force-alignment (opt.)    pasted lyrics ↔ Whisper   │
│ 4. Pitch trace                      librosa pyin on vocals    │
│ 5. Beat quantization                seconds → integer beats   │
│ 6. Phrase breaks                    lyric lines / Whisper     │
│ 7. Write UltraStar .txt             Karedi-compatible v1.1  │
└─────────────────────────────────────────────────────────────┘
```

Useful format details:

- Beat time in seconds: `time = beat * 60 / (BPM * 4)` (UltraStar convention).
- Pitch is semitones above C4 (`0` = C4, `9` = A4).
- `#GAP` is milliseconds from the start of the audio file to beat `0`; the mapper estimates this from early anchors, Whisper, and vocal onset unless you override it.

## Requirements

- **Python 3.11+** (3.10 may work; use a current stable release).
- **Node.js 18+** and npm for the frontend (build or dev server).
- **FFmpeg** on your PATH. On Windows, the **Gyan FFmpeg Shared** build is recommended for Demucs and TorchCodec decoding.
- **Enough disk space** for model weights (Whisper, Demucs) and per-job audio, video, and work files.
- **GPU (optional)** for faster Whisper and Demucs; CPU-only is supported but slower.

## Installation

Clone the repository, then create a virtual environment and install dependencies.

```powershell
git clone <your-repo-url>
cd SongTest

python -m venv .venv
.\.venv\Scripts\Activate.ps1

pip install -r requirements.txt -r requirements-web.txt
```

GPU users: install a [PyTorch](https://pytorch.org/get-started/locally/) build that matches your CUDA setup before or after the requirements files, depending on your platform.

Frontend dependencies:

```powershell
cd frontend
npm install
npm run build
cd ..
```

`yt-dlp` is installed with `requirements-web.txt` and is invoked from the same virtual environment for YouTube search and download.

## Run the web app

### Production-style (one process)

Serves the API and the built SPA from `frontend/dist`:

```powershell
.\.venv\Scripts\Activate.ps1
python -m uvicorn web.app:app --host 127.0.0.1 --port 8000
```

Open [http://127.0.0.1:8000/](http://127.0.0.1:8000/).

Rebuild the frontend after UI changes:

```powershell
cd frontend
npm run build
```

### Development (hot reload)

Terminal A — API:

```powershell
.\.venv\Scripts\Activate.ps1
python -m uvicorn web.app:app --reload --host 127.0.0.1 --port 8000
```

Terminal B — Vite dev server (proxies `/api` to port 8000):

```powershell
cd frontend
npm run dev
```

Open [http://127.0.0.1:5173/](http://127.0.0.1:5173/).

On the home screen, review **Platform checks** (FFmpeg, TorchCodec, Demucs, CUDA, WhisperX). Fix anything marked as missing before starting long jobs.

## Using the web app

### 1. YouTube chart

1. Search YouTube from the home page.
2. Pick a result and confirm **title**, **artist**, and options on the configure screen.
3. Optionally paste **lyrics** (recommended for sung tracks with intros, ad-libs, or backing vocals).
4. Submit the job and watch live logs on the job page.
5. When mapping finishes, read the **alignment summary**, download files or a zip, or open **Review and edit notes**.

Common job options:

| Option | Purpose |
| --- | --- |
| **Whisper preset** | `fast`, `balanced`, or `adlib` (relaxed thresholds for intro ad-libs). |
| **Whisper model** | Larger models are more accurate and slower (`small` is a sensible default). |
| **Language** | Hint Whisper; leave on auto-detect when unsure. |
| **Separate vocals (Demucs)** | Strongly recommended; turn off only if separation fails on your machine. |
| **GAP override (ms)** | Skip automatic offset estimation when you already know the right value. |
| **Download video / cover** | Keep `#VIDEO` and cover art headers populated in the output folder. |
| **WhisperX** | Optional alignment backend; see [Optional WhisperX](#optional-whisperx). |

### 2. Local audio

Use **Local files** on the home page: upload audio, set metadata, paste lyrics if you have them, and start a map job. The same presets and separation toggles apply as on the YouTube path.

### 3. Import an existing chart

Upload an UltraStar `.txt` and optional audio to open the editor without running Demucs or Whisper. Useful for manual fixes or charts you started elsewhere.

### 4. Recent jobs

**Recent jobs** lists work on disk. **Open** returns to the job view (logs, alignment summary, downloads, re-align). **Edit** opens the piano-roll editor for finished charts.

### 5. Re-align lyrics

On a finished mapped job, use **Re-align lyrics** to update pasted text or GAP and re-run alignment using cached vocals and Whisper segments in `_work/`, without downloading YouTube media again. If you change lyrics heavily, read the new alignment summary before editing.

### 6. Failed or stuck jobs

- **Retry** on failed jobs re-queues the same request.
- **Cancel** stops an in-flight job.
- **Delete** removes the job folder from disk.
- **Download log** saves the job log for troubleshooting.

## Pasted lyrics and alignment quality

When you paste lyrics, the mapper keeps **your wording** and takes **timing** from Whisper matches where it can. Words Whisper never heard are **interpolated** between anchors; the editor marks many of these notes so you can spot weak timing.

After alignment, the job summary includes:

- **Lyric fit** — `good`, `caution`, or `poor`.
- **Whisper vs pasted match** — approximate token overlap.
- **Per-phrase anchor counts** — how many words were directly anchored.
- **Warnings** — for example many more pasted words than Whisper heard, long runs without anchors, or phrases with weak anchors.

If fit is **poor**, treat timings as unreliable until you fix lyrics, try a stronger Whisper preset or model, re-align, or adjust GAP and phrase shifts in the editor. Pasted lines that do not match what is on the recording are the most common cause of notes sitting over the wrong vocals.

Tips:

- Paste lyrics line-for-line as you want phrases to break; section headers like `[Verse 1]` are ignored.
- Use the **adlib** preset for songs with long intros or repeated “oh-oh” style ad-libs.
- Prefer **re-align** over a full new download when only lyrics or GAP changed.
- When Demucs fails, disable separation only as a fallback; quality usually drops.

## Editor

The review screen loads the mapped `.txt` and streams job audio from the API.

- **Piano roll** — select, move, and resize notes; playhead follows during playback.
- **Timing** — edit BPM and GAP; set GAP from the playhead with **Ctrl+Shift+G**.
- **Phrases** — split a phrase at the selected note; merge with the next phrase; shift phrase or tail timing.
- **Notes** — lyric text, pitch, duration, type (`:`, `*`, `F`, `R`, `G`), merge, insert, delete.
- **Pitch** — arrow keys or **Alt+drag** on a note vertically on the roll.
- **Alignment panel** — summary and link to `alignment_debug.json`.
- **Save** — writes back to the job’s `.txt` on disk (**Ctrl+S**).
- **Export** — download `.txt` or a zip of chart plus media.

Leaving the editor with unsaved changes prompts for confirmation. Use **Download .zip** on the job page to move a complete folder into your UltraStar songs directory.

## Job outputs

Each job is stored under `ULTRASTAR_DATA_DIR` (default: `data/jobs/<job_id>/`):

| Path | Description |
| --- | --- |
| `job.json` | Manifest, status, request options, and log lines. |
| `*.mp3` / audio file | Source or extracted audio referenced by the chart. |
| `*.mp4`, `cover.jpg` | Optional video and cover when enabled. |
| `<title>.txt` | UltraStar chart with `#MP3`, `#AUDIO`, `#VIDEO`, `#COVER` when files exist. |
| `_work/` | Demucs output, cached Whisper segments, alignment JSON, and other pipeline artifacts. |
| `_work/alignment_summary.json` | Phrase stats, GAP estimate, fit quality, and warnings. |
| `_work/alignment_debug.json` | Early-window alignment timings for inspection. |
| `_work/alignment_meta.json` | Per-word interpolated flags for the editor. |

Generated karaoke `.txt` files are gitignored by default so you do not commit large media or charts by accident.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `ULTRASTAR_DATA_DIR` | `<repo>/data/jobs` | Root folder for all job directories. |
| `ULTRASTAR_FRONTEND_DIST` | `<repo>/frontend/dist` | Built SPA static files served at `/`. |
| `VITE_API_URL` | `http://127.0.0.1:8000` | API origin when running `npm run dev` (see `frontend/vite.config.ts`). |

## API overview

The FastAPI app in `web/app.py` exposes JSON and SSE endpoints used by the SPA. Common routes:

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/health` | Platform and dependency checks. |
| `GET` | `/api/youtube/search` | YouTube search. |
| `POST` | `/api/jobs` | Create a YouTube map job. |
| `POST` | `/api/jobs/local` | Upload local audio and queue mapping. |
| `POST` | `/api/jobs/import` | Import `.txt` (+ optional audio). |
| `GET` | `/api/jobs` | List jobs from disk. |
| `GET` | `/api/jobs/{id}` | Job status and metadata. |
| `GET` | `/api/jobs/{id}/events` | Server-sent events for logs and status. |
| `POST` | `/api/jobs/{id}/realign` | Re-run lyric alignment from cache. |
| `POST` | `/api/jobs/{id}/retry` | Retry a failed job. |
| `POST` | `/api/jobs/{id}/cancel` | Cancel a running job. |
| `DELETE` | `/api/jobs/{id}` | Delete job data. |
| `GET` | `/api/jobs/{id}/song` | Chart JSON for the editor. |
| `PUT` | `/api/jobs/{id}/song` | Save editor changes to the `.txt`. |
| `GET` | `/api/jobs/{id}/zip` | Download chart and media archive. |

Interactive OpenAPI docs are available at `/docs` while the API server is running.

## Optional WhisperX

For an experimental alignment path, install the extra requirements (CUDA strongly recommended):

```powershell
pip install -r requirements-whisperx.txt
```

Enable **WhisperX** on the job form when the health check reports it as available. If WhisperX is missing or CUDA is unavailable, the pipeline falls back to faster-whisper.

## Windows notes

- Install **Gyan.FFmpeg.Shared** (for example via `winget install Gyan.FFmpeg.Shared`) so TorchCodec and Demucs can decode MP3 and similar formats.
- Keep the project **virtual environment activated** when starting the backend so child processes inherit the same Python and PATH.
- After changing FFmpeg or DLL locations, **restart the API server**.
- If vocal separation fails repeatedly, disable **Separate vocals** for that job and rely on the full mix (lower quality, but often still usable).

## Command-line usage

For scripts and batch jobs without the browser:

```powershell
python -m ultrastar_mapper "song.mp3" --title "Song Title" --artist "Artist" -v
```

Useful flags include `--language`, `--whisper-model`, `--whisper-preset`, `--gap-ms`, `--bpm`, `--no-separate`, and `--lyrics-file`. Output is a `.txt` beside the audio unless you pass `-o`.

Programmatic example:

```python
from pathlib import Path
from ultrastar_mapper import MapOptions, map_song

song = map_song(
    "song.mp3",
    MapOptions(
        title="Song Title",
        artist="Artist",
        output_path=Path("output/song.txt"),
        language="en",
        whisper_model="small",
        lyrics="Paste lyrics here",
    ),
)
print(song.note_count())
```

## Development and tests

Python tests (no model downloads required for most cases):

```powershell
.\.venv\Scripts\Activate.ps1
pip install pytest
pytest
```

Frontend unit tests:

```powershell
cd frontend
npm test
```

Repository layout:

```text
ultrastar_mapper/   Core mapping pipeline, lyrics alignment, UltraStar I/O
web/                FastAPI app, job runner, YouTube integration
frontend/           React SPA (Vite + TypeScript)
tests/              Python tests
data/jobs/          Default job output (gitignored)
```

## Limitations

- **One note per pasted lyric word** — syllable splitting is disabled when lyrics are supplied; split syllables in Karedi or the editor if needed.
- **Singing is hard for ASR** — Whisper mistakes, missed words, and backing-vocal pickups happen; larger models and vocal separation help but do not eliminate cleanup.
- **Monophonic pitch** — harmonies and stacked vocals can confuse `pyin`; median pitch per word is a best effort.
- **BPM is estimated** — steady pop and rock work well; rubato or live ballads may need a manual BPM.
- **Alignment is text-based** — not a full forced-alignment engine; pasted lyrics that diverge from the recording produce weak or misleading timings (see [Pasted lyrics and alignment quality](#pasted-lyrics-and-alignment-quality)).
- **YouTube** — availability and format choices depend on `yt-dlp` and the source; some videos may fail to download.

## Legal

This project is a **local tool**. Only download, process, and share content you have the right to use. Automated downloading from YouTube may conflict with YouTube’s Terms of Service in your jurisdiction. The authors do not encourage copyright infringement.

## License

MIT (or your chosen license — add a `LICENSE` file in the repository root when you publish). Third-party components (Demucs, faster-whisper, librosa, yt-dlp, and others) are subject to their own licenses.
