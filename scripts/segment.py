#!/usr/bin/env python3
"""Segment extracted paper text into stable, locatable translation units.

Usage:
    python3 segment.py --raw work/raw_pages.json --out-dir work

Outputs (under --out-dir):
    segments.jsonl          one segment per line (id, type, locator, page(s), section, source, translatable ...)
    source_numbered.md      human/agent-readable numbered source
    segmentation_report.json counts, merges, removed headers, warnings
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pipeline_lib import (  # noqa: E402
    ends_with_terminal,
    ensure_dir,
    normalize_ws,
    read_json,
    setup_stdio,
    sha1_text,
    shorten,
    split_sentences,
    word_count,
    write_json,
    write_jsonl,
    write_text,
)
from extract_pdf import (  # noqa: E402
    HEAD_LINE_RE, SECTION_WORD_RE, clean_text_block, join_lines,
    looks_like_heading_text, smart_join,
)

SECTION_NAMES = (
    "abstract", "introduction", "background", "related work", "literature review",
    "methods", "method", "methodology", "materials and methods", "data",
    "experimental", "experiments", "results", "discussion", "conclusion",
    "conclusions", "limitations", "acknowledgements", "acknowledgments",
    "funding", "data availability", "code availability", "author contributions",
    "conflict of interest", "conflicts of interest", "competing interests",
    "references", "bibliography", "appendix", "supplementary", "keywords",
    "key words", "index terms", "ethics statement", "consent", "abbreviations",
)
REF_HEADINGS = {"references", "bibliography", "literature cited", "参考文献"}
BULLET_RE = re.compile(r"^[\u2022\u25cf\u25aa\u25e6\u25a0\u2023\u2043\-\*\u00b7]\s+")
PAGE_NUM_RE = re.compile(r"^(?:page\s*)?\d{1,4}(?:\s*(?:/|of)\s*\d{1,4})?$|^[ivxlcdm]{1,6}$", re.I)
META_RE = re.compile(
    r"^(?:arxiv:|doi:|https?://|www\.|received\b|accepted\b|published\b|copyright\b|"
    r"\u00a9|this article is licensed|open access|preprint\b|under review\b|"
    r"keywords?\b|key words\b|index terms\b|journal homepage|contents lists available|"
    r"vol(?:ume)?\.?\s*\d+|issn\b|isbn\b|available online|www\.|downloaded from|"
    r"proceedings\b|conference on\b|published as\b|workshop\b|"
    r"\d{1,2}(?:st|nd|rd|th)\s+conference\b|"
    r"provided proper attribution|attribution is provided|this (?:work|version) is|"
    r"to appear in|submitted to|preprint under|license to arXiv)",
    re.I,
)
FOOTNOTE_RE = re.compile(
    r"^[\*\u2217\u2020\u2021\u00a7\u00b6]\s*|^(?:corresponding author|e-?mail\s*:|present address|"
    r"equal contribution|these authors contributed|\u2020\u2021|\*\s*equal)",
    re.I,
)
ABSTRACT_RE = re.compile(r"^(abstract|summary)\b[\s:.\u2014\u2013\-]*", re.I)
CAPTION_RE = re.compile(
    r"^(?:fig(?:ure)?s?\.?|table|tab\.|scheme|chart|box|plate|algorithm|listing|"
    r"extended\s+data\s+fig(?:ure)?\.?|supplementary\s+(?:fig(?:ure)?|table)\.?)\s*"
    r"(?:S?\d+[A-Za-z]?|[IVX]+)(?:\s*[:.\u2014\u2013\-|]|\s*$|\s+[A-Z])",
    re.I,
)
TABLE_CAPTION_RE = re.compile(
    r"^(?:table|tab\.)\s*(?:S?\d+[A-Za-z]?|[IVX]+)(?:\s*[:.\u2014\u2013\-|]|\s*$|\s+[A-Z])", re.I
)
MATH_CHARS = set("=+\u2212-\u00d7\u00f7\u00b1\u2248\u2264\u2265\u2260\u221e\u2211\u220f\u222b\u221a\u2202\u2207"
                 "\u03b1\u03b2\u03b3\u03b4\u03b5\u03b6\u03b7\u03b8\u03b9\u03ba\u03bb\u03bc\u03bd\u03be\u03c0"
                 "\u03c1\u03c3\u03c4\u03c5\u03c6\u03c7\u03c8\u03c9\u0393\u0394\u0398\u039b\u039e\u03a0\u03a3"
                 "\u03a6\u03a8\u03a9^_{}[]()<>|/\\")
GREEK_OR_MATH_RE = re.compile(r"[=+\u2212\u00d7\u00f7\u00b1\u2248\u2264\u2265\u2211\u220f\u222b\u221a\u2202\u2207\u0370-\u03ff^_{}\\]")


def looks_like_heading(text: str) -> bool:
    t = text.strip()
    if not t or len(t) > 130:
        return False
    # strip leading section numbering for name checks
    core = re.sub(r"^(?:\d+(?:\.\d+)*\.?|[IVXLC]+\.)\s*", "", t).strip()
    core_low = core.lower().rstrip(" :.")
    if core_low in SECTION_NAMES:
        return True
    if looks_like_heading_text(t):
        return not t.endswith(".") or bool(re.match(r"^\d+(\.\d+)*\.?\s+\S", t)) and len(t.split()) <= 9
    # numbered heading: "3.2 Training objective" / "4. Results"
    m = re.match(r"^(\d+(?:\.\d+)*)\.?\s+([A-Z][^.!?]{2,90})$", t)
    if m and len(t.split()) <= 14 and not re.search(r"[,;]\s*$", t):
        # avoid numbered list sentences that look like "1. We train the model on ..."
        first = m.group(2).split()[0]
        if first.lower() not in {"we", "the", "this", "these", "it", "in", "for", "to", "a", "an", "our", "here"}:
            return True
    return False


def is_equation(text: str) -> bool:
    t = text.strip()
    if not (3 <= len(t) <= 280):
        return False
    if t.startswith("$$") or re.match(r"^\\begin\{(equation|align|eqnarray|gather)\*?\}", t):
        return True
    has_rel = any(sym in t for sym in ("=", "\u2248", "\u2264", "\u2265", "\u221d", "\\approx", "\\le", "\\ge", "\\sum", "\\int", "\\frac"))
    if not has_rel:
        return False
    math_n = sum(1 for ch in t if ch in MATH_CHARS or ch.isdigit())
    ratio = math_n / max(1, len(t))
    if re.search(r"\(\d{1,2}[a-z]?\)\s*$", t) and ratio >= 0.12:
        return True
    if ratio >= 0.24 and len(t.split()) <= 28 and not re.search(r"[a-z]{4,}\s+[a-z]{4,}\s+[a-z]{4,}\s+[a-z]{4,}", t.lower()):
        return True
    return False


def is_table_like(text: str, after_table_caption: bool) -> bool:
    t = text.strip()
    tokens = t.split()
    if len(tokens) < 6 or len(t) > 1200:
        return False
    num_tokens = sum(1 for tok in tokens if re.search(r"\d", tok))
    numeric_frac = num_tokens / max(1, len(tokens))
    if after_table_caption and len(t) < 1500 and (numeric_frac >= 0.25 or "|" in t or "\n" in t):
        return True
    return numeric_frac >= 0.4 and len(tokens) <= 80


def is_metadata(text: str) -> bool:
    t = text.strip()
    if len(t) > 220:
        return False
    return bool(META_RE.match(t))


# ---------------------------------------------------------------------------
# Header/footer cleaning
# ---------------------------------------------------------------------------

def signature(text: str) -> str:
    s = re.sub(r"\d+", "#", text.lower())
    s = re.sub(r"[^a-z#]+", "", s)
    return s


def collect_items(raw: dict):
    pages = raw.get("pages", [])
    removed = []
    n_pages = len(pages)
    # count repeated short edge texts
    edge_sig_pages = defaultdict(set)
    for pg in pages:
        blocks = pg.get("blocks") or []
        if blocks:
            candidates = [blocks[0]["text"], blocks[-1]["text"]] if len(blocks) > 1 else [blocks[0]["text"]]
        else:
            lines = [ln.strip() for ln in (pg.get("text") or "").split("\n") if ln.strip()]
            candidates = lines[:1] + lines[-1:] if lines else []
        for c in candidates:
            if len(c) <= 140:
                sig = signature(c)
                if len(sig) >= 4:
                    edge_sig_pages[sig].add(pg["page"])
    repeated = {sig for sig, ps in edge_sig_pages.items() if n_pages >= 3 and len(ps) >= max(3, int(0.4 * n_pages))}

    items = []
    for pg in pages:
        pno = pg["page"]
        blocks = pg.get("blocks") or []
        if blocks:
            for b in blocks:
                if b.get("kind") == "table":
                    raw = clean_text_block(b.get("text", ""))
                    lines = [normalize_ws(ln) for ln in raw.split("\n") if ln.strip()]
                    if lines:
                        items.append({"page": pno, "text": "\n".join(lines), "hint": "table_extracted",
                                      "bbox": b.get("bbox"), "table_rows": b.get("table_rows")})
                    continue
                txt = clean_text_block(b.get("text", ""))
                txt = normalize_ws(txt)
                if not txt:
                    continue
                if PAGE_NUM_RE.match(txt) and len(txt) <= 24:
                    removed.append({"page": pno, "reason": "page_number", "text": shorten(txt, 60)})
                    continue
                if len(txt) <= 140 and signature(txt) in repeated:
                    removed.append({"page": pno, "reason": "running_header_footer", "text": shorten(txt, 80)})
                    continue
                items.append({"page": pno, "text": txt, "hint": "", "bbox": b.get("bbox")})
        else:
            txt = clean_text_block(pg.get("text", ""))
            if not txt:
                continue
            for b in split_text_page(txt, pno, removed):
                items.append(b)
    return items, removed


def split_text_page(text: str, page_no: int, removed: list):
    """Paragraph heuristic for text-only input (no layout blocks)."""
    lines = text.split("\n")
    clean_lines = []
    for ln in lines:
        s = ln.strip()
        if not s:
            clean_lines.append("")
            continue
        if PAGE_NUM_RE.match(s) and len(s) <= 24:
            removed.append({"page": page_no, "reason": "page_number", "text": shorten(s, 60)})
            continue
        clean_lines.append(s)
    lengths = [len(s) for s in clean_lines if s]
    max_len = max(lengths) if lengths else 60
    blocks = []
    cur = []
    hint = ""
    in_refs = False

    def flush():
        nonlocal cur, hint
        if cur:
            joined = normalize_ws(join_lines(cur))
            if joined:
                blocks.append({"page": page_no, "text": joined, "hint": hint})
        cur = []
        hint = ""

    for s in clean_lines:
        if not s:
            flush()
            continue
        if looks_like_heading(s) and len(s) <= 120:
            flush()
            core = re.sub(r"^(?:\d+(?:\.\d+)*\.?|[IVXLC]+\.)\s*", "", s).strip().lower().rstrip(" :.")
            if any(k in core for k in ("references", "bibliography", "参考文献")):
                in_refs = True
            elif re.match(r"^\d", s) or core in SECTION_NAMES:
                in_refs = False
            blocks.append({"page": page_no, "text": s, "hint": "heading"})
            continue
        if in_refs and re.match(r"^\[\d{1,3}\]\s+", s):
            flush()
            cur = [s]
            hint = "reference"
            continue
        if is_caption_start(s):
            flush()
            cur = [s]
            hint = "caption"
            continue
        if BULLET_RE.match(s):
            flush()
            cur = [s]
            hint = "bullet"
            continue
        if cur:
            prev = cur[-1]
            prev_full = len(prev) >= 0.82 * max_len
            if hint in ("caption", "reference"):
                # captions/references continue until a clear new start
                if hint == "reference" and re.match(r"^\[\d{1,3}\]\s+", s):
                    flush()
                    cur = [s]
                    continue
                if hint == "caption" and (is_caption_start(s) or len(s) > 0.75 * max_len and ends_with_terminal(prev) and len(prev) < 0.6 * max_len):
                    flush()
                    cur = [s]
                    continue
                cur.append(s)
                continue
            new_para = ends_with_terminal(prev) and not prev_full and bool(re.match(r"^[A-Z0-9\"'(\[]", s)) and len(prev) < 0.86 * max_len
            if not new_para:
                cur.append(s)
            else:
                flush()
                cur = [s]
        else:
            cur = [s]
    flush()
    return blocks


def is_caption_start(text: str) -> bool:
    return bool(CAPTION_RE.match(text.strip()))


def mark_figure_labels(items):
    """Mark short non-prose blocks sitting above a Figure-like caption as figure labels.

    Figure diagrams are vector drawings; PDF text extraction returns their scattered
    labels (axis ticks, [CLS], arrows, panel titles). Translating them as headings
    pollutes section tracking and wastes budget, so they are preserved verbatim as
    `figure_label` segments instead.
    """
    by_page = defaultdict(list)
    for idx, it in enumerate(items):
        by_page[it["page"]].append(idx)
    marked = 0
    for pno, idxs in by_page.items():
        page_items = [items[i] for i in idxs]
        for pos, it in enumerate(page_items):
            txt = it["text"].strip()
            if not is_caption_start(txt) or TABLE_CAPTION_RE.match(txt):
                continue
            cap_bbox = it.get("bbox")
            for j in range(pos - 1, -1, -1):
                prev = page_items[j]
                if prev.get("hint") == "figure_label":
                    continue
                ptxt = prev["text"].strip()
                structural_heading = bool(
                    (HEAD_LINE_RE.match(ptxt) and re.search(r"[A-Za-z]{2,}", ptxt))
                    or SECTION_WORD_RE.match(ptxt)
                    or (re.sub(r"^(?:\d+(?:\.\d+)*\.?)\s*", "", ptxt).strip().lower().rstrip(" :.") in SECTION_NAMES)
                )
                if prev.get("hint") == "heading" or structural_heading:
                    break
                wc = word_count(ptxt)
                geom_ok = True
                if cap_bbox and prev.get("bbox"):
                    try:
                        geom_ok = float(prev["bbox"][3]) <= float(cap_bbox[1]) + 8
                    except Exception:
                        geom_ok = True
                prose_like = ends_with_terminal(ptxt) and wc >= 8
                if geom_ok and wc <= 35 and not prose_like and not is_caption_start(ptxt):
                    prev["hint"] = "figure_label"
                    marked += 1
                else:
                    break
    return marked


# ---------------------------------------------------------------------------
# Main segmentation
# ---------------------------------------------------------------------------

def split_leading_equation(text: str):
    """If a block starts with a compact formula ending in (n) followed by prose, split them."""
    t = (text or "").strip()
    if not (6 <= len(t) <= 1400):
        return None
    m = re.match(r"^(.{3,260}?\(\d{1,2}[a-z]?\))\s+([A-Z][a-z].{20,})$", t)
    if not m:
        return None
    head, rest = m.group(1).strip(), m.group(2).strip()
    if not re.search(r"[=+\u2212\u00d7\u00b1\u221a\u03a3\u03b1-\u03c9]|\b(?:sin|cos|max|softmax|exp|log|min)\b", head):
        return None
    math_n = sum(1 for ch in head if ch in MATH_CHARS or ch.isdigit() or ch in "=+()[]")
    if math_n / max(1, len(head)) < 0.16:
        return None
    # avoid splitting ordinary prose that merely cites an equation like "... shown in Eq. (1) ..."
    if re.search(r"\b(?:fig(?:ure)?|table|section|eq(?:uation)?s?)\.?\s*$", head, re.I):
        return None
    return head, rest


def classify_and_build(items):
    segments = []
    state = {
        "section": "Front matter",
        "seen_title": False,
        "seen_abstract": False,
        "in_refs": False,
        "ref_no": 0,
        "table_caption": False,
        "front_index": 0,
        "abstract_heading_only": False,
    }

    def add(seg_type, text, page, *, translatable=True, flags=None, section=None, preserve=None):
        sec = section if section is not None else state["section"]
        segments.append({
            "type": seg_type,
            "section": sec,
            "page_start": page,
            "page_end": page,
            "source": text.strip(),
            "translatable": translatable,
            "flags": flags or [],
            "preserve": preserve or [],
            "_order": len(segments),
        })

    for item in items:
        page = item["page"]
        hint = item.get("hint", "")
        if hint == "table_extracted":
            text = item["text"].strip()
        else:
            text = normalize_ws(item["text"])
        if not text:
            continue
        low = text.lower()
        first_page = page == 1 or not state["seen_title"]

        # ---- extracted table matrix (rows preserved verbatim) ----------------
        if hint == "table_extracted":
            state["table_caption"] = False
            add("table", text, page, translatable=True, flags=["table_extracted"])
            continue

        # ---- figure labels (vector diagram text, preserved verbatim) --------
        if hint == "figure_label":
            add("figure_label", text, page, translatable=False, preserve=["verbatim"])
            continue

        # ---- headings / structural switches -------------------------------
        if hint == "heading" or looks_like_heading(text):
            core = re.sub(r"^(?:\d+(?:\.\d+)*\.?|[IVXLC]+\.)\s*", "", text).strip()
            core_low = core.lower().rstrip(" :.")
            if core_low in REF_HEADINGS or core_low.startswith("references") and len(core_low) < 20:
                state["in_refs"] = True
            elif re.match(r"^\d", text) or core_low in SECTION_NAMES:
                state["in_refs"] = False
            state["table_caption"] = False
            state["section"] = shorten(core, 60)
            if core_low in ("abstract", "summary") or core_low.startswith("abstract"):
                state["seen_abstract"] = True
                state["abstract_heading_only"] = True
            add("heading", text, page, translatable=True, flags=["abstract_heading"] if core_low.startswith("abstract") else None)
            continue

        # ---- front matter --------------------------------------------------
        if not state["seen_title"]:
            if low.startswith("abstract"):
                pass  # paper/excerpt without a parsable title block; treat as abstract body
            elif is_metadata(text):
                add("metadata", text, page, translatable=False, section="Front matter")
                continue
            elif (
                8 <= len(text) <= 320 and not ABSTRACT_RE.match(text) and not META_RE.match(text)
                and not re.match(r"^(?:provided|this |submitted|preprint|accepted|under review)", low)
                and not text.endswith(",") and not text.endswith(".")
            ):
                state["seen_title"] = True
                state["section"] = "Title"
                add("title", text, page, translatable=True, section="Title")
                continue
            elif len(text) > 320 or text.endswith((".", "?", "!")):
                # excerpt / untitled document that starts directly with prose
                state["seen_title"] = True
                if "abstract" in low[:40]:
                    state["seen_abstract"] = True
                state["section"] = "Abstract" if low.startswith("abstract") else "Front matter"
            else:
                add("metadata", text, page, translatable=False, section="Front matter")
                continue

        if is_metadata(text) or (len(text) < 180 and re.search(r"conference on|proceedings of|published as|workshop on", low)):
            add("metadata", text, page, translatable=False, section="Front matter")
            continue

        # abstract heading followed by body
        if ABSTRACT_RE.match(text):
            state["seen_abstract"] = True
            state["section"] = "Abstract"
            state["abstract_heading_only"] = False
            add("abstract", text, page, translatable=True, section="Abstract")
            continue

        # keywords
        if re.match(r"^(keywords?|key words|index terms)\b", text, re.I) and len(text) < 500:
            add("keywords", text, page, translatable=True, section="Keywords")
            continue

        # authors / affiliations on first page before abstract
        if first_page and not state["seen_abstract"]:
            state["front_index"] += 1
            aff_re = re.compile(
                r"(universit|institut|department|school of|college|faculty|laborator|center|centre|"
                r"academy|hospital|corporation|inc\.|ltd|company|email|correspond|@|\bhttp)", re.I)
            name_pairs = len(re.findall(r"\b[A-Z][a-z]+\s+[A-Z][a-z]+\b", text))
            # multi-author blocks (names + emails + star marks or commas) are kept verbatim
            if len(text) < 500 and (name_pairs >= 2 or (name_pairs >= 1 and re.search(r"@|\u2217|\*|\u2020|\u2021", text))):
                add("authors", text, page, translatable=False, section="Authors")
                continue
            if aff_re.search(text) and len(text) < 700:
                add("affiliation", text, page, translatable=True, section="Affiliations",
                    flags=([] if "@" not in text else ["contains_email"]))
                continue
            if state["front_index"] <= 3 and len(text) < 420 and (
                re.search(r"\band\b|,", text) or name_pairs >= 1
            ) and not text.endswith("."):
                add("authors", text, page, translatable=False, section="Authors")
                continue
            if len(text) < 420 and not text.endswith((".", "?")):
                add("affiliation", text, page, translatable=True, section="Affiliations")
                continue

        # footnotes (author notes, corresponding author, equal contribution...)
        if FOOTNOTE_RE.search(text) and len(text) < 1400:
            add("footnote", text, page, translatable=True, flags=["footnote"])
            continue

        # in-text abstract paragraphs when only an "Abstract" heading was seen
        if state["abstract_heading_only"] and state["section"].lower().startswith("abstract"):
            if len(text) >= 100 and not FOOTNOTE_RE.search(text):
                add("abstract", text, page, translatable=True, section="Abstract")
                continue

        # references
        if state["in_refs"]:
            parts = split_reference_entries(text)
            for part in parts:
                state["ref_no"] += 1
                add("reference", part, page, translatable=False, section="References", preserve=["verbatim"])
            continue

        # captions
        if is_caption_start(text):
            state["table_caption"] = bool(TABLE_CAPTION_RE.match(text))
            add("caption", text, page, translatable=True)
            continue

        # equations
        if is_equation(text):
            add("equation", text, page, translatable=False, preserve=["verbatim"])
            continue

        # tables
        if is_table_like(text, state["table_caption"]):
            state["table_caption"] = False
            add("table", text, page, translatable=True, flags=["table_like"])
            continue
        state["table_caption"] = False

        # bullet items (split multiple bullets packed in one block)
        bullets = split_bullets(text)
        if bullets:
            for b in bullets:
                add("list_item", b, page, translatable=True)
            continue

        # default paragraph / abstract; split a formula + following prose block at its "(n)" tag
        eq_split = split_leading_equation(text)
        if eq_split:
            eq_part, rest = eq_split
            add("equation", eq_part, page, translatable=False, preserve=["verbatim"])
            if rest:
                if state["section"].lower() == "abstract":
                    add("abstract", rest, page, translatable=True, section="Abstract")
                else:
                    add("paragraph", rest, page, translatable=True)
            continue
        if state["section"].lower() == "abstract" or state["abstract_heading_only"] and state["section"].lower().startswith("abstract"):
            add("abstract", text, page, translatable=True, section="Abstract")
        else:
            add("paragraph", text, page, translatable=True)

    # ---- merge continued paragraphs across pages / columns ----------------
    merged = []
    merge_log = []
    body_types = {"paragraph", "abstract", "list_item", "footnote"}
    for seg in segments:
        if merged:
            prev = merged[-1]
            same_section = prev["section"] == seg["section"]
            caption_cont = (
                prev["type"] == "caption"
                and seg["type"] == "paragraph"
                and word_count(seg["source"]) <= 15
                and not ends_with_terminal(prev["source"])
                and bool(re.match(r"^[a-z0-9,;:\)\]\u2013\u2014\-]", seg["source"].lstrip()))
            )
            can = (
                prev["type"] in body_types
                and seg["type"] in ("paragraph", "abstract")
                and same_section
                and not seg["preserve"]
                and not ends_with_terminal(prev["source"])
            ) or caption_cont
            if can:
                joiner_left = prev["source"].rstrip()
                nxt = seg["source"].lstrip()
                continuation = caption_cont or bool(re.match(r"^[a-z0-9,;:\)\]\u2013\u2014\-]", nxt)) or joiner_left.endswith("-")
                if continuation:
                    cross_page = seg["page_start"] != prev["page_end"]
                    if caption_cont:
                        flag = "caption_continuation"
                    else:
                        flag = "\u8de8\u9875\u63a5\u7eed" if cross_page else "\u8de8\u680f/\u5206\u5757\u63a5\u7eed"
                    joiner = "" if joiner_left.endswith("-") else " "
                    prev["source"] = smart_join(joiner_left, nxt) if joiner_left.endswith("-") else joiner_left + joiner + nxt
                    prev["page_end"] = max(prev["page_end"], seg["page_end"])
                    prev["flags"].append(flag)
                    if "continues_next" not in prev["flags"]:
                        prev["flags"].append("continues_next")
                    prev["word_count"] = word_count(prev["source"])
                    merge_log.append({
                        "merged": [prev["_order"], seg["_order"]],
                        "pages": [prev["page_start"], prev["page_end"]],
                        "flag": flag,
                        "preview": shorten(prev["source"], 100),
                    })
                    prev["source"] = normalize_ws(prev["source"])
                    continue
        merged.append(seg)

    # ---- final ids / locators / stats ---------------------------------------
    final = []
    para_counter = Counter()
    ref_counter = 0
    type_labels = {
        "caption": "caption", "equation": "equation", "table": "table",
        "reference": "reference", "heading": "heading", "title": "title",
        "authors": "authors", "affiliation": "affiliation", "metadata": "metadata",
        "keywords": "keywords", "footnote": "footnote", "figure_label": "figure label",
    }
    final_ref_no = 0
    for i, seg in enumerate(merged, 1):
        sid = f"S{i:03d}"
        sec = seg["section"]
        page_loc = f"p.{seg['page_start']}" if seg["page_start"] == seg["page_end"] else f"p.{seg['page_start']}-{seg['page_end']}"
        t = seg["type"]
        if t in ("paragraph", "abstract", "list_item"):
            para_counter[(sec, "p")] += 1
            locator = f"{page_loc} \u00b7 \u00a7{sec} \u00b7 \u00b6{para_counter[(sec, 'p')]}"
        elif t == "caption":
            para_counter[(sec, "cap")] += 1
            locator = f"{page_loc} \u00b7 \u00a7{sec} \u00b7 caption {para_counter[(sec, 'cap')]}"
        elif t == "reference":
            final_ref_no += 1
            locator = f"{page_loc} \u00b7 References \u00b7 [{final_ref_no}]"
        elif t == "table":
            para_counter[(sec, "tab")] += 1
            locator = f"{page_loc} \u00b7 \u00a7{sec} \u00b7 table {para_counter[(sec, 'tab')]}"
        elif t == "equation":
            para_counter[(sec, "eq")] += 1
            locator = f"{page_loc} \u00b7 \u00a7{sec} \u00b7 equation {para_counter[(sec, 'eq')]}"
        else:
            label = type_labels.get(t, t)
            if t == "heading" and sec and sec not in ("Front matter",):
                locator = f"{page_loc} \u00b7 heading \u00b7 \u00a7{sec}"
            else:
                locator = f"{page_loc} \u00b7 {label}"
        src = seg["source"].strip()
        src_lang = "en"
        if re.search(r"[\u4e00-\u9fff]", src) and len(re.findall(r"[\u4e00-\u9fff]", src)) > len(re.findall(r"[A-Za-z]", src)):
            src_lang = "zh"
        sents = split_sentences(src, src_lang) if t not in ("equation", "table", "figure_label") else []
        rec = {
            "id": sid,
            "index": i,
            "type": t,
            "section": sec,
            "page_start": seg["page_start"],
            "page_end": seg["page_end"],
            "locator": locator,
            "source": src,
            "translatable": bool(seg["translatable"]),
            "preserve": seg.get("preserve", []),
            "flags": sorted(set(seg.get("flags", []))),
            "char_count": len(src),
            "word_count": word_count(src),
            "source_lang": src_lang,
            "sentence_count": len(sents) if sents else 1,
            "sentences": sents if len(sents) > 1 else ([src] if sents else []),
            "source_sha1": sha1_text(src)[:16],
        }
        final.append(rec)

    return final, merge_log


def split_bullets(text: str):
    t = text.strip()
    if not BULLET_RE.match(t) and not re.search(r"\s[\u2022\u25cf\u25aa]\s+", t):
        return []
    # split on bullet markers that start a new item
    parts = re.split(r"(?:^|\s)(?=[\u2022\u25cf\u25aa\u25e6\u25a0\u2023]\s+)", t)
    out = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        p = re.sub(r"^[\u2022\u25cf\u25aa\u25e6\u25a0\u2023]\s+", "", p).strip()
        if p:
            out.append(p)
    return out if out else []


def split_reference_entries(text: str):
    t = text.strip()
    matches = list(re.finditer(r"(?:^|\s)(\[\d{1,3}\])\s+", t))
    if len(matches) <= 1:
        return [t]
    parts = []
    for i, m in enumerate(matches):
        start = m.start(1)
        end = matches[i + 1].start(1) if i + 1 < len(matches) else len(t)
        chunk = t[start:end].strip()
        if chunk:
            parts.append(chunk)
    return parts or [t]


def render_source_md(segments, raw_meta):
    lines = []
    lines.append("# Numbered source segments (for translation)\n")
    lines.append(f"- source: `{raw_meta.get('source_name', '')}` | extractor: `{raw_meta.get('extractor', '')}` | pages: {raw_meta.get('page_count', 0)}")
    tr = [s for s in segments if s["translatable"]]
    lines.append(f"- segments: {len(segments)} total, {len(tr)} translatable, {sum(s['word_count'] for s in tr)} words to translate")
    lines.append("- legend: `[ID] locator | type | words`; `translatable=no` blocks are preserved verbatim in the bilingual output.\n")
    for s in segments:
        tag = "translate" if s["translatable"] else "preserve-verbatim"
        lines.append(f"## [{s['id']}] {s['locator']} | {s['type']} | {s['word_count']}w | {tag}")
        if s["flags"]:
            lines.append(f"<sub>flags: {', '.join(s['flags'])}</sub>")
        lines.append("")
        src = s["source"].replace("\n", " ")
        lines.append("> " + src)
        lines.append("")
    return "\n".join(lines) + "\n"


def main(argv=None):
    setup_stdio()
    ap = argparse.ArgumentParser(description="Segment extracted paper text into locatable translation units.")
    ap.add_argument("--raw", required=True, help="raw_pages.json produced by extract_pdf.py")
    ap.add_argument("--out-dir", required=True, help="Directory for segments.jsonl / source_numbered.md / segmentation_report.json")
    args = ap.parse_args(argv)

    raw = read_json(args.raw)
    out_dir = ensure_dir(args.out_dir)
    items, removed = collect_items(raw)
    fig_marked = mark_figure_labels(items)
    segments, merge_log = classify_and_build(items)

    write_jsonl(out_dir / "segments.jsonl", segments)
    write_text(out_dir / "source_numbered.md", render_source_md(segments, raw))

    tr = [s for s in segments if s["translatable"]]
    counts = Counter(s["type"] for s in segments)
    warnings = list(raw.get("warnings", []))
    if not segments:
        warnings.append("no_segments: no text could be segmented; check the source PDF/OCR.")
    if sum(s["word_count"] for s in tr) < 30:
        warnings.append("very_little_translatable_text: fewer than 30 words were marked translatable.")
    if not any(s["type"] == "title" for s in segments):
        warnings.append("no_title_detected: first page layout may be unusual; title may be inside another block.")
    if not any(s["type"] == "abstract" for s in segments):
        warnings.append("no_abstract_detected: check structure classification in source_numbered.md.")
    report = {
        "source": {
            "file": raw.get("source_name", raw.get("source_file", "")),
            "extractor": raw.get("extractor", ""),
            "page_count": raw.get("page_count", 0),
            "total_chars": raw.get("total_chars", 0),
            "low_text_pages": raw.get("low_text_pages", []),
        },
        "segment_count": len(segments),
        "translatable_count": len(tr),
        "non_translatable_count": len(segments) - len(tr),
        "translatable_words": sum(s["word_count"] for s in tr),
        "counts_by_type": dict(counts),
        "figure_labels_marked": fig_marked,
        "cross_page_or_column_merges": merge_log,
        "removed_headers_footers": {
            "count": len(removed),
            "sample": removed[:12],
        },
        "sections": sorted({s["section"] for s in segments}),
        "warnings": warnings,
    }
    write_json(out_dir / "segmentation_report.json", report)
    print(f"segments={len(segments)} translatable={len(tr)} words_to_translate={report['translatable_words']} merges={len(merge_log)} removed_headers={len(removed)}")
    print("counts_by_type:", ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    for w in warnings:
        print("WARNING:", w)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
