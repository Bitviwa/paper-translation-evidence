#!/usr/bin/env python3
"""Render bilingual deliverables from segments + translations + QA data.

Usage:
    python3 render.py --work work --out-dir work/output [--case /input/case.json]

Outputs:
    bilingual.md    paragraph-aligned bilingual document (stable IDs + locators + notes)
    bilingual.tsv   spreadsheet-friendly alignment table
    bilingual.html  self-contained side-by-side viewer (filter: all / flagged / uncertain, search, print)
    glossary_final.csv  locked glossary with usage statistics
"""
from __future__ import annotations

import argparse
import csv
import html
import re
import sys
from pathlib import Path
from string import Template

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pipeline_lib import (  # noqa: E402
    SKILL_SLUG,
    SKILL_VERSION,
    ensure_dir,
    find_case_id,
    guess_languages,
    language_name,
    load_segments,
    normalize_ws,
    read_json,
    read_jsonl,
    setup_stdio,
    write_text,
)
from glossary import check_translations, load_locked_glossary  # noqa: E402

PRESERVE_LABEL = {
    "equation": "公式原样保留（含编号）",
    "reference": "参考文献条目保留原文",
    "authors": "作者署名保留原文",
    "metadata": "出版/版式信息保留原文",
}


def preserve_label(seg):
    if "out_of_scope" in seg.get("flags", []):
        return "任务范围外（按 task.md 约束未翻译，保留原文）"
    return PRESERVE_LABEL.get(seg.get("type"), "保留原文")


def md_quote(text: str) -> str:
    lines = (text or "").split("\n")
    return "\n".join("> " + ln if ln.strip() else ">" for ln in lines)


def check_glossary_stats(segments, rec_map, gl_path):
    if not gl_path.exists():
        return None, None
    glossary = load_locked_glossary(gl_path)
    check = check_translations(segments, rec_map, glossary)
    return glossary, check


def write_glossary_csv(path, glossary, check):
    if not glossary:
        return
    stats = {t["source_term"]: t for t in (check["terms"] if check else [])}
    fields = ["source_term", "translation", "allowed_variants", "forbidden_variants",
              "case_sensitive", "match_plural", "occurrences", "segments_with_term",
              "compliant_segments", "consistency_rate", "sample_locators", "notes"]
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for e in glossary.get("entries", []):
            st = stats.get(e["source_term"], {})
            w.writerow({
                "source_term": e["source_term"], "translation": e["translation"],
                "allowed_variants": ";".join(e.get("allowed_variants") or []),
                "forbidden_variants": ";".join(e.get("forbidden_variants") or []),
                "case_sensitive": str(e.get("case_sensitive", "")).lower(),
                "match_plural": str(e.get("match_plural", "")).lower(),
                "occurrences": st.get("occurrences", 0),
                "segments_with_term": st.get("segments", 0),
                "compliant_segments": st.get("compliant", 0),
                "consistency_rate": st.get("consistency_rate", ""),
                "sample_locators": " | ".join(st.get("sample_locators", [])[:3]),
                "notes": e.get("notes", ""),
            })


