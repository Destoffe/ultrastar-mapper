"""Tests for word-to-syllable splitting and time-distribution."""

from __future__ import annotations

import pytest

from ultrastar_mapper.syllabify import (
    SyllableSpan,
    distribute_interval,
    split_word,
)


# ---------------------------------------------------------------------------
# split_word
# ---------------------------------------------------------------------------


def test_split_word_yellow_has_at_least_two_parts():
    parts = split_word("yellow", lang="en")
    assert len(parts) >= 2
    assert "".join(parts) == "yellow"


def test_split_word_preserves_trailing_punctuation():
    parts = split_word("yellow,", lang="en")
    assert "".join(parts) == "yellow,"
    assert parts[-1].endswith(",")


def test_split_word_short_word_stays_whole():
    assert split_word("a", lang="en") == ["a"]
    assert split_word("at", lang="en") == ["at"]


def test_split_word_unknown_language_falls_back():
    # An obviously non-existent locale should yield the original word.
    parts = split_word("yellow", lang="xx")
    assert parts == ["yellow"] or "".join(parts) == "yellow"


# ---------------------------------------------------------------------------
# distribute_interval
# ---------------------------------------------------------------------------


def test_distribute_interval_preserves_total_span_and_is_monotonic():
    spans = distribute_interval(["yel", "low"], 1.0, 2.0)
    assert spans[0].start == pytest.approx(1.0)
    assert spans[-1].end == pytest.approx(2.0)
    for prev, curr in zip(spans, spans[1:]):
        assert prev.end == pytest.approx(curr.start)


def test_distribute_interval_proportional_to_character_count():
    spans = distribute_interval(["a", "bbbb"], 0.0, 5.0)
    long_a = spans[0].end - spans[0].start
    long_b = spans[1].end - spans[1].start
    assert long_b > long_a


def test_distribute_interval_inserts_continuation_for_long_held_tail():
    spans = distribute_interval(
        ["yel", "low"],
        0.0,
        3.0,
        avg_syllable_duration=0.4,
        held_factor=2.0,
    )
    # last syllable was 1.5s = ~3.75x avg -> should split into a held + ~
    assert any(s.is_continuation for s in spans)
    assert spans[-1].is_continuation
    assert spans[-1].text == "~"
    assert spans[-1].end == pytest.approx(3.0)
    # The original last syllable text is preserved on the note before the ~
    assert any(s.text == "low" for s in spans[:-1])


def test_distribute_interval_handles_zero_or_negative_span():
    spans = distribute_interval(["yel", "low"], 1.0, 1.0)
    assert len(spans) == 2
    assert spans[0].start <= spans[0].end <= spans[1].start <= spans[1].end


def test_distribute_interval_empty_input():
    assert distribute_interval([], 0.0, 1.0) == []


def test_syllable_span_is_a_dataclass_with_continuation_flag():
    span = SyllableSpan(text="a", start=0.0, end=1.0)
    assert span.is_continuation is False
