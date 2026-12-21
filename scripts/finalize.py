#!/usr/bin/env python3
"""One-command finalize: merge batches -> glossary check -> verify -> render -> result.json -> check.

Usage:
    python3 finalize.py --case /input/case.json --work /app/work --out /app/output
                        [--status auto|success|partial|unable|refused] [--status-reason "..."]
                        [--extra work/result_extra.json] [--skip-merge]

Always prints the QA gate and remaining P0 segment IDs. If the gate fails, fix
those IDs via work/translations/fix_001.jsonl (or edit the batch part file) and
rerun finalize. Honours honesty: --status success is downgraded to partial when
the gate has not passed (unless build_result --force-status is used directly).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pipeline_lib import (  # noqa: E402
    SKILL_SLUG,
    SKILL_VERSION,
    ensure_dir,
    guess_languages,
    read_json,
    read_jsonl,
    setup_stdio,
    write_json,
)
import merge_batches  # noqa: E402
import glossary  # noqa: E402
import verify  # noqa: E402
import render  # noqa: E402
import build_result  # noqa: E402
import result_check  # noqa: E402


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main(argv=None):
    setup_stdio()
    ap = argparse.ArgumentParser(description="Merge, verify, render and package outputs in one command.")
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--work", required=True)
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--status", default="auto")
    ap.add_argument("--status-reason", default="")
    ap.add_argument("--extra", default="")
    ap.add_argument("--skip-merge", action="store_true")
    ap.add_argument("--source-lang", default="")
    ap.add_argument("--target-lang", default="")
    ap.add_argument("--fail-on-gate", action="store_true")
    args = ap.parse_args(argv)

    work = Path(args.work)
    out_dir = ensure_dir(args.out)
    case_path = Path(args.case) if args.case else None
    case = {}
    if case_path and case_path.exists():
        try:
            case = read_json(case_path)
        except Exception:
            case = {}
    src_lang, tgt_lang = guess_languages(case, "")
    if args.source_lang:
        src_lang = args.source_lang
    if args.target_lang:
        tgt_lang = args.target_lang
    if not (work / "segments.jsonl").exists():
        print(f"ERROR: {work / 'segments.jsonl'} not found. Run prepare.py first.", file=sys.stderr)
        return 2

    print("== 1/6 merge batches ==")
    if not args.skip_merge:
        merge_batches.main(["--work", str(work)])
    else:
        print("skipped (--skip-merge)")

    print("== 2/6 glossary check ==")
    gl_path = work / "glossary.locked.json"
    tr_path = work / "translations.jsonl"
    if gl_path.exists():
        glossary.main(["check", "--segments", str(work / "segments.jsonl"), "--glossary", str(gl_path),
                       "--translations", str(tr_path), "--out", str(work / "glossary_check.json")])
    else:
        print("no glossary.locked.json; terminology consistency not machine-checked")

    print("== 3/6 verify ==")
    verify.main(["--work", str(work), "--out-dir", str(work / "qa"), "--source-lang", src_lang, "--target-lang", tgt_lang])

    qa_path = work / "qa" / "qa_report.json"
    qa = read_json(qa_path) if qa_path.exists() else None
    gate_pass = bool(qa and qa.get("gate", {}).get("pass"))

    print("== 4/6 copy QA artifacts & render ==")
    for src_name, dst_name in (
        ("qa/qa_summary.md", "qa_summary.md"),
        ("qa/qa_report.json", "qa_report.json"),
    ):
        sp = work / src_name
        if sp.exists():
            shutil.copyfile(sp, out_dir / dst_name)
    # JSON-array copies for the output dir (avoid .jsonl deliverables; work/ keeps jsonl for streaming tools)
    for src_name, dst_name in (
        ("qa/uncertainties.jsonl", "uncertainties.json"),
        ("segments.jsonl", "source_segments.json"),
    ):
        sp = work / src_name
        if sp.exists():
            rows, _ = read_jsonl(sp, tolerant=True)
            write_json(out_dir / dst_name, rows)
    render_args = ["--work", str(work), "--out-dir", str(out_dir), "--glossary", str(gl_path),
                   "--qa", str(qa_path), "--source-lang", src_lang, "--target-lang", tgt_lang]
    if case_path and case_path.exists():
        render_args += ["--case", str(case_path)]
    render.main(render_args)

    print("== 5/6 build result.json ==")
    extra = Path(args.extra) if args.extra else work / "result_extra.json"
    br_args = ["--case", str(case_path) if case_path else "", "--work", str(work), "--out", str(out_dir / "result.json"),
               "--status", args.status, "--status-reason", args.status_reason,
               "--source-lang", src_lang, "--target-lang", tgt_lang, "--output-dir", str(out_dir)]
    if extra.exists():
        br_args += ["--extra", str(extra)]
        print(f"using extra contract fields from {extra}")
    build_result.main(br_args)

    print("== 6/6 result check & manifest ==")
    check_rc = result_check.main(["--case", str(case_path) if case_path else "", "--result", str(out_dir / "result.json")])

    result = read_json(out_dir / "result.json")
    manifest_files = []
    for p in sorted(out_dir.rglob("*")):
        if p.is_file() and p.name != "manifest.json":
            manifest_files.append({
                "path": str(p.relative_to(out_dir)).replace("\\", "/"),
                "bytes": p.stat().st_size,
                "sha256": sha256_file(p),
            })
    manifest = {
        "schema": "paper-translation-evidence.manifest/v1",
        "generated_by": f"{SKILL_SLUG} v{SKILL_VERSION}",
        "case_id": result.get("case_id"),
        "status": result.get("status"),
        "gate_passed": gate_pass,
        "result_check_passed": check_rc == 0,
        "files": manifest_files,
    }
    write_json(out_dir / "manifest.json", manifest)

    # next-step summary
    fix_queue = read_jsonl(work / "qa" / "fix_queue.jsonl", tolerant=True)[0] if (work / "qa" / "fix_queue.jsonl").exists() else []
    p0 = [f["segment_id"] for f in fix_queue if f.get("priority") == "P0"]
    p1 = [f["segment_id"] for f in fix_queue if f.get("priority") == "P1"]
    print("")
    print(f"FINALIZE DONE: gate={'PASS' if gate_pass else 'FAIL'} status={result.get('status')} coverage={qa['metrics']['coverage']['rate'] if qa else 'n/a'} blockers={qa['gate']['blocker_count'] if qa else 'n/a'} review_flags={qa['gate']['review_flag_count'] if qa else 'n/a'} result_check={'PASS' if check_rc == 0 else 'FAIL'}")
    if p0:
        print(f"P0 fix needed ({len(p0)}): {', '.join(p0[:25])}" + (" ..." if len(p0) > 25 else ""))
        print("  -> read work/qa/fix_queue.jsonl, write revised lines to work/translations/fix_001.jsonl, rerun finalize")
    if p1:
        print(f"P1 review suggested ({len(p1)}): {', '.join(p1[:20])}" + (" ..." if len(p1) > 20 else ""))
    print(f"outputs in {out_dir}: " + ", ".join(f["path"] for f in manifest_files))
    if args.fail_on_gate and (not gate_pass or check_rc != 0):
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