HTML_TEMPLATE = Template("""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>$title</title>
<style>
:root{--bg:#f6f7f9;--card:#ffffff;--ink:#1c2430;--muted:#5b6778;--line:#dfe4ea;--accent:#1d5fd0;--warn:#b45309;--bad:#b42318;--ok:#15803d;}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.65 -apple-system,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;}
header{background:linear-gradient(135deg,#12263f,#1d5fd0);color:#fff;padding:26px 28px 20px;}
header h1{margin:0 0 6px;font-size:22px;line-height:1.35;font-weight:650}
header .meta{font-size:13px;opacity:.9}
.stats{display:flex;flex-wrap:wrap;gap:10px;padding:14px 28px;background:#fff;border-bottom:1px solid var(--line);position:sticky;top:0;z-index:5}
.stat{border:1px solid var(--line);border-radius:8px;padding:6px 10px;font-size:12.5px;color:var(--muted);background:#fbfcfe}
.stat b{color:var(--ink);font-size:14px;margin-left:4px}
.toolbar{display:flex;flex-wrap:wrap;gap:8px;padding:12px 28px;align-items:center}
.toolbar button{border:1px solid var(--line);background:#fff;padding:6px 12px;border-radius:999px;cursor:pointer;font-size:13px;color:var(--ink)}
.toolbar button.active{background:var(--accent);border-color:var(--accent);color:#fff}
.toolbar input{flex:1;min-width:200px;padding:7px 11px;border:1px solid var(--line);border-radius:8px;font-size:13px}
main{padding:4px 28px 48px;max-width:1200px;margin:0 auto}
.seg{background:var(--card);border:1px solid var(--line);border-radius:10px;margin:12px 0;padding:14px 16px;box-shadow:0 1px 2px rgba(16,24,40,.04)}
.seg.flagged{border-left:4px solid var(--warn)}
.seg.blocked{border-left:4px solid var(--bad)}
.seg.preserved{background:#fafbfc}
.seg-head{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-bottom:8px}
.sid{font-family:ui-monospace,Consolas,monospace;font-weight:700;color:var(--accent);font-size:13px}
.tag{font-size:11.5px;padding:1px 7px;border-radius:999px;background:#eef2f7;color:var(--muted);white-space:nowrap}
.tag.warn{background:#fef3c7;color:var(--warn)}
.tag.bad{background:#fee4e2;color:var(--bad)}
.tag.ok{background:#dcfce7;color:var(--ok)}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:14px}
@media(max-width:860px){.pair{grid-template-columns:1fr}}
.col .lbl{font-size:11.5px;letter-spacing:.04em;color:var(--muted);text-transform:uppercase;margin-bottom:3px}
.col .txt{white-space:pre-wrap;word-break:break-word}
.col.src .txt{color:#3b4758}
.col.tgt .txt{font-size:15.5px}
.notes{margin-top:9px;font-size:12.5px;color:var(--muted);border-top:1px dashed var(--line);padding-top:7px}
.notes b{color:var(--ink)}
.issues{margin-top:7px;font-size:12px;color:var(--warn)}
footer{color:var(--muted);font-size:12px;text-align:center;padding:0 20px 30px}
@media print{header{background:#fff;color:#000;border-bottom:2px solid #000}.stats,.toolbar{display:none}.seg{break-inside:avoid;box-shadow:none}body{background:#fff}}
</style>
</head>
<body>
<header>
  <h1>$title</h1>
  <div class="meta">$meta</div>
</header>
<div class="stats">$stats</div>
<div class="toolbar">
  <button class="active" data-filter="all">全部段落</button>
  <button data-filter="flagged">仅有核验提示</button>
  <button data-filter="content">仅可译段落</button>
  <button data-filter="preserved">仅保留原文</button>
  <input id="q" type="search" placeholder="搜索段号、页码、术语、原文或译文…">
</div>
<main id="list">
$cards
</main>
<footer>$footer</footer>
<script>
(function(){
  var buttons=document.querySelectorAll('.toolbar button');
  var q=document.getElementById('q');
  var segs=Array.prototype.slice.call(document.querySelectorAll('.seg'));
  var mode='all';
  function apply(){
    var term=(q.value||'').trim().toLowerCase();
    segs.forEach(function(el){
      var show=true;
      if(mode==='flagged') show=el.dataset.flagged==='1';
      if(mode==='content') show=el.dataset.content==='1';
      if(mode==='preserved') show=el.dataset.preserved==='1';
      if(show && term){ show=(el.dataset.search||'').toLowerCase().indexOf(term)>=0; }
      el.style.display=show?'':'none';
    });
  }
  buttons.forEach(function(b){b.addEventListener('click',function(){buttons.forEach(function(x){x.classList.remove('active')});b.classList.add('active');mode=b.dataset.filter;apply();});});
  q.addEventListener('input',apply);
})();
</script>
</body>
</html>
""")


