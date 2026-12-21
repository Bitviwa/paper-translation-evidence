#!/usr/bin/env python3
"""Plan translation batches and emit self-contained batch packets.

Usage:
    python3 plan_batches.py --work work --max-words 650 --max-batches 28

Reads  work/segments.jsonl, work/glossary.locked.json
Writes work/batches/batch_001.md ... , work/batches/batch_index.json, work/batches/plan_summary.md

Each packet contains: task rules, the locked glossary (or a focused subset),
a context anchor (previous source paragraph tail), the exact segment IDs with
page/section locators, and the JSONL output path the translator must write.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pipeline_lib import (  # noqa: E402
    ensure_dir,
    load_segments,
    normalize_ws,
    read_json,
    setup_stdio,
    shorten,
    word_count,
    write_json,
    write_text,
)
from glossary import find_hits_in_text, compile_glossary, load_locked_glossary, segment_hits  # noqa: E402

LANG_LABEL = {"zh": "简体中文", "en": "English", "ja": "日本語"}


def parse_ids(spec: str, all_ids):
    if not spec:
        return list(all_ids)
    want = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part and part.count("-") == 1:
            a, b = part.split("-")
            a, b = a.strip(), b.strip()
            if a in all_ids and b in all_ids:
                i, j = all_ids.index(a), all_ids.index(b)
                want.extend(all_ids[i:j + 1])
                continue
        if part in all_ids:
            want.append(part)
        else:
            raise SystemExit(f"unknown segment id in --ids: {part}")
    # preserve document order, unique
    seen = set()
    out = []
    for sid in all_ids:
        if sid in set(want) and sid not in seen:
            seen.add(sid)
            out.append(sid)
    return out


def pack_batches(segments, max_words, max_batches):
    batches = []
    cur = []
    cur_words = 0
    for seg in segments:
        w = max(1, seg["word_count"])
        if cur and cur_words + w > max_words:
            batches.append(cur)
            cur = []
            cur_words = 0
        cur.append(seg)
        cur_words += w
    if cur:
        batches.append(cur)
    # enforce max_batches by merging adjacent smallest batches if needed
    if len(batches) > max_batches:
        # compute required cap and repack evenly
        total = sum(max(1, s["word_count"]) for s in segments)
        cap = math.ceil(total / max_batches) + 1
        batches = []
        cur, cur_words = [], 0
        for seg in segments:
            w = max(1, seg["word_count"])
            if cur and (cur_words + w > cap or len(batches) >= max_batches - 1):
                batches.append(cur)
                cur, cur_words = [], 0
            cur.append(seg)
            cur_words += w
        if cur:
            batches.append(cur)
    return batches


def render_packet(batch_no, total_batches, batch_segs, ctx, glossary_rows, target_lang,
                  part_path, work_hint):
    lines = []
    lang_label = LANG_LABEL.get(target_lang, target_lang)
    lines.append(f"# \u7ffb\u8bd1\u6279\u6b21 {batch_no:03d} / {total_batches:03d} \u2014 \u81ea\u5305\u542b\u4efb\u52a1\u5305\n")
    lines.append(f"\u4efb\u52a1\uff1a\u5c06\u4e0b\u5217 {len(batch_segs)} \u4e2a\u6bb5\u843d\u4ece\u539f\u6587\u5b8c\u6574\u3001\u51c6\u786e\u5730\u7ffb\u8bd1\u4e3a**{lang_label}**\uff0c\u5e76\u628a\u7ed3\u679c\u5199\u5165 `{part_path}`\uff08UTF-8\uff0cJSONL\uff09\u3002\n")

    lines.append("## \u8f93\u51fa\u683c\u5f0f\uff08\u5fc5\u987b\u4e25\u683c\u9075\u5b88\uff09\n")
    lines.append("- \u6bcf\u884c\u4e00\u4e2a JSON \u5bf9\u8c61\uff1a`{\"id\":\"S001\",\"translation\":\"\u2026\",\"notes\":\"\u2026\",\"uncertainty\":[]}`\uff08\u6309\u4e0b\u9762\u6bb5\u843d\u987a\u5e8f\uff0c\u6bcf\u4e2a ID \u6070\u597d\u4e00\u6b21\uff09\u3002")
    lines.append("- \u4e0d\u8981\u8f93\u51fa Markdown \u4ee3\u7801\u5757\u3001\u4e0d\u8981\u52a0\u89e3\u91ca\u6587\u5b57\u3001\u4e0d\u8981\u6539\u5199 ID\uff1bJSON \u5b57\u7b26\u4e32\u5185\u7684\u5f15\u53f7/\u6362\u884c\u7b26\u5fc5\u987b\u6b63\u786e\u8f6c\u4e49\u3002")
    lines.append("- `notes`\uff1a\u7b80\u77ed\u8bf4\u660e\u672c\u6bb5\u8bd1\u6cd5\u4f9d\u636e\uff08\u7528\u5230\u54ea\u4e9b\u9501\u5b9a\u672f\u8bed\u3001\u5904\u7406\u4e86\u4ec0\u4e48\u53e5\u5f0f/\u6307\u4ee3/\u9650\u5b9a\u6761\u4ef6\uff09\uff0c\u53ef\u7a7a\u3002")
    lines.append("- `uncertainty`\uff1a\u5217\u8868\uff0c\u6bcf\u9879 `{\"type\":\"term|formula|ambiguous|ocr|other\",\"detail\":\"\u5177\u4f53\u95ee\u9898\"}`\uff1b\u6ca1\u6709\u5219\u4e3a `[]`\u3002\u8bd1\u4e0d\u51c6/\u6b8b\u7f3a\u5904\u5728\u8bd1\u6587\u4e2d\u7528 `\u3014\u8bd1\u540d\u5f85\u6838: \u2026\u3015` \u6216 `\u3014\u539f\u6587\u4e0d\u6e05: \u2026\u3015` \u6807\u51fa\uff0c\u4e0d\u5f97\u542b\u7cca\u5e26\u8fc7\u3002\n")

    lines.append("## \u7ffb\u8bd1\u7ea6\u675f\uff08\u54c1\u8d28\u4e0e\u4e00\u81f4\u6027\uff09\n")
    lines.append("1. **\u5b8c\u6574\u7ffb\u8bd1**\uff1a\u9010\u53e5\u5bf9\u5e94\uff0c\u4e0d\u6f0f\u53e5\u3001\u4e0d\u5408\u5e76\u3001\u4e0d\u6458\u8981\u3001\u4e0d\u6539\u5199\u3001\u4e0d\u81ea\u52a8\u8865\u5145\u539f\u6587\u6ca1\u6709\u7684\u5185\u5bb9\uff1b\u4fdd\u7559\u539f\u6587\u7684\u4fdd\u7559\u6001\u5ea6\u4e0e\u8bed\u6c14\uff08\u53ef\u80fd/\u53ef\u80fd\u4f1a/\u63d0\u793a/\u53ef\u80fd\u8868\u660e \u2260 \u8bc1\u660e\uff09\u3002")
    lines.append("2. **\u672f\u8bed\u9501\u5b9a**\uff1a\u4e0b\u8868\u4e2d\u51fa\u73b0\u4e8e\u672c\u6bb5\u7684\u672f\u8bed\uff0c\u8bd1\u6587\u5fc5\u987b**\u9010\u5b57**\u4f7f\u7528\u201c\u9501\u5b9a\u8bd1\u540d\u201d\uff0c\u4e0d\u5f97\u7528\u540c\u4e49\u66ff\u6362\u8bcd\uff1b\u7981\u7528\u8bd1\u540d\u4e00\u5f8b\u4e0d\u5f97\u51fa\u73b0\u3002\u672a\u5728\u8868\u4e2d\u7684\u672f\u8bed\uff0c\u540c\u4e00\u672f\u8bed\u5728\u672c\u6bb5\u4e0e\u540e\u6587\u4fdd\u6301\u4e00\u81f4\uff0c\u5e76\u5728 `notes` \u4e2d\u8bf4\u660e\u5019\u9009\u8bd1\u6cd5\u3002")
    lines.append("3. **\u6570\u5b57\u4e0e\u5355\u4f4d**\uff1a\u6240\u6709\u6570\u503c\u3001\u767e\u5206\u6bd4\u3001\u8303\u56f4\u3001P \u503c\u3001n\u3001\u7f6e\u4fe1\u533a\u95f4\u3001\u00b1\u3001\u5355\u4f4d\u3001\u5e74\u4efd\u4e0e\u7248\u672c\u53f7\u4e0e\u539f\u6587\u5b8c\u5168\u4e00\u81f4\uff08\u4f7f\u7528\u963f\u62c9\u4f2f\u6570\u5b57\u4e0e\u539f\u5355\u4f4d\u7b26\u53f7\uff0c\u4e0d\u6362\u7b97\u3001\u4e0d\u56db\u820d\u4e94\u5165\uff09\u3002")
    lines.append("4. **\u5f15\u7528\u4e0e\u4ea4\u53c9\u5f15\u7528**\uff1a\u4fdd\u7559 `[12]`\u3001`[1\u20133]`\u3001`(Author et al., 2020)` \u7b49\u6587\u732e\u6807\u8bb0\u539f\u6837\uff1b`Fig. 2`\u2192`\u56fe 2`\u3001`Table 1`\u2192`\u8868 1`\u3001`Eq. (3)`\u2192`\u5f0f (3)`\u3001`Section 4.2`\u2192`\u7b2c 4.2 \u8282`\uff0c\u7f16\u53f7\u4e0d\u53d8\u3002")
    lines.append("5. **\u516c\u5f0f\u4fdd\u62a4**\uff1a\u884c\u5185\u516c\u5f0f\uff08`$...$`\u3001`\\(...\\)`\u3001`\\[...\\]`\u3001`\\begin{...}...\\end{...}`\uff09\u539f\u6837\u62f7\u8d1d\uff0c\u4e0d\u7ffb\u8bd1\u53d8\u91cf\u540d\u3001\u4e0d\u6539\u7b26\u53f7\uff1b\u516c\u5f0f\u7f16\u53f7\u5982 `(1)` \u4fdd\u7559\u3002")
    lines.append("6. **\u6807\u9898/\u56fe\u8868\u9898\u6ce8/\u8868\u683c**\uff1a\u6807\u9898\u3001\u5c0f\u8282\u6807\u9898\u3001\u56fe\u8868\u9898\u6ce8\u4e0e\u8868\u5934/\u5355\u5143\u683c\u5747\u5b8c\u6574\u7ffb\u8bd1\uff1b\u8868\u683c\u4fdd\u7559\u884c\u5217\u987a\u5e8f\u4e0e\u6570\u503c\u3001\u7b26\u53f7\uff08`|`\u3001\u5236\u8868\u7b26\u3001\u6362\u884c\uff09\u3002")
    lines.append("7. **\u4e13\u6709\u540d\u8bcd**\uff1a\u4f5c\u8005\u59d3\u540d\u3001\u673a\u6784\u540d\u3001\u57fa\u56e0/\u86cb\u767d/\u8f6f\u4ef6\u540d\u4fdd\u7559\u539f\u6587\uff1b\u9996\u6b21\u51fa\u73b0\u7684\u7f29\u5199\u7528\u201c\u4e2d\u6587\u5168\u79f0\uff08English Full Name, ABBR\uff09\u201d\uff0c\u540e\u7eed\u7528\u9501\u5b9a\u8bd1\u540d\u6216\u7f29\u5199\u3002")
    lines.append("8. **\u4e0d\u6d6e\u5938**\uff1a\u4fdd\u7559\u5426\u5b9a\u3001\u9650\u5b9a\u6761\u4ef6\u3001\u56e0\u679c/\u8ba9\u6b65\u5173\u7cfb\uff08not/only/except/unless/although/however/because/lead to \u7b49\uff09\uff1b\u4e0d\u628a\u76f8\u5173\u6027\u8bf4\u6210\u56e0\u679c\uff0c\u4e0d\u628a\u76f8\u5173\u8bf4\u6210\u8bc1\u660e\u3002\n")

    lines.append("## \u9501\u5b9a\u672f\u8bed\u8868\uff08\u5fc5\u987b\u6267\u884c\uff09\n")
    if glossary_rows:
        lines.append("| \u539f\u6587\u672f\u8bed | \u9501\u5b9a\u8bd1\u540d\uff08\u5fc5\u7528\uff09 | \u7981\u7528\u8bd1\u540d | \u5907\u6ce8 |")
        lines.append("|---|---|---|---|")
        for e in glossary_rows:
            forb = "\u3001".join(e.get("forbidden_variants") or []) or "\u2014"
            note = (e.get("notes") or "").replace("|", "/")[:60] or "\u2014"
            lines.append(f"| {e['source_term']} | {e['translation']} | {forb} | {note} |")
    else:
        lines.append("\uff08\u672c\u6b21\u4efb\u52a1\u672a\u63d0\u4f9b\u9501\u5b9a\u672f\u8bed\u8868\uff1b\u8bf7\u81ea\u884c\u4fdd\u6301\u672f\u8bed\u4e00\u81f4\uff0c\u5e76\u5728 notes \u4e2d\u8bb0\u5f55\u5173\u952e\u8bd1\u540d\u4f9d\u636e\u3002\uff09")
    lines.append("")
    if ctx.get("previous_source"):
        lines.append("## \u4e0a\u6587\u951a\u70b9\uff08\u53ea\u4f9b\u8854\u63a5\u53c2\u8003\uff0c\u4e0d\u5f97\u91cd\u590d\u7ffb\u8bd1\uff09\n")
        lines.append(f"- \u4e0a\u4e00\u6bb5\uff08{ctx.get('previous_locator', '')}\uff09\u672b\u5c3e\uff1a{ctx['previous_source']}")
        if ctx.get("previous_section"):
            lines.append(f"- \u5f53\u524d\u7ae0\u8282\uff1a{ctx['previous_section']}")
        lines.append("")

    lines.append("## \u5f85\u7ffb\u8bd1\u6bb5\u843d\n")
    hits_compiled = compile_glossary(glossary_rows) if glossary_rows else []
    for seg in batch_segs:
        tag = "\u53ef\u7ffb\u8bd1" if seg.get("translatable", True) else "\u4fdd\u7559\u539f\u6587"
        flags = ("\uff1bflags: " + ", ".join(seg.get("flags", []))) if seg.get("flags") else ""
        lines.append(f"### {seg['id']} | {seg['locator']} | {seg['type']} | {seg['word_count']}w | {tag}{flags}")
        hits = find_hits_in_text(seg["source"], hits_compiled) if hits_compiled else []
        if hits:
            hit_str = "\uff1b".join(f"{h['source_term']} \u2192 {h['translation']}\u00d7{h['count']}" for h in hits)
            lines.append(f"\u672c\u6bb5\u547d\u4e2d\u9501\u5b9a\u672f\u8bed\uff1a{hit_str}")
        lines.append("")
        lines.append("> " + seg["source"].replace("\n", " "))
        lines.append("")
    lines.append("---\n")
    lines.append(f"\u73b0\u5728\u8bf7\u7ffb\u8bd1\u4ee5\u4e0a {len(batch_segs)} \u4e2a\u6bb5\u843d\uff0c\u5e76\u5c06 JSONL \u5199\u5165\uff1a`{part_path}`\u3002\u5199\u5b8c\u540e\u81ea\u68c0\uff1a\u6bcf\u4e2a ID \u90fd\u6709\u975e\u7a7a\u8bd1\u6587\u3001JSON \u53ef\u89e3\u6790\u3001\u672a\u9057\u6f0f\u6570\u5b57/\u5f15\u7528/\u516c\u5f0f\u3002")
    return "\n".join(lines) + "\n"


def main(argv=None):
    setup_stdio()
    ap = argparse.ArgumentParser(description="Plan translation batches and write self-contained batch packets.")
    ap.add_argument("--work", required=True, help="Work directory containing segments.jsonl and glossary.locked.json")
    ap.add_argument("--segments", default="")
    ap.add_argument("--glossary", default="")
    ap.add_argument("--out-dir", default="")
    ap.add_argument("--max-words", type=int, default=650)
    ap.add_argument("--max-batches", type=int, default=28)
    ap.add_argument("--target-lang", default="zh")
    ap.add_argument("--ids", default="", help="Optional subset, e.g. S001-S012,S020")
    ap.add_argument("--full-glossary-limit", type=int, default=35)
    args = ap.parse_args(argv)

    work = Path(args.work)
    seg_path = Path(args.segments) if args.segments else work / "segments.jsonl"
    gl_path = Path(args.glossary) if args.glossary else work / "glossary.locked.json"
    out_dir = ensure_dir(Path(args.out_dir) if args.out_dir else work / "batches")
    translations_dir = ensure_dir(work / "translations")

    segments, _ = load_segments(seg_path)
    by_id = {s["id"]: s for s in segments}
    all_ids = [s["id"] for s in segments]
    glossary = load_locked_glossary(gl_path)
    entries = glossary.get("entries", [])

    translatable = [s for s in segments if s.get("translatable", True)]
    allowed_ids = [s["id"] for s in translatable]
    wanted = parse_ids(args.ids, all_ids)
    selected = [by_id[i] for i in wanted if i in set(allowed_ids)]
    skipped_nontranslatable = [i for i in wanted if i not in set(allowed_ids)]
    if not selected:
        print("ERROR: no translatable segments selected", file=sys.stderr)
        return 1

    total_words = sum(max(1, s["word_count"]) for s in selected)
    est_batches = math.ceil(total_words / max(1, args.max_words))
    used_max_words = args.max_words
    if est_batches > args.max_batches:
        used_max_words = math.ceil(total_words / args.max_batches) + 1
    batches = pack_batches(selected, used_max_words, args.max_batches)

    # global term frequency for core glossary
    per_seg_hits = segment_hits(segments, glossary) if entries else {}
    term_freq = Counter()
    for hits in per_seg_hits.values():
        for h in hits:
            term_freq[h["source_term"]] += h["count"]
    core_terms = [t for t, _ in term_freq.most_common(15)]

    index = {
        "glossary_version": glossary.get("version", ""),
        "glossary_entries": len(entries),
        "target_lang": args.target_lang,
        "max_words_per_batch": used_max_words,
        "requested_max_words": args.max_words,
        "max_batches": args.max_batches,
        "total_words": total_words,
        "batch_count": len(batches),
        "skipped_non_translatable": skipped_nontranslatable,
        "batches": [],
    }
    summary_lines = [
        "# Translation plan\n",
        f"- segments selected: {len(selected)} / translatable {len(translatable)}",
        f"- words to translate: {total_words}",
        f"- batches: {len(batches)} (max words per batch = {used_max_words})",
        f"- glossary: version {glossary.get('version','')} with {len(entries)} entries",
        f"- write each batch output to: `{translations_dir}/part_XXX.jsonl`\n",
        "| batch | segments | ids | words | output file |",
        "|---|---|---|---|---|",
    ]
    prev_tail = ""
    prev_loc = ""
    prev_section = ""
    for bi, batch in enumerate(batches, 1):
        ids = [s["id"] for s in batch]
        words = sum(max(1, s["word_count"]) for s in batch)
        parts = [f"part_{bi:03d}.jsonl", f"batch_{bi:03d}.jsonl", f"{bi:03d}.jsonl"]
        part_path = str((translations_dir / f"part_{bi:03d}.jsonl").resolve())
        # glossary subset for this batch
        if len(entries) <= args.full_glossary_limit:
            gl_rows = entries
        else:
            hit_terms = set()
            for s in batch:
                for h in per_seg_hits.get(s["id"], []):
                    hit_terms.add(h["source_term"])
            picked = [e for e in entries if e["source_term"] in hit_terms or e["source_term"] in core_terms]
            if not picked:
                picked = entries[: args.full_glossary_limit]
            gl_rows = picked
        ctx = {
            "previous_source": prev_tail,
            "previous_locator": prev_loc,
            "previous_section": prev_section,
        }
        packet = render_packet(bi, len(batches), batch, ctx, gl_rows, args.target_lang, part_path, str(work.resolve()))
        fname = out_dir / f"batch_{bi:03d}.md"
        write_text(fname, packet)
        index["batches"].append({
            "batch": bi,
            "ids": ids,
            "words": words,
            "packet": str(fname.resolve()),
            "output_candidates": [str((translations_dir / p).resolve()) for p in parts],
            "glossary_rows": len(gl_rows),
            "first_locator": batch[0]["locator"],
            "last_locator": batch[-1]["locator"],
        })
        summary_lines.append(
            f"| {bi:03d} | {len(batch)} | {ids[0]}\u2013{ids[-1]} ({len(ids)}) | {words} | `part_{bi:03d}.jsonl` |"
        )
        last = batch[-1]
        prev_tail = shorten(normalize_ws(last["source"]), 360)
        prev_loc = last["locator"]
        prev_section = last["section"]

    write_json(out_dir / "batch_index.json", index)
    summary_lines.append("")
    summary_lines.append("Next: for each batch read `batch_XXX.md` and save the JSONL to `work/translations/part_XXX.jsonl`.")
    summary_lines.append("If the total cannot fit the budget, translate in priority order: title/abstract/captions/conclusions first, then remaining paragraphs; mark untranslated IDs in result.json uncertainty.")
    write_text(out_dir / "plan_summary.md", "\n".join(summary_lines) + "\n")
    print(f"planned batches={len(batches)} segments={len(selected)} words={total_words} max_words_per_batch={used_max_words} glossary_entries={len(entries)}")
    print(f"first packet: {out_dir / 'batch_001.md'}")
    for b in index["batches"]:
        print(f"  batch {b['batch']:03d}: {len(b['ids'])} segs, {b['words']} words, ids {b['ids'][0]}..{b['ids'][-1]} -> {Path(b['output_candidates'][0]).name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
