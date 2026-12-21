#!/usr/bin/env python3
"""Restrict translation scope when task.md/case.json asks for a subset of the paper.

Usage:
    python3 scope.py --segments work/segments.jsonl --ids S006-S012 --reason "task.md: translate Abstract and Sec 1"
    python3 scope.py --segments work/segments.jsonl --sections "Abstract,Introduction" --reason "only abstract + intro"
    python3 scope.py --segments work/segments.jsonl --types title,abstract --reason "title+abstract only"

Behaviour:
- First run backs up the full segmentation to <segments>.full.jsonl; later runs read from the
  backup, so scope can be changed/restored idempotently.
- Out-of-scope translatable segments become translatable=false with flag "out_of_scope";
  they stay in the bilingual output as preserved source (labelled as out of scope), and
  verify.py coverage excludes them. Writes scope.json with the reason and selected IDs.
- Must be run BEFORE plan_batches.py (it plans from translatable segments).
"""
from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pipeline_lib import (  # noqa: E402
    read_jsonl,
    setup_stdio,
    write_json,
    write_jsonl,
)


def expand_ids(spec: str, all_ids):
    out = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part and part.count("-") == 1:
            a, b = [x.strip() for x in part.split("-")]
            if a in all_ids and b in all_ids:
                i, j = sorted((all_ids.index(a), all_ids.index(b)))
                out.extend(all_ids[i:j + 1])
                continue
        if part in all_ids:
            out.append(part)
        else:
            raise SystemExit(f"ERROR: unknown segment id in --ids: {part}")
    return out


def main(argv=None):
    setup_stdio()
    ap = argparse.ArgumentParser(description="Set translation scope for a task that asks for a subset.")
    ap.add_argument("--segments", required=True, help="work/segments.jsonl")
    ap.add_argument("--ids", default="", help="e.g. S006-S012,S020")
    ap.add_argument("--sections", default="", help="comma separated section names (substring, case-insensitive), e.g. Abstract,Introduction")
    ap.add_argument("--types", default="", help="comma separated segment types, e.g. title,abstract,caption")
    ap.add_argument("--reason", default="", help="Why scope is restricted (quote task.md/case.json)")
    ap.add_argument("--out", default="", help="Output segments path (default: overwrite --segments)")
    args = ap.parse_args(argv)

    seg_path = Path(args.segments)
    full_backup = seg_path.with_suffix(".full.jsonl")
    if not full_backup.exists():
        shutil.copyfile(seg_path, full_backup)
    segments, _ = read_jsonl(full_backup, tolerant=True)
    if not isinstance(segments, list):
        segments = []
    all_ids = [s["id"] for s in segments]
    translatable_ids = [s["id"] for s in segments if s.get("translatable", True)]

    selected = set()
    if args.ids:
        selected.update(expand_ids(args.ids, all_ids))
    if args.sections:
        wanted = [x.strip().lower() for x in args.sections.split(",") if x.strip()]
        for s in segments:
            if not s.get("translatable", True):
                continue
            sec = (s.get("section") or "").lower()
            if any(w == sec or (len(w) >= 3 and (w in sec or sec in w)) for w in wanted):
                selected.add(s["id"])
    if args.types:
        wanted = {x.strip().lower() for x in args.types.split(",") if x.strip()}
        for s in segments:
            if s.get("translatable", True) and s.get("type") in wanted:
                selected.add(s["id"])

    if not (args.ids or args.sections or args.types):
        raise SystemExit("ERROR: give at least one of --ids / --sections / --types")
    if not selected:
        raise SystemExit("ERROR: scope selection matched no translatable segment; inspect work/source_numbered.md")

    scoped_out = []
    for s in segments:
        was_tr = s.get("translatable", True)
        flags = set(s.get("flags", []))
        flags.discard("out_of_scope")
        if was_tr and s["id"] not in selected:
            s["translatable"] = False
            flags.add("out_of_scope")
            scoped_out.append(s["id"])
        elif was_tr and s["id"] in selected:
            s["translatable"] = True
            # restore original type flags only (out_of_scope removed)
        elif not was_tr:
            s["translatable"] = False
        s["flags"] = sorted(flags)

    out_path = Path(args.out) if args.out else seg_path
    write_jsonl(out_path, segments)
    scope_info = {
        "mode": "restricted",
        "reason": args.reason or "task specifies a subset",
        "requested": {"ids": args.ids, "sections": args.sections, "types": args.types},
        "in_scope_translatable_ids": [i for i in translatable_ids if i in selected],
        "out_of_scope_ids": scoped_out,
        "note": "Out-of-scope segments keep their original text (translatable=false, flag=out_of_scope); verify coverage excludes them. Full segmentation backup: " + full_backup.name,
    }
    write_json(out_path.parent / "scope.json", scope_info)
    print(f"scope restricted: in_scope={len(scope_info['in_scope_translatable_ids'])} out_of_scope={len(scoped_out)} reason={scope_info['reason']}")
    if scoped_out:
        print("out_of_scope ids (first 30):", ", ".join(scoped_out[:30]) + (" ..." if len(scoped_out) > 30 else ""))
    print("next: run plan_batches.py (it only plans translatable segments)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