def main(argv=None):
    setup_stdio()
    ap = argparse.ArgumentParser(description="Render bilingual Markdown / TSV / HTML deliverables.")
    ap.add_argument("--work", required=True)
    ap.add_argument("--out-dir", default="")
    ap.add_argument("--case", default="")
    ap.add_argument("--glossary", default="")
    ap.add_argument("--qa", default="")
    ap.add_argument("--source-lang", default="en")
    ap.add_argument("--target-lang", default="zh")
    ap.add_argument("--status", default="", help="Optional overall status label for the header")
    args = ap.parse_args(argv)

    work = Path(args.work)
    out_dir = ensure_dir(Path(args.out_dir) if args.out_dir else work / "output")
    segments, _ = load_segments(work / "segments.jsonl")
    translations, _ = read_jsonl(work / "translations.jsonl", tolerant=True) if (work / "translations.jsonl").exists() else ([], [])
    rec_map = {r["id"]: r for r in translations if isinstance(r, dict) and r.get("id")}
    gl_path = Path(args.glossary) if args.glossary else work / "glossary.locked.json"
    qa_path = Path(args.qa) if args.qa else work / "qa" / "qa_report.json"
    qa = read_json(qa_path) if qa_path.exists() else None
    seg_report = read_json(work / "segmentation_report.json") if (work / "segmentation_report.json").exists() else {}
    glossary, gl_check = check_glossary_stats(segments, rec_map, gl_path)

    case = read_json(args.case) if args.case and Path(args.case).exists() else {}
    case_id = find_case_id(case, "") if case else ""
    src_lang = args.source_lang
    tgt_lang = args.target_lang
    if case:
        s2, t2 = guess_languages(case, "")
        src_lang = s2 if src_lang == "en" else src_lang
        tgt_lang = t2 if args.target_lang == "zh" else args.target_lang

    # derive title
    title = ""
    for s in segments:
        if s["type"] == "title":
            title = normalize_ws(s["source"])
            break
    doc_title = title or seg_report.get("source", {}).get("file", "Bilingual translation")
    if len(doc_title) > 110:
        doc_title = doc_title[:108] + "…"

    req = [s for s in segments if s.get("translatable", True)]
    translated_n = sum(1 for s in req if rec_map.get(s["id"], {}).get("translation", "").strip())
    cov = (translated_n / len(req)) if req else 1.0
    gate_pass = qa["gate"]["pass"] if qa else None
    term_rate = None
    if gl_check:
        term_rate = gl_check["totals"]["consistency_rate"]
    uncertainty = []
    if (work / "qa" / "uncertainties.jsonl").exists():
        uncertainty, _ = read_jsonl(work / "qa" / "uncertainties.jsonl", tolerant=True)
    unc_ids = sorted({u.get("segment_id") for u in uncertainty if u.get("segment_id")})
    issue_by_seg = {}
    if qa:
        for i in qa.get("issues", []):
            if i.get("segment_id"):
                issue_by_seg.setdefault(i["segment_id"], []).append(i)

    # ---------------- Markdown ----------------
    md = []
    md.append(f"# 双语对照译文｜{doc_title}\n")
    md.append("| 项目 | 内容 |")
    md.append("|---|---|")
    if case_id:
        md.append(f"| 案例 ID | `{case_id}` |")
    md.append(f"| 源文件 | `{seg_report.get('source', {}).get('file', '')}`（抽取后端：{seg_report.get('source', {}).get('extractor', '')}，{seg_report.get('source', {}).get('page_count', '?')} 页） |")
    md.append(f"| 语言 | {language_name(src_lang)} → {language_name(tgt_lang)} |")
    md.append(f"| 段落 | 共 {len(segments)} 段：可译 {len(req)} 段，已译 {translated_n} 段（{cov:.0%}）；保留原文 {len(segments) - len(req)} 段（公式/参考文献/署名/出版信息） |")
    if glossary:
        rate_txt = f"{term_rate * 100:.1f}%" if term_rate is not None else "n/a"
        md.append(f"| 术语锁定 | 版本 `{glossary.get('version', '')}`，{len(glossary.get('entries', []))} 条；命中段-术语对一致率 {rate_txt} |")
    if qa:
        md.append(f"| 机器核验 | Gate {'PASS' if gate_pass else 'FAIL'}；blockers {qa['gate']['blocker_count']}，复核提示 {qa['gate']['review_flag_count']} |")
    if args.status:
        md.append(f"| 运行状态 | {args.status} |")
    md.append(f"| 生成工具 | {SKILL_SLUG} v{SKILL_VERSION} |")
    md.append("")
    md.append("> 约定：每段以稳定段号 `[Sxxx]` 与定位（页码 · 章节 · 段序）标识；译文中的 `〔…〕` 为显式存疑标注，对应 `uncertainties.json` 与 `result.json`。公式、参考文献、作者署名与出版信息按约定原样保留。\n")
    md.append("---\n")

    rows = []
    for seg in segments:
        sid = seg["id"]
        rec = rec_map.get(sid)
        tr = (rec or {}).get("translation", "").strip()
        notes = (rec or {}).get("notes", "").strip()
        uncs = (rec or {}).get("uncertainty", []) or []
        issues = issue_by_seg.get(sid, [])
        if not seg.get("translatable", True):
            status = "preserved"
        elif not tr:
            status = "missing"
        else:
            status = "translated"
        if status == "missing":
            md.append(f"### [{sid}] {seg['locator']} · {seg['type']}")
            md.append("")
            md.append("**原文**")
            md.append("")
            md.append(md_quote(seg["source"]))
            md.append("")
            md.append("**译文**")
            md.append("")
            md.append("> 〔未译：本段在 QA 报告中标记为 missing_translation〕")
            md.append("")
        else:
            md.append(f"### [{sid}] {seg['locator']} · {seg['type']}")
            md.append("")
            md.append(f"**原文（{language_name(src_lang)}）**")
            md.append("")
            md.append(md_quote(seg["source"]))
            md.append("")
            if status == "preserved":
                label = preserve_label(seg)
                md.append(f"**处理**：〔{label}〕")
                md.append("")
                out_text = seg["source"]
            else:
                md.append(f"**译文（{language_name(tgt_lang)}）**")
                md.append("")
                md.append(md_quote(tr))
                md.append("")
                out_text = tr
                src_sents = seg.get("sentences") or []
                tr_sents = (rec or {}).get("sentences") or []
                if len(src_sents) >= 2 and len(tr_sents) == len(src_sents):
                    md.append(f"**句级对齐（{len(src_sents)} 句）**")
                    md.append("")
                    md.append("| # | 原文句 | 译文句 |")
                    md.append("|---|---|---|")
                    for k, (a, b) in enumerate(zip(src_sents, tr_sents), 1):
                        md.append(f"| {k} | {a.replace('|', '/')} | {b.replace('|', '/')} |")
                    md.append("")
            if notes or uncs:
                parts = []
                if notes:
                    parts.append("译法依据/备注：" + notes)
                if uncs:
                    u_txt = "；".join(
                        (u.get("type", "note") + ": " + u.get("detail", "")) if isinstance(u, dict) else str(u)
                        for u in uncs
                    )
                    parts.append("存疑：" + u_txt)
                md.append(f"<sub>**{' ｜ '.join(parts)}**</sub>")
                md.append("")
        src_sents_r = seg.get("sentences") or []
        tr_sents_r = (rec or {}).get("sentences") or []
        if len(src_sents_r) >= 2:
            sent_align = f"{len(tr_sents_r)}/{len(src_sents_r)}" if tr_sents_r else "0/" + str(len(src_sents_r))
        else:
            sent_align = "single"
        rows.append([sid, seg["type"], seg.get("section", ""), seg.get("page_start", ""), seg.get("page_end", ""),
                     seg.get("locator", ""), "yes" if seg.get("translatable", True) else "no", status,
                     seg["source"], out_text, notes, "；".join(str(u) for u in uncs),
                     sent_align, " || ".join(tr_sents_r) if tr_sents_r else ""])
    write_text(out_dir / "bilingual.md", "\n".join(md) + "\n")

    # ---------------- TSV ----------------
    with open(out_dir / "bilingual.tsv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter="\t", quoting=csv.QUOTE_MINIMAL, lineterminator="\n")
        w.writerow(["id", "type", "section", "page_start", "page_end", "locator", "translatable", "status",
                    "source", "translation", "notes", "uncertainty", "sentence_alignment", "translated_sentences"])
        for r in rows:
            w.writerow([str(x).replace("\t", " ").replace("\n", " ") for x in r])

    # ---------------- glossary csv ----------------
    write_glossary_csv(out_dir / "glossary_final.csv", glossary, gl_check)

    # ---------------- HTML ----------------
    stats = [
        ("段落覆盖", f"{translated_n}/{len(req)}" + (f" · {cov:.0%}")),
    ]
    if gate_pass is not None:
        stats.append(("核验 Gate", "PASS" if gate_pass else "FAIL"))
    if term_rate is not None:
        stats.append(("术语一致率", f"{term_rate * 100:.1f}%"))
    if qa:
        stats.append(("待修问题", str(qa["gate"]["blocker_count"])))
        stats.append(("复核提示", str(qa["gate"]["review_flag_count"])))
        ms = qa.get("metrics", {})
        sa = ms.get("sentence_alignment", {})
        if sa.get("multi_sentence_segments"):
            stats.append(("句级对齐", f"{sa.get('aligned_segments', 0)}/{sa.get('multi_sentence_segments')}"))
    stats.append(("存疑标注", str(len(uncertainty))))
    stats_html = "".join(f'<span class="stat">{html.escape(k)}<b>{html.escape(v)}</b></span>' for k, v in stats)

    cards = []
    for seg in segments:
        sid = seg["id"]
        rec = rec_map.get(sid)
        tr = (rec or {}).get("translation", "").strip()
        notes = (rec or {}).get("notes", "").strip()
        is_tr = seg.get("translatable", True)
        if not is_tr:
            cls, status_tag, status_txt = "preserved", "preserve", ("范围外" if "out_of_scope" in seg.get("flags", []) else "保留原文")
            out_text = seg["source"]
            lbl = preserve_label(seg)
            notes_html = f'<div class="notes">{html.escape(lbl)}</div>'
        elif not tr:
            cls, status_tag, status_txt = "blocked", "bad", "未译"
            out_text = "〔未译：QA 标记 missing_translation〕"
            notes_html = '<div class="notes">本段缺失译文，见 result.json 的 status/uncertainty。</div>'
        else:
            cls, status_tag, status_txt = "", "ok", "已译"
            out_text = tr
            src_s = seg.get("sentences") or []
            tr_s = (rec or {}).get("sentences") or []
            if len(src_s) >= 2 and len(tr_s) == len(src_s):
                out_text = "\n".join(f"[{k}] {x}" for k, x in enumerate(tr_s, 1))
            parts = []
            if notes:
                parts.append("备注：" + notes)
            if rec and rec.get("revised"):
                parts.append("已修订")
            notes_html = f'<div class="notes">{html.escape(" ｜ ".join(parts))}</div>' if parts else ""
        issues = issue_by_seg.get(sid, [])
        if issues:
            has_blocker = any(i["severity"] in ("critical", "high") for i in issues)
            if has_blocker:
                cls = (cls + " blocked").strip()
            elif not cls:
                cls = "flagged"
            suffix = " · 有核验问题" if cls == "blocked" and not is_tr else ""
            status_tag = "bad" if has_blocker else "warn"
            status_txt = ("阻碍 " + str(len([i for i in issues if i["severity"] in ("critical", "high")]))) if has_blocker else f"提示 {len(issues)}"
        flags = " ".join(seg.get("flags", []))
        tags = [
            f'<span class="tag">{html.escape(seg["type"])}</span>',
            f'<span class="tag">{html.escape(seg.get("section", ""))}</span>',
            f'<span class="tag">{seg.get("word_count", 0)}w</span>',
            f'<span class="tag {status_tag}">{html.escape(status_txt)}</span>',
        ]
        if flags:
            tags.append(f'<span class="tag warn">{html.escape(flags)}</span>')
        issue_html = ""
        if issues and is_tr:
            msgs = "；".join(html.escape(i["message"]) for i in issues[:4])
            issue_html = f'<div class="issues">核验：{msgs}</div>'
        search_blob = " ".join([sid, seg.get("locator", ""), seg.get("section", ""), seg["source"], out_text, notes])
        pr = "1" if is_tr else "0"
        cards.append(
            f'<section class="seg {cls}" data-flagged="{1 if issues else 0}" data-content="{pr}" data-preserved="{0 if is_tr else 1}" data-search="{html.escape(search_blob)}">'
            f'<div class="seg-head"><span class="sid">[{sid}]</span>'
            f'<span class="tag">{html.escape(seg.get("locator", ""))}</span>{"".join(tags)}</div>'
            f'<div class="pair"><div class="col src"><div class="lbl">{html.escape(language_name(src_lang))} 原文</div><div class="txt">{html.escape(seg["source"])}</div></div>'
            f'<div class="col tgt"><div class="lbl">{html.escape(language_name(tgt_lang))} 译文</div><div class="txt">{html.escape(out_text)}</div></div></div>'
            f'{notes_html}{issue_html}</section>'
        )

    meta_parts = []
    if case_id:
        meta_parts.append(f"案例 {case_id}")
    meta_parts.append(f"{seg_report.get('source', {}).get('file', '')} · {seg_report.get('source', {}).get('page_count', '?')} 页")
    meta_parts.append(f"{language_name(src_lang)} → {language_name(tgt_lang)}")
    if glossary:
        meta_parts.append(f"术语表 {glossary.get('version', '')}（{len(glossary.get('entries', []))} 条）")
    meta_parts.append(f"{SKILL_SLUG} v{SKILL_VERSION}")
    html_doc = HTML_TEMPLATE.substitute(
        title=html.escape("双语对照译文｜" + doc_title),
        meta=html.escape(" · ".join(meta_parts)),
        stats=stats_html,
        cards="\n".join(cards),
        footer=html.escape("每段可用稳定段号回指原文；〔…〕为显式存疑标注。本页为纯文本自包含文件，可离线打开与打印。"),
    )
    write_text(out_dir / "bilingual.html", html_doc)
    print(f"rendered bilingual.md / bilingual.tsv / bilingual.html / glossary_final.csv -> {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
