#!/usr/bin/env python3
"""Shared helpers for the paper-translation-evidence skill.

Standard library only. All files are UTF-8 and use LF newlines so that the
scripts behave the same on Linux (evaluation container) and Windows.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

SKILL_VERSION = "1.1.0"
SKILL_SLUG = "paper-translation-evidence"

# ---------------------------------------------------------------------------
# Console / IO helpers
# ---------------------------------------------------------------------------

def setup_stdio() -> None:
    """Make stdout/stderr UTF-8 on consoles that default to a legacy codepage."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def ensure_dir(path) -> Path:
    p = Path(path)
    p.mkdir(parents=True, exist_ok=True)
    return p


def _open(path, mode):
    return open(path, mode, encoding="utf-8", newline="\n")


def read_json(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


def write_json(path, obj) -> None:
    ensure_dir(Path(path).parent)
    with _open(path, "w") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")


def read_jsonl(path, tolerant: bool = False):
    records = []
    bad = []
    if not Path(path).exists():
        return records, bad
    with open(path, "r", encoding="utf-8-sig") as f:
        for lineno, raw in enumerate(f, 1):
            line = raw.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except Exception as exc:  # noqa: BLE001
                if tolerant:
                    bad.append({"line": lineno, "error": str(exc), "text": line[:200]})
                else:
                    raise
    if tolerant:
        return records, bad
    return records


def write_jsonl(path, records) -> None:
    ensure_dir(Path(path).parent)
    with _open(path, "w") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def read_text(path) -> str:
    with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
        return f.read()


def write_text(path, text: str) -> None:
    ensure_dir(Path(path).parent)
    with _open(path, "w") as f:
        f.write(text)


def sha1_text(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Text utilities
# ---------------------------------------------------------------------------

CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
WORD_RE = re.compile(r"[A-Za-z0-9]+(?:[-'\u2019][A-Za-z0-9]+)*")
TERMINAL_RE = re.compile(r"[.!?\u3002\uff01\uff1f:;\uff1a\uff1b][\"'\u201d\u2019\)\]]?\s*$")

STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "if", "then", "else", "of", "to",
    "in", "on", "at", "by", "for", "with", "from", "as", "is", "are", "was",
    "were", "be", "been", "being", "am", "do", "does", "did", "done", "has",
    "have", "had", "having", "this", "that", "these", "those", "it", "its",
    "we", "our", "ours", "us", "they", "them", "their", "theirs", "he", "she",
    "his", "her", "his", "hers", "i", "you", "your", "yours", "which", "who",
    "whom", "whose", "what", "when", "where", "why", "how", "than", "so",
    "such", "not", "no", "nor", "can", "could", "may", "might", "must",
    "shall", "should", "will", "would", "also", "very", "more", "most",
    "less", "least", "some", "any", "all", "each", "every", "both", "few",
    "many", "much", "other", "others", "another", "into", "onto", "over",
    "under", "between", "among", "through", "during", "before", "after",
    "above", "below", "up", "down", "out", "off", "about", "against", "per",
    "via", "yet", "still", "here", "there", "only", "just", "even", "well",
    "however", "therefore", "thus", "hence", "while", "whereas", "although",
    "though", "because", "since", "whether", "within", "without", "upon",
    "toward", "towards", "including", "include", "includes", "included",
    "using", "use", "used", "uses", "based", "one", "two", "three", "first",
    "second", "third", "new", "novel", "recent", "recently", "e.g.", "i.e.",
    "et", "al.", "al", "fig", "fig.", "figure", "table", "eq", "eq.",
    "section", "respectively", "et al", "we show", "we propose", "we present",
}


def normalize_ws(text: str) -> str:
    return re.sub(r"[ \t\u00a0]+", " ", re.sub(r"\s+", " ", text or "")).strip()


def word_count(text: str) -> int:
    """Count Latin/number tokens plus CJK characters (a stable work proxy)."""
    text = text or ""
    latin = len(WORD_RE.findall(text))
    cjk = len(CJK_RE.findall(text))
    return latin + cjk


def cjk_count(text: str) -> int:
    return len(CJK_RE.findall(text or ""))


def ends_with_terminal(text: str) -> bool:
    return bool(TERMINAL_RE.search((text or "").rstrip()))


def shorten(text: str, limit: int = 160) -> str:
    text = normalize_ws(text)
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + "\u2026"


def excerpt(text: str, needle: str = "", radius: int = 70) -> str:
    """Return a short excerpt, centred on needle when it can be found."""
    text = normalize_ws(text)
    if needle:
        idx = text.lower().find(needle.lower())
        if idx >= 0:
            start = max(0, idx - radius)
            end = min(len(text), idx + len(needle) + radius)
            return ("\u2026" if start > 0 else "") + text[start:end] + (
                "\u2026" if end < len(text) else ""
            )
    return shorten(text, radius * 2)


# ---------------------------------------------------------------------------
# Case helpers
# ---------------------------------------------------------------------------

def find_case_id(case: dict, fallback: str = "") -> str:
    if not isinstance(case, dict):
        return fallback
    for key in ("case_id", "caseId", "id", "task_id", "taskId", "slug"):
        val = case.get(key)
        if isinstance(val, (str, int)) and str(val).strip():
            return str(val).strip()
    meta = case.get("meta")
    if isinstance(meta, dict):
        for key in ("case_id", "id"):
            val = meta.get(key)
            if isinstance(val, (str, int)) and str(val).strip():
                return str(val).strip()
    return fallback


def guess_languages(case: dict, task_text: str = ""):
    """Return (source_lang, target_lang) from case metadata, defaulting en->zh."""
    source, target = "en", "zh"
    blob = ""
    if isinstance(case, dict):
        for key in ("language_pair", "languages", "translation", "language"):
            if key in case:
                blob += " " + json.dumps(case[key], ensure_ascii=False)
        for key in ("source_language", "source_lang", "from"):
            if isinstance(case.get(key), str):
                source = case[key][:8].lower().split("-")[0]
        for key in ("target_language", "target_lang", "to"):
            if isinstance(case.get(key), str):
                target = case[key][:8].lower().split("-")[0]
    blob += " " + (task_text or "")
    low = blob.lower()
    if target == "zh" and ("translate into english" in low or "译为英文" in blob or "翻译成英文" in blob):
        target = "en"
    if re.search(r"(?:target[_ ]?lang(?:uage)?|目标语言|\"to\")\s*[:=：]?\s*\"?(zh|chinese|中文)", low):
        target = "zh"
    if re.search(r"(?:target[_ ]?lang(?:uage)?|目标语言|\"to\")\s*[:=：]?\s*\"?(en|english|英文)", low):
        target = "en"
    return source, target


def language_name(code: str) -> str:
    return {"zh": "zh-CN", "en": "en", "ja": "ja", "de": "de", "fr": "fr"}.get(code, code)


# ---------------------------------------------------------------------------
# Sentence segmentation (bilingual, deterministic)
# ---------------------------------------------------------------------------

EN_ABBREV = {
    "mr", "mrs", "ms", "dr", "prof", "jr", "sr", "st", "mt", "vs", "etc",
    "fig", "figs", "eq", "eqs", "ref", "refs", "no", "vol", "pp", "p", "al",
    "inc", "ltd", "co", "corp", "approx", "cf", "resp", "ed", "eds", "est",
    "sec", "tab", "ch", "chap", "sect", "e.g", "i.e", "u.s", "u.k", "ph.d",
}


def split_sentences(text: str, lang: str = "en"):
    """Split a paragraph into sentences without breaking common abbreviations/decimals.

    Deterministic and dependency-free. Used both for sentence-level alignment and
    for detecting omitted sentences (a translation must account for every source sentence).
    """
    t = normalize_ws(text or "")
    if not t:
        return []
    if (lang or "en").lower().startswith("zh") or cjk_count(t) > max(4, len(t) * 0.2):
        parts = re.split(r"(?<=[\u3002\uff01\uff1f!?])[\"'\u201d\u2019\uff09)\]]*\s*", t)
        return [p.strip() for p in parts if p.strip()]
    out = []
    start = 0
    i = 0
    n = len(t)
    while i < n:
        ch = t[i]
        if ch in ".!?":
            j = i + 1
            while j < n and t[j] in "\"'\u201d\u2019)]":
                j += 1
            rest = t[j:]
            boundary = (j >= n) or bool(re.match(r"\s+[\"'\u201c\u2018(\[A-Z0-9]", rest))
            if boundary and ch == ".":
                m = re.search(r"([A-Za-z]+)\.$", t[start:i + 1])
                tok = m.group(1).lower() if m else ""
                # dotted abbreviations like e.g. / i.e. / U.S.: the regex sees only last letter
                if tok in EN_ABBREV:
                    i += 1
                    continue
                if len(tok) == 1 and j < n:
                    # initials (J. Smith) and dotted abbreviations; do not split inside a sentence
                    i += 1
                    continue
            if boundary:
                out.append(t[start:j].strip())
                start = j
                i = j
                continue
        i += 1
    tail = t[start:].strip()
    if tail:
        out.append(tail)
    return [p for p in out if p]


def normalize_math_span(inner: str) -> str:
    """Normalise semantically-equivalent LaTeX/Unicode math so cosmetic variants do not fail QA."""
    s = inner or ""
    s = s.replace("\u2212", "-").replace("\u00a0", " ")
    s = re.sub(r"\\(?:left|right|displaystyle|textstyle)\b", "", s)
    s = re.sub(r"\\[dt]frac\b", r"\\frac", s)
    s = re.sub(r"\\(?:,|;|!|:|quad|qquad)\b", "", s)
    s = re.sub(r"\\[,;!]", "", s)
    s = re.sub(r"\s+", "", s)
    # single-token sub/superscript braces: x_{i} == x_i, x^{2} == x^2 (multi-token braces kept)
    prev = None
    while prev != s:
        prev = s
        s = re.sub(r"([_^])\{([A-Za-z0-9])\}", r"\1\2", s)
    s = s.replace("\u00b7", "*").replace("\u00d7", "*")
    s = re.sub(r"\\(?:cdot|times)\b", "*", s)
    return s


def load_segments(path):
    recs, bad = read_jsonl(path, tolerant=True)
    return recs, bad


def segment_index(segments):
    return {s["id"]: s for s in segments}


def make_excerpt_evidence(seg: dict, quote: str = "") -> dict:
    return {
        "segment_id": seg.get("id"),
        "locator": seg.get("locator"),
        "page_start": seg.get("page_start"),
        "page_end": seg.get("page_end"),
        "section": seg.get("section"),
        "quote": quote or shorten(seg.get("source", ""), 240),
    }
