"""Tests for cached Whisper reuse and lyric re-alignment."""

from __future__ import annotations

import importlib
import json
from pathlib import Path
from unittest.mock import patch

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from ultrastar_mapper.pipeline import RealignOptions, realign_song  # noqa: E402
from ultrastar_mapper.transcribe import (  # noqa: E402
    TranscribedSegment,
    TranscribedWord,
    segments_from_json,
    segments_to_json,
)


def _segments() -> list[TranscribedSegment]:
    return [
        TranscribedSegment(
            text="oh morning",
            start=0.0,
            end=2.0,
            words=[
                TranscribedWord(text="oh", start=0.2, end=0.5, confidence=1.0),
                TranscribedWord(text="morning", start=1.0, end=1.6, confidence=1.0),
            ],
        )
    ]


def test_whisper_cache_round_trip() -> None:
    payload = segments_to_json(_segments())
    restored = segments_from_json(payload)
    assert restored[0].words[0].text == "oh"
    assert restored[0].words[1].start == pytest.approx(1.0)


def test_realign_reuses_cached_whisper(tmp_path: Path) -> None:
    audio = tmp_path / "song.mp3"
    audio.write_bytes(b"not-real-audio")
    work_dir = tmp_path / "_work"
    work_dir.mkdir()
    (work_dir / "whisper_segments.json").write_text(
        json.dumps(segments_to_json(_segments())),
        encoding="utf-8",
    )
    (work_dir / "work_state.json").write_text(
        json.dumps({"bpm": 120.0, "vocals_path": str(audio.name)}),
        encoding="utf-8",
    )
    out = tmp_path / "song.txt"
    options = RealignOptions(
        title="Song",
        artist="Artist",
        output_path=out,
        lyrics="morning light",
        work_dir=work_dir,
    )

    with patch("ultrastar_mapper.pipeline.transcribe") as transcribe_mock, patch(
        "ultrastar_mapper.pipeline.compute_pitch_trace"
    ) as pitch_mock:
        from ultrastar_mapper.pitch import PitchTrace
        import numpy as np

        pitch_mock.return_value = PitchTrace(
            f0=np.full(10, 220.0),
            times=np.linspace(0.0, 2.0, 10),
        )
        song = realign_song(audio, options)
        transcribe_mock.assert_not_called()

    assert out.is_file()
    assert song.note_count() >= 1


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("ULTRASTAR_DATA_DIR", str(tmp_path / "jobs"))
    monkeypatch.setenv("ULTRASTAR_FRONTEND_DIST", str(tmp_path / "no-frontend"))

    import web.app as web_app

    importlib.reload(web_app)
    return TestClient(web_app.app)


def test_realign_endpoint_queues_job(client: TestClient, tmp_path: Path) -> None:
    from web.app import store
    from web.jobs import Job, JobRequest

    job_id = "realignjob01"
    out_dir = store.data_dir / job_id
    out_dir.mkdir(parents=True, exist_ok=True)
    audio = out_dir / "song.mp3"
    audio.write_bytes(b"audio")
    (out_dir / "_work").mkdir()
    (out_dir / "_work" / "whisper_segments.json").write_text(
        json.dumps(segments_to_json(_segments())),
        encoding="utf-8",
    )
    (out_dir / "_work" / "work_state.json").write_text(
        json.dumps({"bpm": 120.0, "vocals_path": "song.mp3"}),
        encoding="utf-8",
    )
    job = Job(
        id=job_id,
        request=JobRequest(kind="local", title="Song", artist="Artist", lyrics="morning light"),
        status="done",
        output_dir=out_dir,
        audio_filename="song.mp3",
        txt_filename="song.txt",
    )
    with store._lock:
        store._jobs[job_id] = job

    response = client.post(
        f"/api/jobs/{job_id}/realign",
        json={"lyrics": "morning light", "gap_ms": 500},
    )
    assert response.status_code == 200
    assert response.json()["status"] in {"queued", "mapping", "done"}
