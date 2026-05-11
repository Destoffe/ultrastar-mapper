"""Pure-python tests for the yt-dlp wrapper (no network)."""

from __future__ import annotations

import json

import pytest

from web.youtube import (
    SearchResult,
    YoutubeError,
    _parse_search_lines,
    _video_url,
)


def test_parse_search_lines_extracts_essential_fields():
    line = json.dumps(
        {
            "id": "abc123XYZ_-",
            "title": "Demoner",
            "channel": "Dj BillyBool",
            "duration": 187,
            "thumbnails": [{"url": "https://i.ytimg.com/x.jpg"}],
            "webpage_url": "https://www.youtube.com/watch?v=abc123XYZ_-",
        }
    )
    results = list(_parse_search_lines([line, "", "not json"]))
    assert len(results) == 1
    assert isinstance(results[0], SearchResult)
    assert results[0].video_id == "abc123XYZ_-"
    assert results[0].title == "Demoner"
    assert results[0].duration == 187
    assert results[0].thumbnail.endswith(".jpg")


def test_parse_search_lines_skips_entries_without_id():
    line = json.dumps({"title": "no id"})
    assert list(_parse_search_lines([line])) == []


def test_video_url_rejects_suspicious_ids():
    with pytest.raises(YoutubeError):
        _video_url("../etc/passwd")
    with pytest.raises(YoutubeError):
        _video_url("")
    assert _video_url("dQw4w9WgXcQ").endswith("dQw4w9WgXcQ")
