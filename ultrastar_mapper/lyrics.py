"""Parse pasted lyrics and force-align them to Whisper word timestamps.

The user pastes the *correct* lyrics into the web form, e.g.::

    [Verse 1]
    Look at the stars
    Look how they shine for you
    And everything you do

    [Chorus]
    Yeah, they were all yellow

We use Whisper's per-word timestamps to anchor the timing of those known
words. The lyric text always wins (Whisper drifts on long songs and picks
up backing vocals); the timestamps come from whichever Whisper word it was
matched against. Lyric words that Whisper missed entirely are interpolated
linearly between the surrounding anchored words; Whisper words that don't
correspond to any lyric word are dropped.

Alignment is done with :class:`difflib.SequenceMatcher` on a normalized
(lowercased, punctuation-stripped) token stream. That is a longest-common-
subsequence algorithm, runs in milliseconds, and needs no extra deps.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Iterable

from .transcribe import TranscribedSegment, TranscribedWord


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class LyricPhrase:
    """One karaoke line of the pasted lyrics (becomes one phrase)."""

    words: list[str] = field(default_factory=list)


@dataclass
class AlignedWord:
    """A lyric word, anchored to a time interval in the audio."""

    text: str
    start: float
    end: float
    phrase_break_after: bool = False
    interpolated: bool = False


@dataclass
class AlignmentFitReport:
    """How well pasted lyrics match what Whisper heard."""

    quality: str
    unreliable: bool
    token_match_ratio: float
    anchored_ratio: float
    interpolated_ratio: float
    lyric_words: int
    whisper_words: int
    max_interpolated_run: int
    risky_phrases: list[int] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "quality": self.quality,
            "unreliable": self.unreliable,
            "token_match_ratio": round(self.token_match_ratio, 3),
            "anchored_ratio": round(self.anchored_ratio, 3),
            "interpolated_ratio": round(self.interpolated_ratio, 3),
            "lyric_words": self.lyric_words,
            "whisper_words": self.whisper_words,
            "max_interpolated_run": self.max_interpolated_run,
            "risky_phrases": self.risky_phrases,
            "warnings": self.warnings,
        }


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


# Lines we should silently throw away. These are typical Genius lyric-export
# artefacts that you do not want in a karaoke file.
_SECTION_MARKER_RE = re.compile(r"^\s*[\[\(].+[\]\)]\s*$")
_NOISE_LINE_RE = re.compile(
    r"^\s*(you might also like|\d*\s*embed|see .* live|"
    r"\d+\s*contributors?|translations?)\s*$",
    re.IGNORECASE,
)


def parse_lyrics(text: str) -> list[LyricPhrase]:
    """Split a pasted lyric block into per-line phrases of words.

    Rules
    -----
    * One :class:`LyricPhrase` per non-blank, non-section-marker line.
    * Lines wrapped in ``[...]`` or ``(...)`` only (e.g. ``[Verse 1]``,
      ``(Chorus)``) are ignored.
    * Genius footer lines like ``You might also like`` or ``Embed`` are
      ignored.
    * Tokens preserve casing and trailing punctuation so the writer can
      output ``yellow,`` exactly as the user typed it.
    """

    phrases: list[LyricPhrase] = []
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if _SECTION_MARKER_RE.match(line):
            continue
        if _NOISE_LINE_RE.match(line):
            continue
        words = _tokenize(line)
        if not words:
            continue
        phrases.append(LyricPhrase(words=words))
    return phrases


def _tokenize(line: str) -> list[str]:
    """Split on whitespace, dropping empty pieces and bare punctuation."""

    return [piece for piece in line.split() if any(c.isalnum() for c in piece)]


# ---------------------------------------------------------------------------
# Alignment
# ---------------------------------------------------------------------------


def align(
    whisper_segments: list[TranscribedSegment],
    lyric_phrases: list[LyricPhrase],
) -> list[AlignedWord]:
    """Force-align lyric words to Whisper word timestamps.

    Returns a flat list of :class:`AlignedWord`. ``phrase_break_after`` is
    set on the last word of every lyric phrase except the very last one.
    Words whose time was not directly anchored by Whisper carry
    ``interpolated=True``.
    """

    whisper_words: list[TranscribedWord] = [w for s in whisper_segments for w in s.words]
    lyric_words = list(_flatten_lyrics(lyric_phrases))

    if not lyric_words:
        return []
    if not whisper_words:
        return _without_anchors(lyric_words, whisper_segments)

    units = _expand_lyric_units(lyric_words)
    whisper_norm = [_normalize(w.text) for w in whisper_words]
    unit_norm = [_normalize(unit.text) for unit in units]

    unit_anchors = _anchors_from_sequence_matcher(whisper_words, whisper_norm, units, unit_norm)
    lyric_anchors = _merge_unit_anchors_to_lyrics(unit_anchors, units, len(lyric_words))
    lyric_anchors = _enforce_monotonic_anchors(lyric_anchors)
    aligned = _build_aligned(
        lyric_words,
        lyric_anchors,
        whisper_segments,
        units=units,
        unit_anchors=unit_anchors,
    )
    if _opening_interpolation_ratio(aligned, lyric_phrases) > _OPENING_INTERP_THRESHOLD:
        dtw_unit_anchors = _anchors_from_dtw(whisper_words, whisper_norm, units, unit_norm)
        dtw_lyric_anchors = _merge_unit_anchors_to_lyrics(
            dtw_unit_anchors,
            units,
            len(lyric_words),
        )
        dtw_lyric_anchors = _enforce_monotonic_anchors(dtw_lyric_anchors)
        dtw_aligned = _build_aligned(
            lyric_words,
            dtw_lyric_anchors,
            whisper_segments,
            units=units,
            unit_anchors=dtw_unit_anchors,
        )
        if _opening_interpolation_ratio(dtw_aligned, lyric_phrases) < _opening_interpolation_ratio(
            aligned, lyric_phrases
        ):
            aligned = dtw_aligned

    aligned = guard_interpolated_timing(aligned)
    aligned = _inject_intro_adlib_notes(aligned, whisper_words)
    return aligned


def assess_alignment_fit(
    whisper_segments: list[TranscribedSegment],
    lyric_phrases: list[LyricPhrase],
    aligned_words: list[AlignedWord],
) -> AlignmentFitReport:
    """Score whether pasted lyrics are safe to force-align against Whisper."""

    whisper_tokens = [_normalize(w.text) for s in whisper_segments for w in s.words if _normalize(w.text)]
    lyric_tokens = [
        _normalize(word)
        for phrase in lyric_phrases
        for word in phrase.words
        if _normalize(word)
    ]
    lyric_count = len(lyric_tokens)
    whisper_count = len(whisper_tokens)
    token_match_ratio = (
        SequenceMatcher(a=whisper_tokens, b=lyric_tokens, autojunk=False).ratio()
        if lyric_tokens and whisper_tokens
        else 0.0
    )

    lyric_aligned = _lyric_aligned_slice(aligned_words, lyric_count)
    anchored = sum(1 for w in lyric_aligned if not w.interpolated)
    interpolated = len(lyric_aligned) - anchored
    anchored_ratio = anchored / len(lyric_aligned) if lyric_aligned else 0.0
    interpolated_ratio = interpolated / len(lyric_aligned) if lyric_aligned else 1.0
    max_interpolated_run = _max_interpolated_run(lyric_aligned)

    risky_phrases: list[int] = []
    offset = 0
    for idx, phrase in enumerate(lyric_phrases):
        size = len(phrase.words)
        if size <= 0:
            continue
        chunk = lyric_aligned[offset : offset + size]
        offset += size
        if not chunk:
            continue
        phrase_interp = sum(1 for w in chunk if w.interpolated)
        if phrase_interp == len(chunk) and len(chunk) >= 2:
            risky_phrases.append(idx)
        elif phrase_interp / len(chunk) > 0.65:
            risky_phrases.append(idx)

    warnings: list[str] = []
    if lyric_count > whisper_count * 1.35:
        warnings.append(
            "Pasted lyrics contain many more words than Whisper heard; "
            "extra words may be stretched across the wrong audio."
        )
    if whisper_count > lyric_count * 1.35:
        warnings.append(
            "Whisper heard many words that are not in the pasted lyrics "
            "(backing vocals or mis-transcription)."
        )
    if token_match_ratio < 0.4:
        warnings.append(
            "Pasted lyrics differ strongly from the Whisper transcript. "
            "Timing is unreliable until you fix the lyrics or use a stronger "
            "Whisper preset/model."
        )
    elif token_match_ratio < 0.58:
        warnings.append(
            "Pasted lyrics only partially match Whisper. Review interpolated "
            "notes in the editor."
        )
    if interpolated_ratio > 0.5:
        warnings.append(
            "More than half of the lyric words were not heard by Whisper and "
            "were guessed between anchors."
        )
    if max_interpolated_run >= 6:
        warnings.append(
            f"Up to {max_interpolated_run} lyric words in a row lack a Whisper "
            "anchor; they may drift over unrelated vocals."
        )
    if risky_phrases:
        joined = ", ".join(str(i) for i in risky_phrases[:6])
        warnings.append(f"Phrases with weak anchors: {joined}.")

    quality = "good"
    if (
        token_match_ratio < 0.4
        or interpolated_ratio > 0.5
        or (not lyric_aligned)
        or anchored_ratio < 0.2
    ):
        quality = "poor"
    elif (
        token_match_ratio < 0.58
        or interpolated_ratio > 0.28
        or max_interpolated_run >= 5
        or risky_phrases
    ):
        quality = "caution"

    return AlignmentFitReport(
        quality=quality,
        unreliable=quality == "poor",
        token_match_ratio=token_match_ratio,
        anchored_ratio=anchored_ratio,
        interpolated_ratio=interpolated_ratio,
        lyric_words=lyric_count,
        whisper_words=whisper_count,
        max_interpolated_run=max_interpolated_run,
        risky_phrases=risky_phrases,
        warnings=warnings,
    )


def guard_interpolated_timing(aligned_words: list[AlignedWord]) -> list[AlignedWord]:
    """Keep guessed lyric slots from spanning long gaps without Whisper support."""

    if not aligned_words:
        return aligned_words

    phrases = _chunk_aligned_phrases(aligned_words)
    guarded: list[AlignedWord] = []
    for phrase in phrases:
        guarded.extend(_guard_phrase_interpolation(phrase))
    for idx, word in enumerate(guarded):
        word.phrase_break_after = aligned_words[idx].phrase_break_after
    return guarded


def alignment_diagnostics(
    aligned_words: list[AlignedWord],
    lyric_phrases: list[LyricPhrase],
    *,
    gap_seconds: float | None = None,
    bpm: float | None = None,
    fit: AlignmentFitReport | None = None,
) -> list[str]:
    """Human-readable alignment summary lines for job logs."""

    if not aligned_words:
        return ["[align] no aligned words"]

    lines: list[str] = []
    phrase_sizes = [len(p.words) for p in lyric_phrases]
    offset = 0
    for idx, size in enumerate(phrase_sizes):
        if size <= 0:
            continue
        chunk = aligned_words[offset : offset + size]
        offset += size
        interp = sum(1 for w in chunk if w.interpolated)
        lines.append(
            f"[align] phrase {idx}: {len(chunk) - interp}/{len(chunk)} anchored, "
            f"{interp} interpolated"
        )

    first_anchor_idx = next(
        (i for i, w in enumerate(aligned_words) if not w.interpolated),
        None,
    )
    if first_anchor_idx is not None:
        anchor = aligned_words[first_anchor_idx]
        lines.append(
            f"[align] first anchor: index={first_anchor_idx} "
            f"text={anchor.text!r} start={anchor.start:.2f}s"
        )
    else:
        lines.append("[align] first anchor: none (all interpolated)")

    if gap_seconds is not None:
        lines.append(f"[align] gap candidate: {gap_seconds:.2f}s ({gap_seconds * 1000:.0f} ms)")

    if bpm is not None and phrase_sizes:
        from .ultrastar import seconds_to_beats

        first_size = phrase_sizes[0]
        first_phrase = aligned_words[:first_size]
        if first_phrase:
            start_beat = seconds_to_beats(first_phrase[0].start, bpm, (gap_seconds or 0.0) * 1000.0)
            end_word = first_phrase[-1]
            end_beat = seconds_to_beats(end_word.end, bpm, (gap_seconds or 0.0) * 1000.0)
            lines.append(
                f"[align] phrase 0 beat span: {start_beat:.1f} -> {end_beat:.1f}"
            )

    if fit is not None:
        lines.append(
            f"[align] fit quality={fit.quality} "
            f"token_match={fit.token_match_ratio:.2f} "
            f"anchored={fit.anchored_ratio:.2f} "
            f"interpolated={fit.interpolated_ratio:.2f}"
        )
        for warning in fit.warnings:
            lines.append(f"[align] warning: {warning}")

    return lines


def build_alignment_summary(
    aligned_words: list[AlignedWord],
    lyric_phrases: list[LyricPhrase],
    *,
    gap_seconds: float | None = None,
    gap_ms: float | None = None,
    bpm: float | None = None,
    fit: AlignmentFitReport | None = None,
) -> dict:
    """Structured alignment metrics for the job UI."""

    phrase_sizes = [len(p.words) for p in lyric_phrases]
    phrase_stats: list[dict] = []
    offset = 0
    for idx, size in enumerate(phrase_sizes):
        if size <= 0:
            continue
        chunk = aligned_words[offset : offset + size]
        offset += size
        interp = sum(1 for w in chunk if w.interpolated)
        phrase_stats.append(
            {
                "index": idx,
                "words": len(chunk),
                "anchored": len(chunk) - interp,
                "interpolated": interp,
            }
        )

    first_anchor_idx = next(
        (i for i, w in enumerate(aligned_words) if not w.interpolated),
        None,
    )
    first_anchor = None
    if first_anchor_idx is not None:
        anchor = aligned_words[first_anchor_idx]
        first_anchor = {
            "index": first_anchor_idx,
            "text": anchor.text,
            "start": round(anchor.start, 3),
        }

    summary: dict = {
        "phrases": phrase_stats,
        "first_anchor": first_anchor,
        "gap_seconds": gap_seconds,
        "gap_ms": gap_ms,
        "bpm": bpm,
    }
    if phrase_stats:
        summary["phrase0"] = phrase_stats[0]
    if fit is not None:
        summary.update(fit.to_dict())
    return summary


def write_alignment_summary(path: str | Path, summary: dict) -> None:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, indent=2), encoding="utf-8")


def write_alignment_meta(path: str | Path, aligned_words: list[AlignedWord]) -> None:
    payload = [
        {
            "text": w.text,
            "start": round(w.start, 3),
            "end": round(w.end, 3),
            "interpolated": w.interpolated,
        }
        for w in aligned_words
    ]
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def write_alignment_debug(
    path: str | Path,
    aligned_words: list[AlignedWord],
    *,
    window_seconds: float = 120.0,
) -> None:
    """Write early alignment timings to JSON for offline inspection."""

    payload = [
        {
            "text": w.text,
            "start": round(w.start, 3),
            "end": round(w.end, 3),
            "interpolated": w.interpolated,
            "phrase_break_after": w.phrase_break_after,
        }
        for w in aligned_words
        if w.start <= window_seconds
    ]
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------


@dataclass
class _LyricToken:
    text: str
    phrase_idx: int
    is_last_in_phrase: bool


def _flatten_lyrics(phrases: list[LyricPhrase]) -> Iterable[_LyricToken]:
    for p_idx, phrase in enumerate(phrases):
        n = len(phrase.words)
        for w_idx, word in enumerate(phrase.words):
            yield _LyricToken(
                text=word,
                phrase_idx=p_idx,
                is_last_in_phrase=(w_idx == n - 1),
            )


@dataclass
class _AlignUnit:
    """Alignment-only token mapped back to a lyric word index."""

    text: str
    lyric_index: int


_MAX_INTERPOLATED_WORD_SECONDS = 0.55
_MIN_INTERPOLATED_WORD_SECONDS = 0.12

_COMPOUND_SPLIT_RE = re.compile(r"[-/]+")
_PUNCT_RE = re.compile(r"[^\w']+", re.UNICODE)
_MAX_COMPOUND_PART_LEN = 6
_OPENING_INTERP_THRESHOLD = 0.5
_DTW_MATCH_THRESHOLD = 0.55


def _expand_lyric_units(lyric_words: list[_LyricToken]) -> list[_AlignUnit]:
    units: list[_AlignUnit] = []
    for idx, item in enumerate(lyric_words):
        parts = _compound_parts(item.text)
        if parts:
            for part in parts:
                units.append(_AlignUnit(text=part, lyric_index=idx))
        else:
            units.append(_AlignUnit(text=item.text, lyric_index=idx))
    return units


def _lyric_aligned_slice(
    aligned_words: list[AlignedWord],
    lyric_count: int,
) -> list[AlignedWord]:
    if lyric_count <= 0:
        return []
    if len(aligned_words) >= lyric_count:
        return aligned_words[-lyric_count:]
    return aligned_words


def _max_interpolated_run(words: list[AlignedWord]) -> int:
    longest = 0
    current = 0
    for word in words:
        if word.interpolated:
            current += 1
            longest = max(longest, current)
        else:
            current = 0
    return longest


def _chunk_aligned_phrases(words: list[AlignedWord]) -> list[list[AlignedWord]]:
    phrases: list[list[AlignedWord]] = []
    current: list[AlignedWord] = []
    for word in words:
        current.append(word)
        if word.phrase_break_after:
            phrases.append(current)
            current = []
    if current:
        phrases.append(current)
    return phrases


def _guard_phrase_interpolation(phrase: list[AlignedWord]) -> list[AlignedWord]:
    if not phrase:
        return phrase

    anchored_durations = [
        max(_MIN_INTERPOLATED_WORD_SECONDS, w.end - w.start)
        for w in phrase
        if not w.interpolated and w.end > w.start
    ]
    per_word = (
        min(_MAX_INTERPOLATED_WORD_SECONDS, sum(anchored_durations) / len(anchored_durations))
        if anchored_durations
        else _MAX_INTERPOLATED_WORD_SECONDS
    )

    out: list[AlignedWord] = []
    idx = 0
    while idx < len(phrase):
        word = phrase[idx]
        if not word.interpolated:
            out.append(word)
            idx += 1
            continue

        run_start = idx
        while idx < len(phrase) and phrase[idx].interpolated:
            idx += 1
        run_end = idx
        run_len = run_end - run_start

        left = out[-1] if out else None
        right = phrase[run_end] if run_end < len(phrase) else None
        if left is None and right is None:
            start = phrase[run_start].start
            for offset in range(run_len):
                slot_start = start + offset * per_word
                slot_end = slot_start + per_word
                out.append(
                    AlignedWord(
                        text=phrase[run_start + offset].text,
                        start=slot_start,
                        end=slot_end,
                        phrase_break_after=phrase[run_start + offset].phrase_break_after,
                        interpolated=True,
                    )
                )
            continue

        if left is None and right is not None:
            start = max(0.0, right.start - run_len * per_word)
            for offset in range(run_len):
                slot_start = start + offset * per_word
                slot_end = min(right.start, slot_start + per_word)
                out.append(
                    AlignedWord(
                        text=phrase[run_start + offset].text,
                        start=slot_start,
                        end=slot_end,
                        phrase_break_after=phrase[run_start + offset].phrase_break_after,
                        interpolated=True,
                    )
                )
            continue

        if left is not None and right is None:
            start = left.end
            for offset in range(run_len):
                slot_start = start + offset * per_word
                slot_end = slot_start + per_word
                out.append(
                    AlignedWord(
                        text=phrase[run_start + offset].text,
                        start=slot_start,
                        end=slot_end,
                        phrase_break_after=phrase[run_start + offset].phrase_break_after,
                        interpolated=True,
                    )
                )
            continue

        gap = max(0.0, right.start - left.end)  # type: ignore[union-attr]
        allowed = min(gap, run_len * per_word)
        step = allowed / run_len if run_len else per_word
        for offset in range(run_len):
            slot_start = left.end + offset * step  # type: ignore[union-attr]
            slot_end = left.end + (offset + 1) * step  # type: ignore[union-attr]
            out.append(
                AlignedWord(
                    text=phrase[run_start + offset].text,
                    start=slot_start,
                    end=max(slot_start, slot_end),
                    phrase_break_after=phrase[run_start + offset].phrase_break_after,
                    interpolated=True,
                )
            )
    return out


def _compound_parts(token: str) -> list[str] | None:
    """Split hyphenated ad-lib tokens into repeated alignment fragments."""

    if not _COMPOUND_SPLIT_RE.search(token):
        return None
    raw_parts = [piece for piece in _COMPOUND_SPLIT_RE.split(token) if piece.strip()]
    if len(raw_parts) < 2:
        return None
    norms = [_normalize(part) for part in raw_parts]
    if not all(norm for norm in norms):
        return None
    if all(len(norm) <= _MAX_COMPOUND_PART_LEN for norm in norms) or len(set(norms)) == 1:
        return raw_parts
    return None


def _anchors_from_sequence_matcher(
    whisper_words: list[TranscribedWord],
    whisper_norm: list[str],
    units: list[_AlignUnit],
    unit_norm: list[str],
) -> dict[int, tuple[float, float]]:
    matcher = SequenceMatcher(a=whisper_norm, b=unit_norm, autojunk=False)
    anchors: dict[int, tuple[float, float]] = {}
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                anchors[j1 + k] = (
                    whisper_words[i1 + k].start,
                    whisper_words[i1 + k].end,
                )
        elif tag == "replace":
            for wi in range(i1, i2):
                best_j = -1
                best_ratio = _DTW_MATCH_THRESHOLD
                for uj in range(j1, j2):
                    if uj in anchors:
                        continue
                    ratio = _similarity(whisper_norm[wi], unit_norm[uj])
                    if ratio > best_ratio:
                        best_ratio = ratio
                        best_j = uj
                if best_j >= 0:
                    ww = whisper_words[wi]
                    anchors[best_j] = (ww.start, ww.end)
    return anchors


def _anchors_from_dtw(
    whisper_words: list[TranscribedWord],
    whisper_norm: list[str],
    units: list[_AlignUnit],
    unit_norm: list[str],
) -> dict[int, tuple[float, float]]:
    n = len(whisper_norm)
    m = len(unit_norm)
    if n == 0 or m == 0:
        return {}

    inf = 10**9
    dp = [[inf] * (m + 1) for _ in range(n + 1)]
    back: list[list[tuple[str, int, int] | None]] = [[None] * (m + 1) for _ in range(n + 1)]
    dp[0][0] = 0

    for i in range(n + 1):
        for j in range(m + 1):
            if dp[i][j] == inf:
                continue
            if i < n and j < m:
                sim = _similarity(whisper_norm[i], unit_norm[j])
                cost = dp[i][j] + (0.0 if sim >= _DTW_MATCH_THRESHOLD else 1.0 - sim)
                if cost < dp[i + 1][j + 1]:
                    dp[i + 1][j + 1] = cost
                    back[i + 1][j + 1] = ("match", i, j)
            if i < n and dp[i][j] + 0.35 < dp[i + 1][j]:
                dp[i + 1][j] = dp[i][j] + 0.35
                back[i + 1][j] = ("skip_w", i, j)
            if j < m and dp[i][j] + 0.55 < dp[i][j + 1]:
                dp[i][j + 1] = dp[i][j] + 0.55
                back[i][j + 1] = ("skip_u", i, j)

    anchors: dict[int, tuple[float, float]] = {}
    i, j = n, m
    while i > 0 or j > 0:
        step = back[i][j]
        if step is None:
            if i > 0:
                i -= 1
            elif j > 0:
                j -= 1
            else:
                break
            continue
        tag, pi, pj = step
        if tag == "match":
            anchors[pj] = (whisper_words[pi].start, whisper_words[pi].end)
            i, j = pi, pj
        elif tag == "skip_w":
            i, j = pi, j
        else:
            i, j = i, pj
    return anchors


def _merge_unit_anchors_to_lyrics(
    unit_anchors: dict[int, tuple[float, float]],
    units: list[_AlignUnit],
    lyric_count: int,
) -> dict[int, tuple[float, float]]:
    grouped: list[list[tuple[float, float]]] = [[] for _ in range(lyric_count)]
    for unit_idx, times in unit_anchors.items():
        if 0 <= unit_idx < len(units):
            grouped[units[unit_idx].lyric_index].append(times)

    merged: dict[int, tuple[float, float]] = {}
    for lyric_idx, spans in enumerate(grouped):
        if not spans:
            continue
        merged[lyric_idx] = (min(s for s, _ in spans), max(e for _, e in spans))
    return merged


def _enforce_monotonic_anchors(
    anchors: dict[int, tuple[float, float]],
) -> dict[int, tuple[float, float]]:
    if not anchors:
        return anchors
    ordered = sorted(anchors.items())
    out: dict[int, tuple[float, float]] = {}
    prev_end = -1.0
    for idx, (start, end) in ordered:
        if start < prev_end:
            start = prev_end
        if end < start:
            end = start
        out[idx] = (start, end)
        prev_end = end
    return out


def _opening_interpolation_ratio(
    aligned_words: list[AlignedWord],
    lyric_phrases: list[LyricPhrase],
) -> float:
    if not lyric_phrases or not lyric_phrases[0].words:
        return 0.0
    size = len(lyric_phrases[0].words)
    chunk = aligned_words[:size]
    if not chunk:
        return 0.0
    return sum(1 for w in chunk if w.interpolated) / len(chunk)


def _similarity(a: str, b: str) -> float:
    """Return character-level similarity in [0, 1] using SequenceMatcher."""

    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return SequenceMatcher(a=a, b=b, autojunk=False).ratio()


def _normalize(token: str) -> str:
    """Lowercase, strip diacritics + punctuation. Empty string for ``''``."""

    decomposed = unicodedata.normalize("NFD", token)
    no_marks = "".join(c for c in decomposed if not unicodedata.combining(c))
    cleaned = _PUNCT_RE.sub("", no_marks).lower()
    return cleaned


def _build_aligned(
    lyric_words: list[_LyricToken],
    anchors: dict[int, tuple[float, float]],
    whisper_segments: list[TranscribedSegment],
    *,
    units: list[_AlignUnit] | None = None,
    unit_anchors: dict[int, tuple[float, float]] | None = None,
) -> list[AlignedWord]:
    n = len(lyric_words)

    # Audio span we are willing to interpolate inside.
    audio_start = whisper_segments[0].words[0].start if whisper_segments else 0.0
    audio_end = whisper_segments[-1].words[-1].end if whisper_segments else audio_start

    # Times for every lyric token; fill anchored ones first, then interpolate
    # the gaps between successive anchors so the inserts get plausible timing.
    times: list[tuple[float, float] | None] = [anchors.get(i) for i in range(n)]

    last_known = -1
    for i in range(n):
        if times[i] is not None:
            if last_known >= 0 and i - last_known > 1:
                _interpolate_range(times, last_known, i)
            last_known = i

    # Trailing tail (lyric words after the last anchor): spread between the
    # last anchor's end and the audio end.
    if last_known >= 0 and last_known < n - 1:
        _interpolate_tail(times, last_known, n, audio_end)

    # Leading head (lyric words before the first anchor).
    first_known = next((i for i in range(n) if anchors.get(i) is not None), -1)
    if first_known > 0:
        _interpolate_head(times, first_known, audio_start)

    # Final fallback: if we still have None entries (no anchors at all) just
    # spread evenly across the audio span.
    _fill_remaining(times, audio_start, audio_end)
    _enforce_monotonic_times(times)

    out: list[AlignedWord] = []
    for i, item in enumerate(lyric_words):
        start, end = times[i]  # type: ignore[misc]
        if end < start:
            end = start
        out.append(
            AlignedWord(
                text=item.text,
                start=float(start),
                end=float(end),
                phrase_break_after=item.is_last_in_phrase and i != n - 1,
                interpolated=anchors.get(i) is None,
            )
        )
    if units is not None and unit_anchors is not None:
        out = _split_multi_hit_words(out, lyric_words, units, unit_anchors)
    return out


def _enforce_monotonic_times(times: list[tuple[float, float] | None]) -> None:
    prev_end = -1.0
    for i in range(len(times)):
        if times[i] is None:
            continue
        start, end = times[i]  # type: ignore[misc]
        if start < prev_end:
            start = prev_end
        if end < start:
            end = start
        times[i] = (start, end)
        prev_end = end


def _interpolate_range(
    times: list[tuple[float, float] | None],
    left: int,
    right: int,
) -> None:
    """Linearly interpolate between two known anchors at ``left`` and ``right``.

    If the anchors are adjacent in time (right_start <= left_end) the
    inserted words collapse to zero-width slots between them; the beat
    quantizer's ``min_note_duration`` will still give them a playable
    duration. We do *not* push the right anchor later because that would
    break its tight timing.
    """

    left_end = times[left][1]  # type: ignore[index]
    right_start = times[right][0]  # type: ignore[index]
    gap = right - left
    if right_start < left_end:
        right_start = left_end
    step = (right_start - left_end) / gap
    for k in range(1, gap):
        s = left_end + step * (k - 1)
        e = left_end + step * k
        times[left + k] = (s, e)


def _interpolate_tail(
    times: list[tuple[float, float] | None],
    last_known: int,
    n: int,
    audio_end: float,
) -> None:
    last_end = times[last_known][1]  # type: ignore[index]
    remaining = n - last_known - 1
    span = max(audio_end - last_end, 0.5 * remaining)
    step = span / remaining
    for k in range(1, remaining + 1):
        s = last_end + step * (k - 1)
        e = last_end + step * k
        times[last_known + k] = (s, e)


def _interpolate_head(
    times: list[tuple[float, float] | None],
    first_known: int,
    audio_start: float,
) -> None:
    first_start = times[first_known][0]  # type: ignore[index]
    span = max(first_start - audio_start, 0.5 * first_known)
    step = span / first_known
    for k in range(first_known):
        s = audio_start + step * k
        e = audio_start + step * (k + 1)
        times[k] = (s, e)


def _fill_remaining(
    times: list[tuple[float, float] | None],
    audio_start: float,
    audio_end: float,
) -> None:
    n = len(times)
    if all(t is None for t in times):
        span = max(audio_end - audio_start, float(n) * 0.5)
        step = span / max(n, 1)
        for i in range(n):
            times[i] = (audio_start + i * step, audio_start + (i + 1) * step)
        return
    # Spot-fill any remaining None by mirroring neighbours. The interpolation
    # functions above already cover all the structured cases, so this is a
    # belt-and-suspenders fallback.
    for i in range(n):
        if times[i] is not None:
            continue
        prev = next((times[j] for j in range(i - 1, -1, -1) if times[j] is not None), None)
        nxt = next((times[j] for j in range(i + 1, n) if times[j] is not None), None)
        if prev and nxt:
            mid = 0.5 * (prev[1] + nxt[0])
            times[i] = (prev[1], mid)
        elif prev:
            times[i] = (prev[1], prev[1] + 0.3)
        elif nxt:
            times[i] = (max(nxt[0] - 0.3, 0.0), nxt[0])
        else:
            times[i] = (audio_start, audio_end)


def _split_multi_hit_words(
    aligned: list[AlignedWord],
    lyric_words: list[_LyricToken],
    units: list[_AlignUnit],
    unit_anchors: dict[int, tuple[float, float]],
) -> list[AlignedWord]:
    """Expand repeated compound ad-lib tokens into one note per Whisper hit."""

    grouped: list[list[tuple[float, float]]] = [[] for _ in lyric_words]
    for unit_idx, times in unit_anchors.items():
        if 0 <= unit_idx < len(units):
            grouped[units[unit_idx].lyric_index].append(times)

    out: list[AlignedWord] = []
    for idx, word in enumerate(aligned):
        spans = grouped[idx] if idx < len(grouped) else []
        if len(spans) < 2:
            out.append(word)
            continue
        spans = sorted(spans, key=lambda item: item[0])
        parts = _compound_parts(word.text) or [word.text]
        if len(parts) < 2:
            out.append(word)
            continue
        for part_idx, (start, end) in enumerate(spans):
            text = parts[part_idx] if part_idx < len(parts) else parts[-1]
            out.append(
                AlignedWord(
                    text=text,
                    start=float(start),
                    end=float(end),
                    phrase_break_after=False,
                    interpolated=False,
                )
            )
        if out:
            out[-1].phrase_break_after = word.phrase_break_after
    return out


def _inject_intro_adlib_notes(
    aligned: list[AlignedWord],
    whisper_words: list[TranscribedWord],
) -> list[AlignedWord]:
    """Prepend early Whisper hits that occur before the first anchored lyric."""

    if not aligned or not whisper_words:
        return aligned
    first_anchor = next((w for w in aligned if not w.interpolated), None)
    if first_anchor is None:
        return aligned
    cutoff = max(0.0, first_anchor.start - 0.15)
    intro_hits = [w for w in whisper_words if w.end <= cutoff]
    if not intro_hits:
        return aligned
    intro_words = [
        AlignedWord(
            text=w.text,
            start=w.start,
            end=w.end,
            phrase_break_after=False,
            interpolated=False,
        )
        for w in intro_hits
    ]
    intro_words[-1].phrase_break_after = True
    return intro_words + aligned


def _without_anchors(
    lyric_words: list[_LyricToken],
    whisper_segments: list[TranscribedSegment],
) -> list[AlignedWord]:
    """Whisper produced nothing usable: spread lyrics evenly over the audio."""

    audio_start = whisper_segments[0].words[0].start if whisper_segments else 0.0
    audio_end = (
        whisper_segments[-1].words[-1].end
        if whisper_segments
        else audio_start + len(lyric_words) * 0.5
    )
    span = max(audio_end - audio_start, len(lyric_words) * 0.5)
    step = span / max(len(lyric_words), 1)
    out: list[AlignedWord] = []
    n = len(lyric_words)
    for i, item in enumerate(lyric_words):
        s = audio_start + i * step
        e = audio_start + (i + 1) * step
        out.append(
            AlignedWord(
                text=item.text,
                start=s,
                end=e,
                phrase_break_after=item.is_last_in_phrase and i != n - 1,
                interpolated=True,
            )
        )
    return out
