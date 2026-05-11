"""Split a word into syllables and distribute its time interval.

The reference UltraStar songs (see ``Example/Coldplay - Yellow.txt``) put
**one note per syllable** and use ``~`` continuation notes for long held
vowels (``ye`` + ``llow``, ``ye`` + ``llow`` + ``~``). To get close to that
quality automatically we use ``pyphen``, which ships hyphenation
dictionaries for ~50 languages in ~80 KB.

If ``pyphen`` is not installed the module degrades to "one syllable per
word" so the rest of the pipeline keeps working.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from functools import lru_cache

logger = logging.getLogger(__name__)


@dataclass
class SyllableSpan:
    """A syllable plus the time slice of the word it covers."""

    text: str
    start: float
    end: float
    is_continuation: bool = False  # True for trailing "~" tilde notes


# ---------------------------------------------------------------------------
# Splitting
# ---------------------------------------------------------------------------


_LEADING_PUNCT_RE = re.compile(r"^[^\w']+", re.UNICODE)
_TRAILING_PUNCT_RE = re.compile(r"[^\w']+$", re.UNICODE)


def split_word(word: str, lang: str | None = None) -> list[str]:
    """Return ``["yel", "low"]`` for ``"yellow"``; ``[word]`` if no split.

    Punctuation is preserved on the **first** and **last** syllables so the
    output remains a faithful rendering of the original token.
    """

    if not word.strip():
        return [word]

    leading_match = _LEADING_PUNCT_RE.match(word)
    trailing_match = _TRAILING_PUNCT_RE.search(word)
    leading = leading_match.group(0) if leading_match else ""
    trailing = trailing_match.group(0) if trailing_match else ""
    core = word[len(leading) : len(word) - len(trailing)]

    if not core or len(core) <= 2:
        return [word]

    pyphen_dict = _get_pyphen(lang)
    if pyphen_dict is None:
        return [word]

    try:
        hyphenated = pyphen_dict.inserted(core)
    except Exception:
        return [word]

    parts = [p for p in hyphenated.split("-") if p]
    if len(parts) <= 1:
        return [word]

    parts[0] = leading + parts[0]
    parts[-1] = parts[-1] + trailing
    return parts


@lru_cache(maxsize=8)
def _get_pyphen(lang: str | None):
    """Cached pyphen dictionary loader; returns ``None`` on any failure."""

    try:
        import pyphen
    except ImportError:
        logger.debug("pyphen not installed; syllabification disabled.")
        return None

    candidates: list[str] = []
    if lang:
        candidates.append(lang)
        if "-" in lang or "_" in lang:
            candidates.append(re.split(r"[-_]", lang)[0])
        else:
            candidates.append(_guess_locale(lang))
    candidates.append("en_US")
    candidates.append("en_GB")

    seen: set[str] = set()
    for code in candidates:
        if not code or code in seen:
            continue
        seen.add(code)
        try:
            return pyphen.Pyphen(lang=code)
        except (KeyError, OSError):
            continue
    return None


def _guess_locale(short: str) -> str:
    """Map ``"en"`` -> ``"en_US"`` etc. for pyphen's locale-style codes."""

    short = short.lower()
    table = {
        "en": "en_US",
        "sv": "sv_SE",
        "de": "de_DE",
        "fr": "fr_FR",
        "es": "es_ES",
        "pt": "pt_PT",
        "it": "it_IT",
        "nl": "nl_NL",
        "no": "nb_NO",
        "da": "da_DK",
        "fi": "fi_FI",
        "pl": "pl_PL",
    }
    return table.get(short, short)


# ---------------------------------------------------------------------------
# Time distribution
# ---------------------------------------------------------------------------


def distribute_interval(
    syllables: list[str],
    start: float,
    end: float,
    *,
    avg_syllable_duration: float | None = None,
    held_factor: float = 2.0,
    held_min_seconds: float = 0.4,
) -> list[SyllableSpan]:
    """Slice ``[start, end]`` between ``syllables`` proportional to length.

    If the **last** syllable would end up much longer than the song's
    average syllable duration (``avg_syllable_duration * held_factor``) it
    is split in two: a normal note for the consonant onset, plus a trailing
    ``~`` continuation note that holds the vowel out to the original end.
    This mimics how the manual reference song splits long held syllables.
    """

    if not syllables:
        return []
    if end <= start:
        end = start + 0.05 * len(syllables)

    weights = [max(1, len(_strip_punct(s))) for s in syllables]
    total_weight = sum(weights)
    span = end - start

    spans: list[SyllableSpan] = []
    cursor = start
    for i, syl in enumerate(syllables):
        portion = span * weights[i] / total_weight
        s_end = cursor + portion if i < len(syllables) - 1 else end
        spans.append(SyllableSpan(text=syl, start=cursor, end=s_end))
        cursor = s_end

    if avg_syllable_duration and len(spans) >= 1:
        last = spans[-1]
        last_dur = last.end - last.start
        threshold = max(avg_syllable_duration * held_factor, held_min_seconds)
        if last_dur > threshold:
            split_at = last.start + threshold * 0.6
            held_text = "~"
            spans[-1] = SyllableSpan(text=last.text, start=last.start, end=split_at)
            spans.append(
                SyllableSpan(
                    text=held_text,
                    start=split_at,
                    end=last.end,
                    is_continuation=True,
                )
            )

    return spans


def _strip_punct(token: str) -> str:
    """Strip punctuation for character-count weighting only."""

    return _LEADING_PUNCT_RE.sub("", _TRAILING_PUNCT_RE.sub("", token))
