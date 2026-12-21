#!/usr/bin/env python3
"""Merge per-batch translation JSONL files into work/translations.jsonl.

Usage:
    python3 merge_batches.py --work work [--batch-dir work/batches] [--translations-dir work/translations]

- Reads expected IDs from batch_index.json (or all translatable segments when no index exists).
- Reads part_XXX.jsonl / batch_XXX.jsonl for each batch, then any fix_*.jsonl /
  revised*.jsonl / override*.jsonl files (sorted) which override earlier records by ID.
- Tolerates BOM, code fences and a whole-file JSON array; records invalid lines.
- Missing IDs are reported (not fatal) so verify.py can flag them precisely.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pipeline_lib import (  # noqa: E402
    ensure_dir,
    load_segments,
    read_json,
    read_jsonl,
    setup_stdio,
    sha1_text,
    write_json,
    write_jsonl,
)

ID_RE = re.compile(r"^([A-Za-z]{1,4}\d{2,5})$")


def parse_translation_file(path: Path):
    """Return (records, bad_lines). Accepts JSONL, fenced JSONL, or a JSON array/dict."""
    raw = path.read_text(encoding="utf-8-sig", errors="replace")
    text = raw.strip()
    if not text:
        return [], []
    records = []
    bad = []
    # whole-file JSON array or object
    if text[0] in "[{":
        try:
            obj = json.loads(text)
            if isinstance(obj, list):
                items = obj
            elif isinstance(obj, dict) and isinstance(obj.get("translations"), list):
                items = obj["translations"]
            elif isinstance(obj, dict) and "id" in obj and ("translation" in obj or "text" in obj):
                items = [obj]
            else:
                items = None
            if items is not None:
                for it in items:
                    if isinstance(it, dict):
                        records.append(it)
                if records:
                    norm, bad_norm = _normalize_records(records, Path(path).name)
                    return norm, bad_norm
        except Exception:
            pass
    # JSONL (possibly wrapped in ``` fences)
    for lineno, line in enumerate(text.split("\n"), 1):
        s = line.strip()
        if not s or s.startswith("```"):
            continue
        if s.startswith("{") and s.endswith("}") is False:
            # maybe multi-line object; accumulate not attempted—report
            pass
        rec = None
        try:
            rec = json.loads(s)
        except Exception:
            m = re.search(r"\{.*\}\s*$", s)
            if m:
                try:
                    rec = json.loads(m.group(0))
                except Exception:
                    rec = None
        if isinstance(rec, dict):
            records.append(rec)
        elif isinstance(rec, list):
            records.extend([r for r in rec if isinstance(r, dict)])
        else:
            bad.append({"line": lineno, "error": "not a JSON object", "text": s[:160]})
    norm, bad_norm = _normalize_records(records, Path(path).name)
    return norm, bad + bad_norm


def _normalize_records(records, source_name):
    out = []
    bad = []
    for i, r in enumerate(records, 1):
        sid = r.get("id") or r.get("segment_id") or r.get("sid") or r.get("ID")
        tr = r.get("translation")
        if tr is None:
            tr = r.get("target") if r.get("target") is not None else r.get("text")
        if tr is None and r.get("zh") is not None:
            tr = r.get("zh")
        if not isinstance(sid, str) or not sid.strip():
            bad.append({"line": i, "error": "missing id", "text": json.dumps(r, ensure_ascii=False)[:160]})
            continue
        if tr is None:
            bad.append({"line": i, "error": f"{sid}: missing translation field", "text": json.dumps(r, ensure_ascii=False)[:160]})
            continue
        if isinstance(tr, (list, tuple)):
            tr = " ".join(str(x) for x in tr)
        tr = str(tr).strip()
        # sentence-level alignment: accept a sentences list (each translation of one source sentence)
        raw_sents = r.get("sentences")
        norm_sents = []
        if isinstance(raw_sents, (list, tuple)):
            for x in raw_sents:
                if isinstance(x, dict):
                    x = x.get("translation") or x.get("text") or x.get("zh") or ""
                norm_sents.append(str(x).strip() if x is not None else "")
        if norm_sents and not any(norm_sents):
            norm_sents = []
        if norm_sents and not tr:
            tr = " ".join(x for x in norm_sents if x)
        unc = r.get("uncertainty", [])
        if isinstance(unc, str):
            unc = [{"type": "other", "detail": unc}] if unc.strip() else []
        elif isinstance(unc, dict):
            unc = [unc]
        elif not isinstance(unc, list):
            unc = []
        norm_unc = []
        for u in unc:
            if isinstance(u, str):
                norm_unc.append({"type": "other", "detail": u})
            elif isinstance(u, dict):
                norm_unc.append({
                    "type": str(u.get("type", "other")),
                    "detail": str(u.get("detail", u.get("note", ""))),
                })
        notes = r.get("notes", "")
        if isinstance(notes, list):
            notes = "; ".join(str(x) for x in notes)
        rec_out = {
            "id": sid.strip(),
            "translation": tr,
            "notes": str(notes or "").strip(),
            "uncertainty": norm_unc,
            "revised": bool(r.get("revised", False)),
            "source_file": source_name,
        }
        if norm_sents:
            rec_out["sentences"] = norm_sents
        out.append(rec_out)
    return out, bad


def find_batch_file(candidates, translations_dir: Path, batch_no: int):
    for c in candidates or []:
        p = Path(c)
        if p.exists():
            return p
    for pat in (f"part_{batch_no:03d}*.jsonl", f"batch_{batch_no:03d}*.jsonl", f"{batch_no:03d}.jsonl", f"part_{batch_no}*.jsonl"):
        hits = sorted(translations_dir.glob(pat))
        if hits:
            return hits[-1]
    return None


def main(argv=None):
    setup_stdio()
    ap = argparse.ArgumentParser(description="Merge batch translation JSONL files.")
    ap.add_argument("--work", required=True)
    ap.add_argument("--batch-dir", default="")
    ap.add_argument("--translations-dir", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--report", default="")
    ap.add_argument("--strict", action="store_true", help="Exit 2 when any expected ID or invalid line is missing")
    args = ap.parse_args(argv)

    work = Path(args.work)
    batch_dir = Path(args.batch_dir) if args.batch_dir else work / "batches"
    tdir = Path(args.translations_dir) if args.translations_dir else work / "translations"
    ensure_dir(tdir)
    segments, _ = load_segments(work / "segments.jsonl")
    seg_ids = [s["id"] for s in segments]
    seg_by_id = {s["id"]: s for s in segments}

    index_path = batch_dir / "batch_index.json"
    expected = []
    batch_info = []
    if index_path.exists():
        index = read_json(index_path)
        for b in index.get("batches", []):
            ids = [i for i in b.get("ids", []) if i in seg_by_id]
            expected.extend(ids)
            batch_info.append((b.get("batch"), ids, b.get("output_candidates", [])))
    else:
        expected = [s["id"] for s in segments if s.get("translatable", True)]
        batch_info = [(None, expected, [])]

    ordered_unique = []
    seen_exp = set()
    for sid in expected:
        if sid not in seen_exp:
            seen_exp.add(sid)
            ordered_unique.append(sid)
    expected = ordered_unique

    merged = {}
    files_used = []
    bad_lines = []
    duplicates_overridden = []
    per_batch_missing = {}

    def consume(path: Path, is_override=False):
        nonlocal merged
        recs, bad = parse_translation_file(path)
        bad_lines.extend([{"file": path.name, **b} for b in bad])
        added = 0
        for r in recs:
            sid = r["id"]
            if sid in merged:
                if is_override or merged[sid]["translation"] != r["translation"] or merged[sid]["source_file"] != path.name:
                    duplicates_overridden.append({
                        "id": sid, "old_file": merged[sid]["source_file"], "new_file": path.name,
                        "changed_text": merged[sid]["translation"] != r["translation"],
                    })
            if is_override:
                r["revised"] = True
            merged[sid] = r
            added += 1
        files_used.append({"file": str(path), "records": added, "bad_lines": len(bad), "override": is_override})

    for batch_no, ids, candidates in batch_info:
        p = find_batch_file(candidates, tdir, batch_no) if batch_no is not None else None
        if p is None and batch_no is None:
            for pat in ("part_*.jsonl", "batch_*.jsonl", "imported*.jsonl"):
                for f in sorted(tdir.glob(pat)):
                    consume(f)
                    p = f
            continue
        if p is None:
            per_batch_missing[batch_no] = ids
            continue
        consume(p)
        got_here = {r["id"] for r in parse_translation_file(p)[0]}
        miss_here = [i for i in ids if i not in got_here]
        if miss_here:
            per_batch_missing[batch_no] = miss_here

    # override / revision files
    override_files = []
    for pat in ("fix_*.jsonl", "revised*.jsonl", "override*.jsonl", "fix_*.json"):
        override_files.extend(sorted(tdir.glob(pat)))
    seen_f = set()
    for f in override_files:
        if f in seen_f:
            continue
        seen_f.add(f)
        consume(f, is_override=True)

    ordered_records = []
    for sid in seg_ids:
        if sid in merged:
            rec = dict(merged[sid])
            rec["translation_sha1"] = sha1_text(rec["translation"])[:12]
            ordered_records.append(rec)
    unknown = sorted(set(merged) - set(seg_ids))
    for sid in unknown:
        rec = dict(merged[sid])
        rec["translation_sha1"] = sha1_text(rec["translation"])[:12]
        ordered_records.append(rec)

    missing = [i for i in expected if i not in merged]
    empty = [r["id"] for r in ordered_records if not r["translation"].strip()]

    out_path = Path(args.out) if args.out else work / "translations.jsonl"
    write_jsonl(out_path, ordered_records)
    report = {
        "expected_count": len(expected),
        "received_count": len([i for i in expected if i in merged]),
        "missing_ids": missing,
        "missing_by_batch": {str(k): v for k, v in per_batch_missing.items()},
        "empty_translation_ids": empty,
        "unknown_ids": unknown,
        "invalid_lines": bad_lines,
        "overridden_records": duplicates_overridden,
        "files_used": files_used,
        "records_in_output": len(ordered_records),
        "translations_file": str(out_path),
    }
    report_path = Path(args.report) if args.report else work / "merge_report.json"
    write_json(report_path, report)
    print(f"merged records={len(ordered_records)} expected={len(expected)} missing={len(missing)} invalid_lines={len(bad_lines)} overrides={len(duplicates_overridden)} -> {out_path}")
    if missing:
        print("missing ids (first 30):", ", ".join(missing[:30]) + (" ..." if len(missing) > 30 else ""))
    if bad_lines:
        print("WARNING invalid lines:", len(bad_lines), "(see merge_report.json)")
    if unknown:
        print("WARNING unknown ids:", ", ".join(unknown[:10]))
    if args.strict and (missing or bad_lines or empty):
        return 2
    if not ordered_records:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
