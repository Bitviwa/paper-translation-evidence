#!/usr/bin/env python3
"""Extract page-delimited text (and optional layout blocks) from a paper.

Usage:
    python3 extract_pdf.py --input paper.pdf --out work/raw_pages.json
    python3 extract_pdf.py --input paper.txt --out work/raw_pages.json

Backends are tried in this order (first one available wins):
    pdfplumber (column-aware) -> PyMuPDF/fitz (column-aware) -> pypdf -> pdftotext
For plain text / markdown inputs, form-feed or "--- page N ---" markers are honoured.

Exit codes: 0 = text extracted, 2 = file readable but no usable text layer
(likely scanned; use an OCR tool and pass the resulting text back as --input),
1 = fatal error.
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pipeline_lib import (  # noqa: E402
    ensure_dir,
    normalize_ws,
    setup_stdio,
    write_json,
)

LIGATURES = {
    "\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi",
    "\ufb04": "ffl", "\ufb05": "st", "\ufb06": "st", "\u00ad": "",
    "\u00a0": " ", "\u2009": " ", "\u200a": " ", "\u202f": " ",
    "\u2011": "-",
}

KEEP_HYPHEN_PREFIXES = {
    "well", "self", "non", "pre", "post", "anti", "multi", "co", "re", "high",
    "low", "long", "short", "state", "cross", "meta", "quasi", "semi", "sub",
    "super", "inter", "intra", "micro", "macro", "ultra", "over", "under",
    "open", "end", "real", "time", "two", "three", "four", "zero", "one",
    "few", "large", "small", "fine", "coarse", "data", "model", "task",
    "text", "image", "graph", "node", "edge", "layer", "token", "prompt",
    "zero-shot", "in-context", "end-to-end", "large-scale", "real-world",
}


def clean_text_block(text: str) -> str:
    for k, v in LIGATURES.items():
        text = text.replace(k, v)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n[ \t]+", "\n", text)
    return text.strip("\n")


def smart_join(left: str, right: str) -> str:
    """Join two wrapped lines, undoing PDF end-of-line hyphenation."""
    left = left.rstrip()
    right = right.lstrip()
    if not left:
        return right
    if not right:
        return left
    if left.endswith("-") and len(left) >= 2 and left[-2].isalpha() and right[:1].islower():
        stem = left[:-1]
        prefix = re.split(r"[^A-Za-z]", stem)[-1].lower()
        if "-" in stem or prefix.endswith("-"):
            # compound already hyphenated before the line break: keep the hyphen, drop the break
            return left + right
        if prefix in KEEP_HYPHEN_PREFIXES:
            return left + right
        return stem + right
    if left.endswith("/"):
        return left + right
    return left + " " + right


def join_lines(lines) -> str:
    out = ""
    for line in lines:
        line = line.strip()
        if line:
            out = smart_join(out, line)
    return out.strip()


HEAD_LINE_RE = re.compile(
    r"^(?:\d+(?:\.\d+)*\.?|[IVXLC]+\.)\s+"
    r"(?:[A-Z][A-Za-z0-9\-]*|[A-Z]{2,}|[0-9]+)"
    r"(?:\s+(?:(?:[A-Z][A-Za-z0-9\-]*|[A-Z]{2,}|[0-9]+)|"
    r"(?:of|and|for|the|in|on|with|to|a|an|via|using|from|by|or|under|over|as|at))){0,9}$"
)
SECTION_WORD_RE = re.compile(
    r"^(?:abstract|summary|introduction|background|related works?|literature review|"
    r"methods?|methodology|materials and methods|experimental(?: setup)?|experiments?|"
    r"results?(?:\s+and\s+discussion)?|discussion|conclusions?|limitations?|"
    r"acknowledg(?:e)?ments?|funding|data availability|code availability|"
    r"author contributions?|conflicts? of interest|competing interests|ethics statement|"
    r"references|bibliography|appendix|supplementary(?:\s+material)?|keywords?|"
    r"key words|index terms)\s*\d*\s*[.:]?$",
    re.I,
)


def looks_like_heading_text(text: str) -> bool:
    text = text.strip()
    if not text or len(text) > 110 or "\n" in text:
        return False
    core = re.sub(r"^(?:\d+(?:\.\d+)*\.?|[IVXLC]+\.)\s*", "", text).strip()
    if SECTION_WORD_RE.match(core) or SECTION_WORD_RE.match(text):
        return True
    if HEAD_LINE_RE.match(text) and re.search(r"[A-Za-z]{2,}", text):
        return True
    if (
        text.isupper() and 2 <= len(text.split()) <= 12 and len(text) <= 90
        and not text.endswith(".") and bool(re.fullmatch(r"[A-Z][A-Z &\-]+", text))
        and all(len(w) >= 2 for w in text.split()) and not re.search(r"[A-Z]-[A-Z]", text)
    ):
        return True
    return False


# ---------------------------------------------------------------------------
# Generic line/block assembly for layout-aware backends
# ---------------------------------------------------------------------------

def build_blocks_from_fragments(fragments, page_width: float, page_height: float):
    """Group text line fragments into paragraph blocks with column awareness.

    Each fragment: dict(top, bottom, x0, x1, text, height).
    """
    if not fragments:
        return []
    mid = page_width / 2.0
    heights = sorted(f["height"] for f in fragments if f["height"] > 0) or [10.0]
    lh = heights[len(heights) // 2]

    def col_of(f):
        # full-width only when the fragment clearly spans both halves; otherwise side = centre
        if f["x0"] < mid - 0.08 * page_width and f["x1"] > mid + 0.08 * page_width:
            return "F"
        return "L" if (f["x0"] + f["x1"]) / 2.0 < mid else "R"

    for f in fragments:
        f["col"] = col_of(f)
    n_left = sum(1 for f in fragments if f["col"] == "L" and (f["x1"] - f["x0"]) > 0.18 * page_width)
    n_right = sum(1 for f in fragments if f["col"] == "R" and (f["x1"] - f["x0"]) > 0.18 * page_width)
    n_full = sum(1 for f in fragments if f["col"] == "F")
    two_col = n_left >= 3 and n_right >= 3 and n_full <= max(6, 0.35 * len(fragments))
    if not two_col:
        for f in fragments:
            f["col"] = "F" if f["col"] != "F" else "F"
        two_col = False

    # Reading order
    ordered = []
    if not two_col:
        ordered = sorted(fragments, key=lambda f: (round(f["top"], 1), f["x0"]))
    else:
        band = []

        def flush_band():
            nonlocal band
            if not band:
                return
            left = sorted([f for f in band if f["col"] == "L"], key=lambda f: (f["top"], f["x0"]))
            right = sorted([f for f in band if f["col"] == "R"], key=lambda f: (f["top"], f["x0"]))
            other = sorted([f for f in band if f["col"] not in ("L", "R")], key=lambda f: (f["top"], f["x0"]))
            ordered.extend(left + right + other)
            band = []

        for f in sorted(fragments, key=lambda f: (f["top"], f["x0"])):
            if f["col"] == "F":
                flush_band()
                ordered.append(f)
            else:
                band.append(f)
        flush_band()

    # Group into blocks
    blocks = []
    cur = None
    col_left = {}
    for f in ordered:
        if f["col"] in ("L", "R"):
            col_left[f["col"]] = min(col_left.get(f["col"], 1e9), f["x0"])
    for f in ordered:
        if f.get("is_table"):
            if cur is not None:
                blocks.append(cur)
                cur = None
            blocks.append({
                "is_table": True, "table_rows": f.get("table_rows"), "lines": f["text"].split("\n"),
                "text": f["text"], "x0": f["x0"], "top": f["top"], "x1": f["x1"],
                "bottom": f["bottom"], "height": f["height"], "col": f.get("col", "F"),
            })
            continue
        start_new = False
        frag_heading = len(f["text"].strip()) <= 90 and bool(
            HEAD_LINE_RE.match(f["text"].strip()) or looks_like_heading_text(f["text"])
        )
        if cur is None:
            start_new = True
        elif cur.get("standalone"):
            start_new = True
        elif frag_heading:
            start_new = True
        elif cur["col"] != f["col"]:
            start_new = True
        else:
            gap = f["top"] - cur["bottom"]
            indent = 0.0
            if f["col"] in ("L", "R"):
                indent = f["x0"] - col_left.get(f["col"], f["x0"])
            size_change = cur["height"] > 0 and abs(f["height"] - cur["height"]) / max(cur["height"], 1) > 0.15
            prev_ends = bool(re.search(r"[.!?:;\u3002\uff01\uff1f][\"'\u201d\)\]]?\s*$", cur["text"]))
            starts_blockish = bool(
                re.match(r"^([\u2022\u25cf\u25aa\-\*\u00b7]|\(?[0-9ivxlc]+[.)]\s|[A-Z])", f["text"].strip())
            )
            if gap > 1.35 * lh:
                start_new = True
            elif size_change and len(cur["text"]) > 25:
                start_new = True
            elif prev_ends and starts_blockish and (gap > 0.5 * lh or indent > 0.75 * lh):
                start_new = True
            elif indent > 0.9 * lh and len(cur["text"]) > 60 and prev_ends:
                start_new = True
            elif cur["text"].endswith("-") and gap > 0.8 * lh:
                start_new = True
        if start_new:
            if cur is not None:
                blocks.append(cur)
            cur = {
                "col": f["col"], "lines": [f["text"]], "text": f["text"],
                "x0": f["x0"], "top": f["top"], "x1": f["x1"], "bottom": f["bottom"],
                "height": f["height"], "standalone": frag_heading,
            }
        else:
            cur["lines"].append(f["text"])
            cur["text"] = smart_join(cur["text"], f["text"])
            cur["x0"] = min(cur["x0"], f["x0"])
            cur["x1"] = max(cur["x1"], f["x1"])
            cur["bottom"] = max(cur["bottom"], f["bottom"])
            cur["height"] = max(cur["height"], f["height"]) if len(cur["lines"]) < 3 else cur["height"]
    if cur is not None:
        blocks.append(cur)
    out = []
    for b in blocks:
        if b.get("is_table"):
            text = "\n".join(normalize_ws(ln) for ln in b["text"].split("\n") if ln.strip())
            if text:
                out.append({
                    "bbox": [round(b["x0"], 1), round(b["top"], 1), round(b["x1"], 1), round(b["bottom"], 1)],
                    "text": text, "kind": "table", "table_rows": b.get("table_rows"),
                })
            continue
        text = normalize_ws(" ".join(b["lines"]).replace("  ", " ")) if len(b["lines"]) == 1 else normalize_ws(join_lines(b["lines"]))
        if text:
            out.append({
                "bbox": [round(b["x0"], 1), round(b["top"], 1), round(b["x1"], 1), round(b["bottom"], 1)],
                "text": text,
            })
    return out


# ---------------------------------------------------------------------------
# Backends
# ---------------------------------------------------------------------------

def extract_with_pdfplumber(path: Path):
    import pdfplumber  # type: ignore

    pages = []
    with pdfplumber.open(str(path)) as pdf:
        for i, page in enumerate(pdf.pages, 1):
            W = float(page.width or 612)
            H = float(page.height or 792)
            words = page.extract_words(
                extra_attrs=["size", "upright"], x_tolerance=2, y_tolerance=3,
                use_text_flow=False, keep_blank_chars=False,
            ) or []
            words = [w for w in words if w.get("upright", True)]
            # Detect ruled/grid tables and keep their cell matrix instead of scrambled words
            table_objs = []
            try:
                for t in page.find_tables():
                    try:
                        rows = t.extract() or []
                    except Exception:
                        rows = []
                    clean_rows = []
                    for row in rows:
                        cells = []
                        for c in (row or []):
                            cell = re.sub(r"\s+", " ", str(c)).strip() if c is not None else ""
                            cells.append(cell)
                        if any(cells):
                            clean_rows.append(cells)
                    ncol = max((len(r) for r in clean_rows), default=0)
                    filled = sum(1 for r in clean_rows for c in r if c)
                    density = filled / max(1, len(clean_rows) * ncol)
                    dense_rows = sum(1 for r in clean_rows if sum(1 for c in r if c) >= 2)
                    # diagrams (Figure boxes) also look like grids but are sparse single-letter cells
                    if len(clean_rows) >= 2 and ncol >= 2 and density >= 0.45 and dense_rows >= 2:
                        table_objs.append({"bbox": tuple(float(v) for v in t.bbox), "rows": clean_rows})
            except Exception:
                table_objs = []
            if table_objs:
                def _in_table(w, boxes):
                    cx = (float(w["x0"]) + float(w["x1"])) / 2.0
                    cy = (float(w["top"]) + float(w["bottom"])) / 2.0
                    return any(b[0] - 2 <= cx <= b[2] + 2 and b[1] - 2 <= cy <= b[3] + 2 for b in (x["bbox"] for x in boxes))
                words = [w for w in words if not _in_table(w, table_objs)]
            fragments = []
            if words:
                try:
                    words.sort(key=lambda w: (round(float(w["top"]), 1), float(w["x0"])))
                except Exception:
                    words.sort(key=lambda w: (w["top"], w["x0"]))
                rows = []
                for w in words:
                    top = float(w["top"])
                    if rows and abs(top - rows[-1]["top"]) <= 2.6:
                        rows[-1]["words"].append(w)
                    else:
                        rows.append({"top": top, "words": [w]})
                for row in rows:
                    ws = sorted(row["words"], key=lambda w: float(w["x0"]))
                    heights = [float(w.get("height") or 10.0) for w in ws]
                    med_h = sorted(heights)[len(heights) // 2] or 10.0
                    gap_thresh = min(max(12.0, 1.0 * med_h), 16.0)
                    seg = [ws[0]]
                    for w in ws[1:]:
                        if float(w["x0"]) - float(seg[-1]["x1"]) > gap_thresh:
                            fragments.append(_frag_from_words(seg, row["top"]))
                            seg = [w]
                        else:
                            seg.append(w)
                    fragments.append(_frag_from_words(seg, row["top"]))
            for t in table_objs:
                bbox = t["bbox"]
                rows = t["rows"]
                table_text = "\n".join(" | ".join(r) for r in rows)
                fragments.append({
                    "top": bbox[1], "bottom": bbox[3], "x0": bbox[0], "x1": bbox[2],
                    "height": max(8.0, min(12.0, (bbox[3] - bbox[1]) / max(1, len(rows)))),
                    "text": table_text, "is_table": True, "table_rows": rows,
                })
            blocks = build_blocks_from_fragments(fragments, W, H)
            text = "\n\n".join(b["text"] for b in blocks) if blocks else clean_text_block(page.extract_text() or "")
            pages.append({
                "page": i, "width": round(W, 1), "height": round(H, 1),
                "text": text, "blocks": blocks,
                "char_count": len(text.strip()),
            })
    return "pdfplumber", pages


def _frag_from_words(words, top):
    text = " ".join(str(w["text"]) for w in words).strip()
    return {
        "top": float(top),
        "bottom": max(float(w["bottom"]) for w in words),
        "x0": min(float(w["x0"]) for w in words),
        "x1": max(float(w["x1"]) for w in words),
        "height": sorted(float(w.get("height") or 10.0) for w in words)[len(words) // 2],
        "text": text,
    }


def extract_with_fitz(path: Path):
    import fitz  # type: ignore

    doc = fitz.open(str(path))
    pages = []
    for i, page in enumerate(doc, 1):
        W, H = float(page.rect.width), float(page.rect.height)
        mid = W / 2.0
        raw_blocks = [b for b in page.get_text("blocks") if len(b) >= 5 and str(b[4]).strip()]
        # column-aware ordering of blocks
        def bcol(b):
            x0, x1 = float(b[0]), float(b[2])
            if x1 <= mid + 8:
                return "L"
            if x0 >= mid - 8:
                return "R"
            return "F"

        ordered, band = [], []
        def flush():
            nonlocal band
            if band:
                ordered.extend(sorted([b for b in band if bcol(b) == "L"], key=lambda b: (b[1], b[0])))
                ordered.extend(sorted([b for b in band if bcol(b) == "R"], key=lambda b: (b[1], b[0])))
                band = []
        for b in sorted(raw_blocks, key=lambda b: (b[1], b[0])):
            if bcol(b) == "F":
                flush()
                ordered.append(b)
            else:
                band.append(b)
        flush()
        blocks = []
        for b in ordered:
            txt = clean_text_block(str(b[4]))
            if not txt:
                continue
            txt = join_lines(txt.split("\n")) if len(txt.split("\n")) > 1 else normalize_ws(txt)
            blocks.append({"bbox": [round(float(x), 1) for x in b[:4]], "text": txt})
        text = "\n\n".join(b["text"] for b in blocks)
        pages.append({
            "page": i, "width": round(W, 1), "height": round(H, 1),
            "text": text, "blocks": blocks, "char_count": len(text.strip()),
        })
    doc.close()
    return "pymupdf", pages


def extract_with_pypdf(path: Path):
    from pypdf import PdfReader  # type: ignore

    reader = PdfReader(str(path))
    pages = []
    for i, page in enumerate(reader.pages, 1):
        try:
            text = clean_text_block(page.extract_text() or "")
        except Exception:
            text = ""
        pages.append({"page": i, "text": text, "blocks": [], "char_count": len(text.strip())})
    return "pypdf", pages


def extract_with_pdftotext(path: Path):
    exe = shutil.which("pdftotext")
    if not exe:
        raise RuntimeError("pdftotext not found")
    with tempfile.NamedTemporaryFile(suffix=".txt", delete=False) as tmp:
        out = tmp.name
    try:
        subprocess.run([exe, "-layout", "-enc", "UTF-8", str(path), out], check=True, capture_output=True, timeout=180)
        raw = Path(out).read_text(encoding="utf-8", errors="replace")
    finally:
        try:
            Path(out).unlink()
        except OSError:
            pass
    chunks = raw.split("\f")
    if chunks and not chunks[-1].strip():
        chunks = chunks[:-1]
    pages = []
    for i, chunk in enumerate(chunks, 1):
        text = clean_text_block(chunk)
        pages.append({"page": i, "text": text, "blocks": [], "char_count": len(text.strip())})
    return "pdftotext", pages


def extract_pdf(path: Path):
    errors = []
    for name, fn in (
        ("pdfplumber", extract_with_pdfplumber),
        ("pymupdf", extract_with_fitz),
        ("pypdf", extract_with_pypdf),
        ("pdftotext", extract_with_pdftotext),
    ):
        try:
            backend, pages = fn(path)
            return backend, pages, errors
        except ImportError as exc:
            errors.append(f"{name}: unavailable ({exc})")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{name}: failed ({type(exc).__name__}: {exc})")
    raise RuntimeError("No PDF backend available: " + "; ".join(errors))


def _new_page(i, text, blocks=None):
    return {
        "page": i, "text": text, "blocks": blocks or [],
        "char_count": len(text.strip()),
    }


def extract_plain(path: Path):
    raw = Path(path).read_text(encoding="utf-8-sig", errors="replace")
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    marker = re.compile(r"(?:^|\n)\s*(?:---+|<!--)?\s*page\s*[:#]?\s*(\d+)\s*(?:---+|-->)?\s*(?:\n|$)", re.I)
    parts = marker.split(raw)
    pages = []
    if len(parts) > 1:
        # parts = [preamble, num, text, num, text, ...]
        i = 0
        if parts[0].strip():
            pages.append(_new_page(1, parts[0].strip()))
            i = 1
        while i + 1 < len(parts):
            try:
                num = int(parts[i])
            except ValueError:
                num = len(pages) + 1
            pages.append(_new_page(num, parts[i + 1].strip()))
            i += 2
    elif "\f" in raw:
        chunks = raw.split("\f")
        if chunks and not chunks[-1].strip():
            chunks = chunks[:-1]
        pages = [_new_page(i, clean_text_block(c), []) for i, c in enumerate(chunks, 1)]
    else:
        pages = [_new_page(1, raw.strip(), [])]
    if not pages:
        pages = [_new_page(1, raw.strip(), [])]
    return "text", pages


def extract_docx(path: Path):
    """Extract paragraphs (and simple tables) from a .docx using only the standard library."""
    import zipfile
    import xml.etree.ElementTree as ET

    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    with zipfile.ZipFile(str(path)) as z:
        if "word/document.xml" not in z.namelist():
            raise RuntimeError("docx has no word/document.xml")
        root = ET.fromstring(z.read("word/document.xml"))
    blocks = []

    def para_text(el):
        parts = []
        for t in el.iter("{%s}t" % ns["w"]):
            parts.append(t.text or "")
        return normalize_ws("".join(parts))

    body = root.find("w:body", ns)
    if body is None:
        body = root
    for child in list(body):
        tag = child.tag.split("}")[-1]
        if tag == "p":
            txt = para_text(child)
            if txt:
                blocks.append({"text": txt})
        elif tag == "tbl":
            rows = []
            for tr in child.findall("w:tr", ns):
                cells = []
                for tc in tr.findall("w:tc", ns):
                    cell_parts = [para_text(p) for p in tc.findall("w:p", ns)]
                    cells.append(" ".join(x for x in cell_parts if x).strip())
                if any(cells):
                    rows.append(cells)
            if rows:
                blocks.append({"text": "\n".join(" | ".join(r) for r in rows), "kind": "table", "table_rows": rows})
    if not blocks:
        for p in root.iter("{%s}p" % ns["w"]):
            txt = para_text(p)
            if txt:
                blocks.append({"text": txt})
    text = "\n\n".join(b["text"] for b in blocks)
    return "docx", [_new_page(1, text, blocks)]


class _HTMLBlockParser:
    def __init__(self):
        from html.parser import HTMLParser
        self._parser_cls = HTMLParser

    def parse(self, raw: str):
        from html.parser import HTMLParser

        blocks = []
        cur = []
        skip = {"script", "style", "nav", "footer", "noscript"}

        class P(HTMLParser):
            def __init__(self):
                super().__init__(convert_charrefs=True)
                self.skip_depth = 0

            def handle_starttag(self, tag, attrs):
                if tag in skip:
                    self.skip_depth += 1
                if tag in ("p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "title", "figcaption", "blockquote", "tr", "dt", "dd") and cur:
                    self._flush()

            def handle_endtag(self, tag):
                if tag in skip and self.skip_depth > 0:
                    self.skip_depth -= 1
                if tag in ("p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "title", "figcaption", "blockquote", "tr", "dt", "dd") and cur:
                    self._flush()

            def handle_data(self, data):
                if self.skip_depth == 0:
                    s = data.strip()
                    if s:
                        cur.append(s)

            def _flush(self):
                txt = normalize_ws(" ".join(cur))
                if txt:
                    blocks.append({"text": txt})
                cur.clear()

        parser = P()
        parser.feed(raw)
        if cur:
            txt = normalize_ws(" ".join(cur))
            if txt:
                blocks.append({"text": txt})
        # merge consecutive fragments that are just prose sentences split by inline tags
        merged = []
        for b in blocks:
            t = b["text"]
            if merged and len(t) < 80 and len(merged[-1]["text"]) < 80 and not merged[-1]["text"].endswith((".", ":", "?", "!")):
                merged[-1]["text"] = normalize_ws(merged[-1]["text"] + " " + t)
            else:
                merged.append({"text": t})
        text = "\n\n".join(b["text"] for b in merged)
        return "html", [_new_page(1, text, merged)]


def extract_html(path: Path):
    raw = Path(path).read_text(encoding="utf-8-sig", errors="replace")
    return _HTMLBlockParser().parse(raw)


def normalize_input(path: Path):
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return extract_pdf(path)
    if suffix == ".json":
        import json
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if isinstance(data, dict) and isinstance(data.get("pages"), list):
            pages = []
            for i, pg in enumerate(data["pages"], 1):
                if isinstance(pg, str):
                    pages.append(_new_page(i, clean_text_block(pg)))
                elif isinstance(pg, dict):
                    text = clean_text_block(str(pg.get("text", "")))
                    pages.append({
                        "page": pg.get("page", i), "text": text,
                        "blocks": pg.get("blocks", []), "char_count": len(text.strip()),
                    })
            return "raw_pages.json", pages, []
        raise RuntimeError("JSON input has no 'pages' list; pass a PDF/TXT/MD/DOCX/HTML file instead")
    if suffix == ".docx":
        backend, pages = extract_docx(path)
        return backend, pages, []
    if suffix in (".html", ".htm", ".xhtml"):
        backend, pages = extract_html(path)
        return backend, pages, []
    backend, pages = extract_plain(path)
    return backend, pages, []



def main(argv=None):
    setup_stdio()
    ap = argparse.ArgumentParser(description="Extract page-delimited text from a paper (PDF/TXT/MD/JSON).")
    ap.add_argument("--input", required=True, help="Path to PDF/TXT/MD/JSON")
    ap.add_argument("--out", required=True, help="Output raw_pages.json")
    args = ap.parse_args(argv)

    path = Path(args.input)
    if not path.exists():
        print(f"ERROR: input not found: {path}", file=sys.stderr)
        return 1
    try:
        backend, pages, backend_errors = normalize_input(path)
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: could not extract text from {path}: {exc}", file=sys.stderr)
        write_json(args.out, {
            "source_file": str(path), "extractor": "none", "page_count": 0, "pages": [],
            "low_text_pages": [], "warnings": [f"extraction_failed: {exc}"],
            "backend_errors": [],
        })
        return 2

    total_chars = sum(len(p.get("text", "").strip()) for p in pages)
    pdf_backend = backend in ("pdfplumber", "pymupdf", "pypdf", "pdftotext")
    if not pdf_backend:
        low_text = []
    else:
        low_text = [p["page"] for p in pages if len(p.get("text", "").strip()) < 120]
    warnings = []
    min_chars_float = 200 if pdf_backend else 20
    if not pages or total_chars < min_chars_float:
        warnings.append("no_text_layer: extracted text is almost empty; the PDF is likely scanned or vector-outlined. Run OCR (ocr-tool / tesseract / render+vision) and save page texts into raw_pages.json, then rerun segment.py.")
    elif low_text and len(low_text) >= max(1, int(0.5 * len(pages))):
        warnings.append(f"many_low_text_pages: {len(low_text)}/{len(pages)} pages have <120 characters; check OCR/figures before trusting coverage.")
    if any(not p.get("blocks") for p in pages) and backend in ("pypdf", "pdftotext", "text"):
        warnings.append("no_layout_blocks: paragraph boundaries rely on whitespace/line heuristics; review segmentation report.")

    out = {
        "source_file": str(path),
        "source_name": path.name,
        "extractor": backend,
        "page_count": len(pages),
        "pages": pages,
        "total_chars": total_chars,
        "low_text_pages": low_text,
        "warnings": warnings,
        "backend_errors": backend_errors,
    }
    write_json(args.out, out)
    print(f"extractor={backend} pages={len(pages)} chars={total_chars} low_text_pages={low_text or '-'}")
    for w in warnings:
        print("WARNING:", w)
    ok = total_chars >= (200 if pdf_backend else 20)
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
