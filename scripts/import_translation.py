#!/usr/bin/env python3
"""Import an existing translation for review/revision mode (case provides a draft translation).

Usage:
    python3 import_translation.py --segments work/segments.jsonl --input draft.md --out work/translations.jsonl
    python3 import_translation.py --segments work/segments.jsonl --input draft.tsv --out work/translations.jsonl --format auto

Supported inputs:
    .jsonl/.json  records with id/segment_id and translation/target/text
    .tsv/.csv     header with id/segment_id + translation/translated/target/zh (+ optional notes)
    .md/.txt      markdown with [S001] markers (our bilingual.md layout supported), or plain
                  paragraphs aligned sequentially to translatable segments (alignment='sequential',
                  always report count mismatch to the user for manual check)

The imported file can then be verified with finalize.py / verify.py. Fixes go to
work/translations/fix_001.jsonl and override imported records by ID.
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pipeline_lib import load_segments, setup_stdio, write_json, write_jsonl, normalize_ws  # noqa: E402
from merge_batches import parse_translation_file  # noqa: E402

MARKER_RE = re.compile(r"^\s*(?:#{1,6}\s*)?\[?(S\d{2,5})\]?\b.*$")
TRANS_LABEL_RE = re.compile(r"(译文|translation|target|\bzh\b|\u8bd1\u6587)", re.I)
SRC_LABEL_RE = re.compile(r"(原文|source|\ben\b)", re.I)


def parse_markdown(text: str, segments):
    lines = text.replace("\r\n", "\n").split("\n")
    marker_idx = [i for i, ln in enumerate(lines) if MARKER_RE.match(ln) and MARKER_RE.match(ln).group(1)]
    records = {}
    if marker_idx:
        for n, start in enumerate(marker_idx):
            sid = MARKER_RE.match(lines[start]).group(1)
            end = marker_idx[n + 1] if n + 1 < len(marker_idx) else len(lines)
            block = lines[start + 1:end]
            # locate translation label line
            t_idx = None
            for j, ln in enumerate(block):
                if TRANS_LABEL_RE.search(ln) and ("**" in ln or ":" in ln or "\uff1a" in ln):
                    t_idx = j
                    break
            if t_idx is None:
                # fallback: any non-empty non-quote line not resembling source label
                cand = [ln for ln in block if ln.strip() and not ln.lstrip().startswith(">") and not SRC_LABEL_RE.search(ln)]
                trans = " ".join(x.strip() for x in cand[:3])
            else:
                parts = []
                for ln in block[t_idx + 1:]:
                    s = ln.strip()
                    if not s:
                        if parts:
                            break
                        continue
                    if s.startswith("> ") or s == ">":
                        parts.append(s[2:] if s.startswith("> ") else "")
                    elif s.startswith("**") or s.startswith("###") or s.startswith("<sub>"):
                        break
                    else:
                        parts.append(s)
                trans = "\n".join(parts).strip()
            # strip preserved markers
            trans = re.sub(r"^\u3014.*?\u3015$", "", trans).strip()
            if trans and not trans.startswith("\u3014\u672a\u8bd1"):
                records[sid] = {"id": sid, "translation": trans, "notes": "", "uncertainty": [], "imported": True, "alignment": "id_marker"}
    if records:
        return records, "id_marker"
    # sequential paragraph alignment
    paras = [normalize_ws(p) for p in re.split(r"\n\s*\n", text) if normalize_ws(p)]
    paras = [p for p in paras if not p.startswith("#") and len(p) > 15]
    translatable = [s for s in segments if s.get("translatable", True)]
    for seg, para in zip(translatable, paras):
        records[seg["id"]] = {"id": seg["id"], "translation": para, "notes": "", "uncertainty": [], "imported": True, "alignment": "sequential"}
    return records, "sequential"


def parse_table(path: Path):
    raw = path.read_text(encoding="utf-8-sig", errors="replace")
    delim = "\t" if path.suffix.lower() == ".tsv" or raw.count("\t") >= raw.count(",") else ","
    reader = csv.DictReader(raw.splitlines(), delimiter=delim)
    fields = {(f or "").strip().lower(): f for f in (reader.fieldnames or [])}
    id_col = next((fields[k] for k in ("id", "segment_id", "sid", "segment") if k in fields), None)
    tr_col = next((fields[k] for k in ("translation", "translated", "target", "zh", "translated_text", "target_text") if k in fields), None)
    note_col = next((fields[k] for k in ("notes", "note") if k in fields), None)
    if not id_col or not tr_col:
        raise SystemExit(f"TSV/CSV needs id and translation columns; found: {reader.fieldnames}")
    records = {}
    for row in reader:
        sid = (row.get(id_col) or "").strip()
        tr = (row.get(tr_col) or "").strip()
        if sid and tr:
            records[sid] = {"id": sid, "translation": tr, "notes": (row.get(note_col) or "").strip() if note_col else "",
                            "uncertainty": [], "imported": True, "alignment": "table"}
    return records, "table"


def main(argv=None):
    setup_stdio()
    ap = argparse.ArgumentParser(description="Import existing translation for verification/revision.")
    ap.add_argument("--segments", required=True)
    ap.add_argument("--input", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--format", default="auto", choices=["auto", "jsonl", "tsv", "markdown"])
    args = ap.parse_args(argv)

    segments, _ = load_segments(args.segments)
    seg_ids = [s["id"] for s in segments]
    translatable = [s["id"] for s in segments if s.get("translatable", True)]
    path = Path(args.input)
    suffix = path.suffix.lower()
    fmt = args.format
    if fmt == "auto":
        if suffix in (".jsonl", ".json"):
            fmt = "jsonl"
        elif suffix in (".tsv", ".csv"):
            fmt = "tsv"
        else:
            fmt = "markdown"
    if fmt == "jsonl":
        recs, bad = parse_translation_file(path)
        records = {r["id"]: {**r, "imported": True, "alignment": "id"} for r in recs}
        alignment = "id"
    elif fmt == "tsv":
        records, alignment = parse_table(path)
    else:
        records, alignment = parse_markdown(path.read_text(encoding="utf-8-sig", errors="replace"), segments)

    ordered = []
    for sid in seg_ids:
        if sid in records:
            r = records[sid]
            ordered.append({
                "id": sid, "translation": str(r.get("translation", "")).strip(),
                "notes": str(r.get("notes", "") or ""), "uncertainty": r.get("uncertainty") or [],
                "imported": True, "alignment": alignment, "source_file": path.name,
            })
    missing = [i for i in translatable if i not in records]
    write_jsonl(args.out, ordered)
    print(f"imported {len(ordered)}/{len(translatable)} translatable segments (alignment={alignment}); missing {len(missing)}")
    if alignment == "sequential":
        print("NOTE: sequential paragraph alignment was used; verify the mapping before trusting QA results.")
    if missing:
        print("missing (first 20):", ", ".join(missing[:20]))
    return 0 if ordered else 2


if __name__ == "__main__":
    raise SystemExit(main())
