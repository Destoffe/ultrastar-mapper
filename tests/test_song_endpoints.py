"""Integration tests for the GET/PUT /api/jobs/{id}/song endpoints."""

from __future__ import annotations

import importlib
import os
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from ultrastar_mapper.parser import parse_ultrastar_file  # noqa: E402
from ultrastar_mapper.ultrastar import Note, Phrase, UltraStarSong  # noqa: E402


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("ULTRASTAR_DATA_DIR", str(tmp_path / "jobs"))
    monkeypatch.setenv("ULTRASTAR_FRONTEND_DIST", str(tmp_path / "no-frontend"))

    import web.app as web_app

    importlib.reload(web_app)
    return TestClient(web_app.app)


def _seed_job(client: TestClient, song: UltraStarSong) -> str:
    """Create a fake completed job by directly poking the in-memory store."""

    from web.app import store
    from web.jobs import Job, JobRequest

    job_id = "testjob1234"
    out_dir = store.data_dir / job_id
    out_dir.mkdir(parents=True, exist_ok=True)
    txt_path = out_dir / "song.txt"
    song.write(txt_path)

    job = Job(
        id=job_id,
        request=JobRequest(video_id="dQw4w9WgXcQ", title=song.title, artist=song.artist),
        status="done",
        output_dir=out_dir,
        audio_filename=song.audio_filename,
        txt_filename=txt_path.name,
    )
    with store._lock:
        store._jobs[job_id] = job
    return job_id


def _sample_song() -> UltraStarSong:
    return UltraStarSong(
        title="Hello",
        artist="World",
        audio_filename="hello.mp3",
        bpm=120,
        gap_ms=500,
        phrases=[
            Phrase(notes=[
                Note(start_beat=0, duration=4, pitch=0, text="Hel"),
                Note(start_beat=4, duration=4, pitch=2, text="lo"),
            ]),
            Phrase(notes=[
                Note(start_beat=12, duration=4, pitch=4, text="World"),
            ]),
        ],
    )


def test_get_song_returns_json_view(client: TestClient) -> None:
    job_id = _seed_job(client, _sample_song())

    response = client.get(f"/api/jobs/{job_id}/song")
    assert response.status_code == 200
    payload = response.json()

    assert payload["title"] == "Hello"
    assert payload["bpm"] == 120
    assert payload["gap_ms"] == 500
    assert len(payload["phrases"]) == 2

    notes = payload["phrases"][0]["notes"]
    assert notes[0]["id"] == 0
    assert notes[1]["id"] == 1
    assert payload["phrases"][1]["notes"][0]["id"] == 2

    assert {"type", "start_beat", "duration", "pitch", "text"} <= set(notes[0].keys())


def test_get_song_404_for_unknown_job(client: TestClient) -> None:
    response = client.get("/api/jobs/does-not-exist/song")
    assert response.status_code == 404


def test_put_song_writes_back_changes(client: TestClient, tmp_path: Path) -> None:
    job_id = _seed_job(client, _sample_song())

    payload = client.get(f"/api/jobs/{job_id}/song").json()
    payload["title"] = "Hello Edited"
    payload["phrases"][0]["notes"][0]["text"] = "Hi"
    payload["phrases"][0]["notes"][0]["pitch"] = 5

    response = client.put(f"/api/jobs/{job_id}/song", json=payload)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["title"] == "Hello Edited"
    assert body["phrases"][0]["notes"][0]["text"] == "Hi"
    assert body["phrases"][0]["notes"][0]["pitch"] == 5

    from web.app import store

    txt_path = store.data_dir / job_id / "song.txt"
    parsed = parse_ultrastar_file(txt_path)
    assert parsed.title == "Hello Edited"
    assert parsed.phrases[0].notes[0].text == "Hi"
    assert parsed.phrases[0].notes[0].pitch == 5


def test_put_song_rejects_invalid_bpm(client: TestClient) -> None:
    job_id = _seed_job(client, _sample_song())
    payload = client.get(f"/api/jobs/{job_id}/song").json()
    payload["bpm"] = 0

    response = client.put(f"/api/jobs/{job_id}/song", json=payload)
    assert response.status_code == 400


def test_put_song_rejects_unknown_note_type(client: TestClient) -> None:
    job_id = _seed_job(client, _sample_song())
    payload = client.get(f"/api/jobs/{job_id}/song").json()
    payload["phrases"][0]["notes"][0]["type"] = "X"

    response = client.put(f"/api/jobs/{job_id}/song", json=payload)
    assert response.status_code == 400
