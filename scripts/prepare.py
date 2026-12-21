#!/usr/bin/env python3
"""One-command preparation: inspect case.json, locate source, extract, segment, mine terms.

Usage:
    python3 prepare.py --case /input/case.json --task /input/task.md --work /app/work
    python3 prepare.py --case /input/case.json --work /app/work --source /input/paper.pdf

Outputs under --work:
    case_brief.md, case_files.json, raw_pages.json, segments.jsonl, source_numbered.md,
    segmentation_report.json, glossary_candidates.csv
Prints a compact summary and the exact next commands.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pipeline_lib import (  # noqa: E402
    ensure_dir,
    find_case_id,
    guess_languages,
    read_json,
    setup_stdio,
    shorten,
    write_json,
    write_text,
)
from build_result import collect_required_fields  # noqa: E402

SCRIPT_DIR = Path(__file__).resolve().parent
SOURCE_EXTS = {".pdf", ".txt", ".md", ".markdown", ".json", ".csv", ".tsv", ".docx", ".html", ".tex"}
IGNORE_NAMES = {"task.md", "case.json", "config.json", "challenge.json", "case_brief.md"}


def iter_strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from iter_strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from iter_strings(v)


def discover_files(case, case_dir: Path, work: Path, skip_paths=None):
    found = []
    seen = set()
    skip_resolved = set()
    for sp in skip_paths or []:
        try:
            skip_resolved.add(Path(sp).resolve())
        except Exception:
            pass

    def add(p: Path, origin: str):
        try:
            rp = p.resolve()
        except Exception:
            return
        if rp in seen or rp in skip_resolved or not rp.exists() or not rp.is_file():
            return
        if rp.name in IGNORE_NAMES or work.resolve() in rp.parents:
            return
        seen.add(rp)
        found.append({"path": str(rp), "name": rp.name, "size": rp.stat().st_size, "origin": origin})

    if isinstance(case, dict):
        for s in iter_strings(case):
            cand = s.strip()
            if not cand or len(cand) > 400 or "\n" in cand:
                continue
            ml = re.match(r"^([A-Za-z]:[\\/][^\"']+|/[^\"']+)$", cand)
            if ml or re.search(r"\.(pdf|txt|md|markdown|json|csv|tsv|docx|html|tex)$", cand, re.I):
                p = Path(cand)
                if not p.is_absolute():
                    for base in (case_dir, Path.cwd()):
                        if (base / p).exists():
                            add(base / p, "case_reference")
                            break
                else:
                    add(p, "case_reference")
    # directory scan (case file directory and /input)
    for base in {case_dir, Path("/input")}:
        if not base.exists() or not base.is_dir():
            continue
        try:
            for p in base.iterdir():
                if p.is_file() and p.suffix.lower() in SOURCE_EXTS and p.name not in IGNORE_NAMES:
                    add(p, f"scan:{base}")
        except Exception:
            pass
    return found


def pick_primary(files):
    pdfs = [f for f in files if f["name"].lower().endswith(".pdf")]
    if pdfs:
        return sorted(pdfs, key=lambda f: -f["size"])[0]
    textual = [f for f in files if f["name"].lower().endswith((".md", ".markdown", ".txt", ".tex", ".json"))]
    if textual:
        return sorted(textual, key=lambda f: -f["size"])[0]
    return files[0] if files else None


def run_step(script, args):
    cmd = [sys.executable, str(SCRIPT_DIR / script)] + args
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    if out:
        print(out)
    if err:
        print(err, file=sys.stderr)
    return proc.returncode, out, err


def main(argv=None):
    setup_stdio()
    ap = argparse.ArgumentParser(description="Prepare work directory: inspect case, extract text, segment, mine terms.")
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--task", default="/input/task.md")
    ap.add_argument("--work", required=True)
    ap.add_argument("--source", default="", help="Optional explicit source file path (PDF/TXT/MD/JSON)")
    ap.add_argument("--max-candidates", type=int, default=60)
    args = ap.parse_args(argv)

    work = ensure_dir(args.work)
    case = {}
    case_path = Path(args.case)
    if case_path.exists():
        try:
            case = read_json(case_path)
        except Exception:
            try:
                case = json.loads(case_path.read_text(encoding="utf-8-sig"))
            except Exception as exc:  # noqa: BLE001
                print(f"WARNING: case.json unreadable: {exc}", file=sys.stderr)
    else:
        print(f"WARNING: case file not found: {case_path}", file=sys.stderr)
    task_text = ""
    if args.task and Path(args.task).exists():
        task_text = Path(args.task).read_text(encoding="utf-8-sig", errors="replace")

    case_dir = case_path.parent if case_path.exists() else Path("/input")
    if not case_dir.exists():
        case_dir = Path.cwd()
    files = discover_files(case, case_dir, work, skip_paths=[case_path])
    primary = None
    if args.source:
        sp = Path(args.source)
        if sp.exists():
            primary = {"path": str(sp.resolve()), "name": sp.name, "size": sp.stat().st_size, "origin": "cli"}
        else:
            print(f"ERROR: --source not found: {sp}", file=sys.stderr)
            return 1
    else:
        primary = pick_primary(files)

    src_lang, tgt_lang = guess_languages(case, task_text)
    case_id = find_case_id(case, "")
    contract_fields = collect_required_fields(case) if isinstance(case, dict) else []
    write_json(work / "case_files.json", {"case_id": case_id, "files": files, "primary": primary})

    lines = []
    lines.append("# Case brief\n")
    lines.append(f"- case file: `{args.case}` (exists={case_path.exists()})")
    lines.append(f"- case_id: `{case_id or '(not found in case.json; set explicitly if the harness uses another key)'}`")
    lines.append(f"- language guess: `{src_lang} -> {tgt_lang}` (override with --target-lang if task.md says otherwise)")
    lines.append(f"- task file: `{args.task}` (exists={bool(task_text)})")
    if isinstance(case, dict) and case:
        lines.append(f"- case.json top-level keys: {', '.join(case.keys())}")
    lines.append("")
    lines.append("## Output contract fields detected\n")
    lines.append("- " + (", ".join(f"`{f}`" for f in contract_fields) if contract_fields else "(none detected; read task.md/case.json manually and add required fields via work/result_extra.json)"))
    lines.append("")
    lines.append("## Files discovered\n")
    if files:
        for f in files:
            star = " **(primary)**" if primary and f["path"] == primary["path"] else ""
            lines.append(f"- `{f['path']}` ({f['size']} bytes, {f['origin']}){star}")
    else:
        lines.append("- (no source file discovered; pass --source PATH)")
    lines.append("")
    if task_text:
        lines.append("## Task excerpt (first 1500 chars of task.md)\n")
        lines.append("```")
        lines.append(task_text[:1500].strip())
        lines.append("```")
        lines.append("")

    status = {"needs_ocr": False, "prepared": False, "primary": primary}
    if primary is None:
        lines.append("## Next step\n")
        lines.append("- No input file found. Locate the paper in /input (or pass `--source`), then rerun prepare.py.")
        write_text(work / "case_brief.md", "\n".join(lines) + "\n")
        print("ERROR: no source file discovered. Inspect /input and rerun with --source PATH")
        return 2

    raw_path = work / "raw_pages.json"
    rc, _, _ = run_step("extract_pdf.py", ["--input", primary["path"], "--out", str(raw_path)])
    if rc == 2:
        status["needs_ocr"] = True
        lines.append("## Next step\n")
        lines.append("- Text layer is missing or nearly empty (likely scanned). Use the harness OCR tool (ocr-tool / tesseract / render+vision) to OCR each page, write the page texts into `raw_pages.json` (keep the JSON shape; fill `pages[].text`), then run `segment.py --raw raw_pages.json --out-dir work` and continue.")
        write_text(work / "case_brief.md", "\n".join(lines) + "\n")
        write_text(work / "prepare_status.json", json.dumps(status, ensure_ascii=False, indent=2))
        print("STATUS: needs_ocr=true. See work/case_brief.md; after OCR rerun segment.py/glossary.py/prepare with --source of OCR text.")
        return 0

    rc, _, _ = run_step("segment.py", ["--raw", str(raw_path), "--out-dir", str(work)])
    rc2, _, _ = run_step("glossary.py", ["mine", "--segments", str(work / "segments.jsonl"), "--out", str(work / "glossary_candidates.csv"), "--max", str(args.max_candidates)])
    status["prepared"] = rc == 0 and rc2 == 0

    # If the case bundles a glossary/constraint CSV with ready translations, seed work/glossary.csv
    seeded = False
    for f in files:
        if f["path"] == primary["path"]:
            continue
        if f["name"].lower().endswith((".csv", ".tsv")):
            try:
                head = Path(f["path"]).read_text(encoding="utf-8-sig", errors="replace")[:2000].lower()
            except Exception:
                continue
            if "source_term" in head and "translation" in head:
                if not (work / "glossary.csv").exists():
                    shutil.copyfile(f["path"], work / "glossary.csv")
                    seeded = True
                    lines.append(f"- Seeded `work/glossary.csv` from bundled file `{f['name']}` (review, extend, then lock).")
                break

    report_path = work / "segmentation_report.json"
    seg_note = ""
    if report_path.exists():
        rep = read_json(report_path)
        seg_note = f"{rep.get('segment_count')} segments, {rep.get('translatable_count')} translatable, {rep.get('translatable_words')} words; warnings: {rep.get('warnings') or 'none'}"
        lines.append("")
        lines.append("## Segmentation summary\n")
        lines.append(f"- {seg_note}")
    lines.append("")
    lines.append("## Next step\n")
    if seeded:
        lines.append("0. A bundled glossary was copied to `work/glossary.csv`; review/extend it, then skip to step 2 (`glossary.py lock`).")
    lines.append("1. Read `work/glossary_candidates.csv` and `work/source_numbered.md`; write `work/glossary.csv` (columns: source_term,translation,allowed_variants,forbidden_variants,case_sensitive,match_plural,notes,evidence). Include every term mandated by task.md/case.json first. If `task.md` or `case.json` supplies a glossary, obey it over mined candidates.")
    lines.append("2. `python3 scripts/glossary.py lock --csv work/glossary.csv --out work/glossary.locked.json`")
    lines.append(f"3. `python3 scripts/plan_batches.py --work work --target-lang {tgt_lang}`")
    lines.append("4. Translate each `work/batches/batch_XXX.md`, saving JSONL to `work/translations/part_XXX.jsonl`.")
    lines.append("5. `python3 scripts/finalize.py --case /input/case.json --work work --out /app/output`; fix P0 items from `work/qa/fix_queue.jsonl` via `work/translations/fix_001.jsonl` and rerun finalize.")
    write_text(work / "case_brief.md", "\n".join(lines) + "\n")
    write_text(work / "prepare_status.json", json.dumps(status, ensure_ascii=False, indent=2))
    print(f"BRIEF: case_id={case_id or '-'} lang={src_lang}->{tgt_lang} files={len(files)} primary={primary['name']} contract_fields={contract_fields or '-'}")
    print(f"status: {'prepared' if status['prepared'] else 'incomplete'}; see {work / 'case_brief.md'}")
    return 0 if status["prepared"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
