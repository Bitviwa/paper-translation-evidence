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
    lines.append(f"# 翻译批次 {batch_no:03d} / {total_batches:03d} — 自包含任务包\n")
    lines.append(f"任务：将下列 {len(batch_segs)} 个段落从原文完整、准确地翻译为**{lang_label}**，并把结果写入 `{part_path}`（UTF-8，JSONL）。\n")

    lines.append("## 输出格式（必须严格遵守）\n")
    lines.append('- 每行一个 JSON 对象：`{"id":"S001","translation":"…","sentences":["第1句译文","第2句译文"],"notes":"…","uncertainty":[]}`（按下面段落顺序，每个 ID 恰好一次）。')
    lines.append("- 不要输出 Markdown 代码块、不要加解释文字、不要改写 ID；JSON 字符串内的引号/换行符必须正确转义。")
    lines.append("- **句级对齐（强制）**：任务包对多句段落给出了源句切分 `[1] [2] …`。此时必须输出 `sentences` 数组：长度与源句数完全一致、顺序一一对应，每项是对应源句的完整译文，不得合并、拆分或漏句；`translation` 为各句译文按序拼接后的整段译文。只有 1 句的段落可省略 `sentences`，仅给 `translation`；表格段不需要 `sentences`。")
    lines.append("- `notes`：**必填**，至少写 1 条本段译法依据（术语锁定、指代/否定/限定处理、保留的引用/公式/数字等），禁止留空。")
    lines.append('- `uncertainty`：列表，每项 `{"type":"term|formula|ambiguous|ocr|other","detail":"具体问题"}`；没有则为 `[]`。译不准/残缺处在译文中用 `〔译名待核: …〕` 或 `〔原文不清: …〕` 标出，不得含糊带过。\n')

    lines.append("## 翻译约束（品质与一致性）\n")
    lines.append("1. **完整翻译**：逐句对应，不漏句、不合并、不摘要、不改写、不自动补充原文没有的内容；保留原文的保留态度与语气（可能/可能会/提示/可能表明 ≠ 证明）。每个多句段的 `sentences` 必须与源句一一对应。")
    lines.append("2. **术语锁定**：下表中出现于本段的术语，译文必须**逐字**使用“锁定译名”，不得用同义替换词；禁用译名一律不得出现。未在表中的术语，同一术语在本段与后文保持一致，并在 `notes` 中说明候选译法。")
    lines.append("3. **数字与单位**：所有数值、百分比、范围、P 值、n、置信区间、±、单位、年份与版本号与原文完全一致（使用阿拉伯数字与原单位符号，不换算、不四舍五入）。")
    lines.append("4. **引用与交叉引用**：保留 `[12]`、`[1–3]`、`(Author et al., 2020)` 等文献标记原样；`Fig. 2`→`图 2`、`Table 1`→`表 1`、`Eq. (3)`→`式 (3)`、`Section 4.2`→`第 4.2 节`，编号不变。")
    lines.append("5. **公式保护**：行内公式（`$...$`、`\\(...\\)`、`\\[...\\]`、`\\begin{...}...\\end{...}`）原样拷贝，不翻译变量名、不改符号；公式编号如 `(1)` 保留。")
    lines.append("6. **标题/图表题注/表格**：标题、小节标题、图表题注与表头/单元格均完整翻译；表格保留行列结构、每行的 `|` 分隔与数值，不要把多行合并成一行（表格段不需要 `sentences` 数组）。")
    lines.append("7. **专有名词**：作者姓名、机构名、基因/蛋白/软件名保留原文；首次出现的缩写用“中文全称（English Full Name, ABBR）”，后续用锁定译名或缩写。")
    lines.append("8. **不浮夸**：保留否定、限定条件、因果/让步关系（not/only/except/unless/although/however/because/lead to 等）；不把相关性说成因果，不把相关说成证明。\n")

    lines.append("## 锁定术语表（必须执行）\n")
    if glossary_rows:
        lines.append("| 原文术语 | 锁定译名（必用） | 禁用译名 | 备注 |")
        lines.append("|---|---|---|---|")
        for e in glossary_rows:
            forb = "、".join(e.get("forbidden_variants") or []) or "—"
            note = (e.get("notes") or "").replace("|", "/")[:60] or "—"
            lines.append(f"| {e['source_term']} | {e['translation']} | {forb} | {note} |")
    else:
        lines.append("（本次任务未提供锁定术语表；请自行保持术语一致，并在 notes 中记录关键译名依据。）")
    lines.append("")
    if ctx.get("previous_source"):
        lines.append("## 上文锚点（只供衔接参考，不得重复翻译）\n")
        lines.append(f"- 上一段（{ctx.get('previous_locator', '')}）末尾：{ctx['previous_source']}")
        if ctx.get("previous_section"):
            lines.append(f"- 当前章节：{ctx['previous_section']}")
        lines.append("")

    lines.append("## 待翻译段落\n")
    hits_compiled = compile_glossary(glossary_rows) if glossary_rows else []
    for seg in batch_segs:
        tag = "可翻译" if seg.get("translatable", True) else "保留原文"
        flags = ("；flags: " + ", ".join(seg.get("flags", []))) if seg.get("flags") else ""
        sents = seg.get("sentences") or []
        extra = f" | {len(sents)}句" if len(sents) >= 2 else ""
        lines.append(f"### {seg['id']} | {seg['locator']} | {seg['type']} | {seg['word_count']}w{extra} | {tag}{flags}")
        hits = find_hits_in_text(seg["source"], hits_compiled) if hits_compiled else []
        if hits:
            hit_str = "；".join(f"{h['source_term']} → {h['translation']}×{h['count']}" for h in hits)
            lines.append(f"本段命中锁定术语：{hit_str}")
        lines.append("")
        if seg.get("type") == "table":
            lines.append("表格块（保留每行 `|` 结构与数值，翻译表头与文字单元格）：")
            lines.append("")
            lines.append("```text")
            lines.append(seg["source"])
            lines.append("```")
        elif len(sents) >= 2:
            lines.append(f"源句切分（共 {len(sents)} 句；请输出长度为 {len(sents)} 的 `sentences` 数组，逐句对应）：")
            lines.append("")
            for k, sent in enumerate(sents, 1):
                lines.append(f"[{k}] {sent}")
        else:
            lines.append("> " + seg["source"].replace("\n", " "))
        lines.append("")
    lines.append("---\n")
    lines.append(f"现在请翻译以上 {len(batch_segs)} 个段落，并将 JSONL 写入：`{part_path}`。写完后自检：每个 ID 都有非空译文、多句段的 sentences 长度等于源句数、notes 非空、JSON 可解析、未遗漏数字/引用/公式。")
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
    ap.add_argument("--request-budget", type=int, default=64, help="Total model-request budget per case; planning keeps ~2 requests/batch + overhead inside it")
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
    # Each batch needs ~2 requests (read packet + write JSONL); keep ~12 requests for prepare/glossary/verify/fixes.
    safe_batches = max(4, (max(8, args.request_budget) - 12) // 2)
    effective_max_batches = min(args.max_batches, safe_batches)
    est_batches = math.ceil(total_words / max(1, args.max_words))
    used_max_words = args.max_words
    if est_batches > effective_max_batches:
        used_max_words = math.ceil(total_words / effective_max_batches) + 1
    batches = pack_batches(selected, used_max_words, effective_max_batches)
    if len(batches) > effective_max_batches:
        print(f"WARNING: only {effective_max_batches} batches fit the request budget; shorten scope or raise --max-words")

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
        "effective_max_batches": effective_max_batches,
        "request_budget": args.request_budget,
        "estimated_requests": len(batches) * 2 + 10,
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
