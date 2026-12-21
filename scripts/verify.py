#!/usr/bin/env python3
"""Machine verification of translations against source segments and locked glossary.

Usage:
    python3 verify.py --work work [--segments ...] [--translations ...] [--glossary ...] [--out-dir work/qa]

Outputs under work/qa/:
    qa_report.json     full metrics + issues
    qa_summary.md      human/agent-readable gate status, metric table, blockers, review flags
    fix_queue.jsonl    per-segment prioritized fix list (id, locator, current translation, hints)
    uncertainties.jsonl collected translator-declared + inline-marked uncertainties

Gate: PASS when coverage == 100% and there are no critical/high issues.
Medium/low issues are heuristic review prompts and do not block, but should be
resolved or explained in result.json when time allows.
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pipeline_lib import (  # noqa: E402
    CJK_RE,
    ensure_dir,
    excerpt,
    load_segments,
    normalize_math_span,
    normalize_ws,
    read_json,
    read_jsonl,
    setup_stdio,
    shorten,
    split_sentences,
    word_count,
    write_json,
    write_jsonl,
    write_text,
)
from glossary import check_translations, load_locked_glossary  # noqa: E402

SKILL_DIR = Path(__file__).resolve().parent.parent
DEFAULT_LEXICON = SKILL_DIR / "assets" / "cue_lexicon.json"

MATH_MASTER = re.compile(
    r"\$\$(?P<dd>.+?)\$\$"
    r"|\\\[(?P<br>.+?)\\\]"
    r"|\\\((?P<pr>.+?)\\\)"
    r"|\\begin\{(?P<env>[A-Za-z*]+)\}(?P<envbody>.+?)\\end\{(?P=env)\}"
    r"|(?<!\$)\$(?P<sis>[^$\n]{1,300}?)\$(?!\$)",
    re.S,
)
URL_RE = re.compile(r"(?:https?://|www\.)\S+|doi:\s*\S+|10\.\d{4,9}/\S+", re.I)
EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
CITE_BRACKET_RE = re.compile(r"\[(\d{1,3}(?:\s*[,\u2013\u2014\-]\s*\d{1,3})*)\]")
PAREN_GROUP_RE = re.compile(r"[\(\uff08]([^()\uff08\uff09]{1,140})[\)\uff09]")
YEAR_RE = re.compile(r"\b((?:19|20)\d{2})([a-z]?)\b")

CROSSREF_RE = re.compile(
    r"(?i)(?:\bfig(?:ure)?s?\.?|\bfigs\.)\s*([S]?\d+[A-Za-z]?)(?:\s*[\u2013\-]\s*([S]?\d+[A-Za-z]?))?"
    r"|\btable\s*([S]?\d+[A-Za-z]?)(?:\s*[\u2013\-]\s*([S]?\d+[A-Za-z]?))?"
    r"|\btab\.\s*([S]?\d+[A-Za-z]?)"
    r"|\beqs?\.?\s*\(?(\d+[a-z]?)\)?"
    r"|\bequations?\s*\(?(\d+[a-z]?)\)?"
    r"|\bsections?\s*(\d+(?:\.\d+)*)"
    r"|^\s*\u00a7\s*(\d+(?:\.\d+)*)"
    r"|\bappendix\s*([A-Z]?\d*)"
    r"|\u56fe\s*([S]?\d+[A-Za-z]?)(?:\s*[\u2013\-~\uff5e\u81f3]\s*([S]?\d+[A-Za-z]?))?"
    r"|(?<![\u4ee3\u53d1\u5217])[\u8868]\s*([S]?\d+[A-Za-z]?)(?:\s*[\u2013\-~\uff5e\u81f3]\s*([S]?\d+[A-Za-z]?))?"
    r"|(?<![\u65b9\u6a21\u683c\u5f0f])[\u5f0f]\s*[\(\uff08]?\s*(\d+[a-z]?)\s*[\)\uff09]?"
    r"|\u7b2c\s*(\d+(?:\.\d+)*)\s*\u8282"
    r"|\u9644\u5f55\s*([A-Z]?\d*)",
    re.M,
)
ENGLISH_FUNC = {
    "the", "of", "and", "to", "in", "is", "are", "was", "were", "that", "which",
    "with", "for", "by", "on", "as", "from", "this", "these", "we", "our", "it",
    "its", "be", "been", "has", "have", "had", "not", "but", "or", "an", "at",
    "can", "may", "will", "would", "should", "than", "then", "also", "such",
    "using", "used", "between", "both", "each", "other", "more", "most",
    "however", "therefore", "thus", "their", "they", "these", "those", "into",
}


# ---------------------------------------------------------------------------
# Extraction helpers
# ---------------------------------------------------------------------------

def math_spans(text: str):
    """Return (normalized_spans:list[str], ranges:list[(start,end)]) in original text."""
    spans = []
    ranges = []
    for m in MATH_MASTER.finditer(text or ""):
        g = m.groupdict()
        if g.get("dd") is not None:
            inner = "$$" + g["dd"] + "$$"
        elif g.get("br") is not None:
            inner = g["br"]
        elif g.get("pr") is not None:
            inner = g["pr"]
        elif g.get("envbody") is not None:
            inner = "\\begin{%s}%s\\end{%s}" % (g["env"], g["envbody"], g["env"])
        else:
            inner = g.get("sis") or ""
        if g.get("dd") is not None:
            norm = "$$" + normalize_math_span(g["dd"]) + "$$"
        elif g.get("envbody") is not None:
            norm = "\\begin{%s}%s\\end{%s}" % (g["env"], normalize_math_span(g["envbody"]), g["env"])
        else:
            norm = normalize_math_span(inner)
        spans.append(norm)
        ranges.append((m.start(), m.end()))
    return spans, ranges


def strip_ranges(text: str, ranges):
    if not ranges:
        return text
    out = []
    last = 0
    for a, b in ranges:
        out.append(text[last:a])
        out.append(" ")
        last = b
    out.append(text[last:])
    return "".join(out)


def strip_math(text: str) -> str:
    _, ranges = math_spans(text or "")
    return strip_ranges(text or "", ranges)


def strip_protected_plain(text: str) -> str:
    """Remove math, URLs/emails/DOIs, numeric citation brackets, cross-reference spans."""
    t = strip_math(text or "")
    t = URL_RE.sub(" ", t)
    t = EMAIL_RE.sub(" ", t)
    t = CITE_BRACKET_RE.sub(" ", t)
    t = CROSSREF_RE.sub(" ", t)
    return t


def extract_numbers(text: str):
    t = strip_protected_plain(text or "")
    t = re.sub(r"\s+%", "%", t)
    t = re.sub(r"(?<=\d)\s+(?=[\u2013\u2014\-]\s*\d)", "", t)
    raw = re.findall(r"(?<![A-Za-z_])\d+(?:[.,]\d+)*(?:[eE][+-]?\d+)?%?", t)
    out = []
    for tok in raw:
        if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?%?", tok):
            tok = tok.replace(",", "")
        out.append(tok)
    return out


def extract_citations(text: str):
    t = strip_math(text or "")
    tokens = []
    for m in CITE_BRACKET_RE.finditer(t):
        inner = m.group(1)
        for part in re.split(r"\s*,\s*", inner):
            rng = re.split(r"\s*[\u2013\u2014\-]\s*", part)
            if len(rng) == 2 and rng[0].isdigit() and rng[1].isdigit():
                a, b = int(rng[0]), int(rng[1])
                if 0 <= a <= b and b - a <= 40:
                    tokens.extend(f"cite:{n}" for n in range(a, b + 1))
            elif part.strip().isdigit():
                tokens.append(f"cite:{int(part)}")
    # author-year citations inside parentheses
    for m in PAREN_GROUP_RE.finditer(t):
        inner = m.group(1)
        if not YEAR_RE.search(inner):
            continue
        # require some non-year content or pure year next to text (both sides kept as year tokens)
        for ym in YEAR_RE.finditer(inner):
            tokens.append(f"citey:{ym.group(1)}{ym.group(2)}")
    # narrative "Smith et al. (2020)" is covered by parentheses above
    return tokens


def _norm_ref_part(a, b):
    a = (a or "").upper()
    b = (b or "").upper()
    if b:
        return f"{a}-{b}"
    return a


def extract_crossrefs(text: str):
    t = strip_math(text or "")
    tokens = []
    for m in CROSSREF_RE.finditer(t):
        g = m.groups()
        # group order: fig(1,2), table(3,4), tab.(5), eq(6), equation(7), section(8), §(9), appendix(10),
        #             图(11,12), 表(13,14), 式(15), 第..节(16), 附录(17)
        if g[0]:
            tokens.append("fig:" + _norm_ref_part(g[0], g[1]))
        elif g[2]:
            tokens.append("tab:" + _norm_ref_part(g[2], g[3]))
        elif g[4]:
            tokens.append("tab:" + _norm_ref_part(g[4], None))
        elif g[5]:
            tokens.append("eq:" + g[5].lower())
        elif g[6]:
            tokens.append("eq:" + g[6].lower())
        elif g[7]:
            tokens.append("sec:" + g[7])
        elif g[8]:
            tokens.append("sec:" + g[8])
        elif g[9] is not None and m.group(0).strip().lower().startswith("appendix"):
            tokens.append("app:" + g[9].upper())
        elif g[10]:
            tokens.append("fig:" + _norm_ref_part(g[10], g[11]))
        elif g[12]:
            tokens.append("tab:" + _norm_ref_part(g[12], g[13]))
        elif g[14]:
            tokens.append("eq:" + g[14].lower())
        elif g[15]:
            tokens.append("sec:" + g[15])
        elif g[16] is not None and m.group(0).strip().startswith("\u9644\u5f55"):
            tokens.append("app:" + g[16].upper())
    return tokens


def build_cue_patterns(lexicon):
    compiled = {}
    for group, spec in lexicon.items():
        pats = []
        for cue in spec.get("source", []):
            c = cue.strip()
            if not c:
                continue
            if " " in c or "-" in c or "..." in c:
                body = r"\s+".join(re.escape(p) for p in c.split())
                if "..." in c:
                    body = body.replace(r"\.\.\.", r".{0,40}?")
                pats.append(re.compile(r"(?<![A-Za-z])" + body + r"(?![A-Za-z])", re.I))
            else:
                pats.append(re.compile(r"(?<![A-Za-z])" + re.escape(c) + r"(?![A-Za-z])", re.I))
        compiled[group] = {
            "label": spec.get("label", group),
            "patterns": pats,
            "target": spec.get("target", []),
        }
    return compiled


def has_target_cue(text: str, targets) -> bool:
    return any(t in (text or "") for t in targets)


def cue_groups_in_source(text, compiled):
    groups = []
    for group, spec in compiled.items():
        for pat in spec["patterns"]:
            if pat.search(text or ""):
                groups.append(group)
                break
    return groups


def extract_untranslated_flags(text: str, glossary_entries=None):
    """Count English function words outside protected spans (target-language-independent)."""
    t = strip_protected_plain(text or "")
    # drop parenthetical author-year citations / glosses (they legitimately keep Latin names)
    t = PAREN_GROUP_RE.sub(" ", t)
    # remove acronyms and latin tokens that are likely proper nouns/model names? keep word counting simple
    t = re.sub(r"\b[A-Z]{2,}[A-Za-z0-9\-]*\b", " ", t)
    words = re.findall(r"[A-Za-z]+(?:'[A-Za-z]+)?", t)
    if not words:
        return 0, 0, 0.0
    func = [w for w in words if w.lower() in ENGLISH_FUNC]
    return len(func), len(words), len(func) / len(words)


def uncertain_markers(text: str):
    return re.findall(r"\u3014[^\u3015]{1,100}\u3015", text or "")


# ---------------------------------------------------------------------------
# Main verification
# ---------------------------------------------------------------------------

def main(argv=None):
    setup_stdio()
    ap = argparse.ArgumentParser(description="Verify translations against source segments and locked glossary.")
    ap.add_argument("--work", default="", help="Work dir (uses segments.jsonl / translations.jsonl / glossary.locked.json)")
    ap.add_argument("--segments", default="")
    ap.add_argument("--translations", default="")
    ap.add_argument("--glossary", default="")
    ap.add_argument("--out-dir", default="")
    ap.add_argument("--source-lang", default="en")
    ap.add_argument("--target-lang", default="zh")
    ap.add_argument("--lexicon", default=str(DEFAULT_LEXICON))
    ap.add_argument("--max-summary-rows", type=int, default=50)
    ap.add_argument("--disable-checks", default="", help="Comma-separated check families to skip (ablation): numbers,citations,crossrefs,formulas,cues,sentence,notes,terms,untranslated,length")
    args = ap.parse_args(argv)
    disabled = {x.strip().lower() for x in (args.disable_checks or "").split(",") if x.strip()}
    def _on(name):
        return name not in disabled

    work = Path(args.work) if args.work else Path(".")
    seg_path = Path(args.segments) if args.segments else work / "segments.jsonl"
    tr_path = Path(args.translations) if args.translations else work / "translations.jsonl"
    gl_path = Path(args.glossary) if args.glossary else work / "glossary.locked.json"
    out_dir = ensure_dir(Path(args.out_dir) if args.out_dir else work / "qa")

    segments, seg_bad = load_segments(seg_path)
    seg_by_id = {s["id"]: s for s in segments}
    translations, tr_bad = read_jsonl(tr_path, tolerant=True) if tr_path.exists() else ([], [])
    rec_map = {}
    duplicate_ids = []
    for r in translations:
        if not isinstance(r, dict) or not r.get("id"):
            continue
        sid = r["id"]
        if sid in rec_map:
            duplicate_ids.append(sid)
        raw_sents = r.get("sentences")
        norm_sents = []
        if isinstance(raw_sents, (list, tuple)):
            norm_sents = [str(x).strip() if x is not None else "" for x in raw_sents]
        rec_map[sid] = {
            "translation": str(r.get("translation", "") or ""),
            "sentences": norm_sents,
            "notes": str(r.get("notes", "") or ""),
            "uncertainty": r.get("uncertainty") or [],
            "source_file": r.get("source_file", ""),
        }

    glossary = None
    gl_check = None
    if gl_path.exists():
        glossary = load_locked_glossary(gl_path)
        gl_check = check_translations(segments, rec_map, glossary)
    lexicon = read_json(args.lexicon) if Path(args.lexicon).exists() else {}
    cue_compiled = build_cue_patterns(lexicon)

    issues = []
    segment_issues = defaultdict(list)

    def add_issue(code, severity, seg, message, fix_hint="", evidence=None):
        iss = {
            "code": code,
            "severity": severity,
            "segment_id": seg["id"] if isinstance(seg, dict) else None,
            "locator": seg.get("locator") if isinstance(seg, dict) else None,
            "message": message,
            "fix_hint": fix_hint,
            "evidence": evidence or {},
        }
        issues.append(iss)
        if isinstance(seg, dict):
            segment_issues[seg["id"]].append(iss)

    translatable = [s for s in segments if s.get("translatable", True)]
    required_ids = [s["id"] for s in translatable]

    # ---------------- coverage & basic checks ----------------
    missing_ids = []
    empty_ids = []
    for seg in translatable:
        sid = seg["id"]
        rec = rec_map.get(sid)
        if rec is None or not rec["translation"].strip():
            if rec is None:
                missing_ids.append(sid)
            else:
                empty_ids.append(sid)
            add_issue(
                "missing_translation", "critical", seg,
                "缺少译文" if rec is None else "译文为空",
                "按批次说明补译本段，写入 work/translations/fix_001.jsonl（每行 {\"id\":\"%s\",\"translation\":\"...\"}），然后重跑 finalize" % sid,
                {"source_excerpt": excerpt(seg["source"], "", 80)},
            )

    unknown_ids = [i for i in rec_map if i not in seg_by_id]
    if unknown_ids:
        add_issue("unknown_segment_id", "low", None,
                  f"译文包含源分段中不存在的 ID: {', '.join(unknown_ids[:10])}",
                  "检查 ID 拼写；未知 ID 不会进入双语输出", {"ids": unknown_ids[:20]})
    if duplicate_ids:
        add_issue("duplicate_translation_id", "low", None,
                  f"translations.jsonl 中出现重复 ID（后者覆盖前者）: {', '.join(sorted(set(duplicate_ids))[:10])}",
                  "在 merge 报告中查看 overridden_records；确认修订意图即可", {"ids": sorted(set(duplicate_ids))[:20]})

    # ---------------- per-segment content checks ----------------
    number_stats = {"pairs_checked": 0, "pairs_failed": 0, "tokens_source": 0, "tokens_missing": 0}
    cite_stats = {"pairs_checked": 0, "pairs_failed": 0, "tokens_source": 0, "tokens_missing": 0}
    xref_stats = {"pairs_checked": 0, "pairs_failed": 0, "tokens_source": 0, "tokens_missing": 0}
    math_stats = {"pairs_checked": 0, "pairs_failed": 0, "spans_source": 0, "spans_missing": 0}
    sent_stats = {"multi_sentence_segments": 0, "with_sentence_array": 0, "aligned_segments": 0,
                  "mismatch_segments": 0, "omitted_sentences": 0, "notes_missing": 0, "notes_present": 0}
    cue_stats = {g: {"segments_with_cue": 0, "preserved": 0} for g in cue_compiled}
    untranslated_segments = []
    ratio_values = []
    ratio_low = []
    ratio_high = []
    duplicate_text_groups = []
    uncertainties = []
    marker_count = 0

    target_is_zh = args.target_lang.lower().startswith("zh")

    for seg in segments:
        sid = seg["id"]
        rec = rec_map.get(sid)
        tr = rec["translation"] if rec else ""
        src = seg.get("source", "")
        if rec is not None:
            for u in rec.get("uncertainty", []):
                if isinstance(u, dict) and (u.get("detail") or u.get("type")):
                    uncertainties.append({
                        "segment_id": sid,
                        "locator": seg["locator"],
                        "type": u.get("type", "other"),
                        "detail": u.get("detail", ""),
                        "source_excerpt": excerpt(src, "", 60),
                        "translation_excerpt": excerpt(tr, "", 60),
                        "origin": "translator_declared",
                    })
            for mk in uncertain_markers(tr):
                marker_count += 1
                uncertainties.append({
                    "segment_id": sid,
                    "locator": seg["locator"],
                    "type": "inline_marker",
                    "detail": mk,
                    "source_excerpt": excerpt(src, "", 60),
                    "translation_excerpt": excerpt(tr, mk, 50),
                    "origin": "inline_marker",
                })

        if seg["type"] == "equation" or not tr.strip():
            continue

        # --- numbers ---
        s_nums = extract_numbers(src) if _on("numbers") else []
        t_nums = extract_numbers(tr) if _on("numbers") else []
        if s_nums:
            number_stats["pairs_checked"] += 1
            number_stats["tokens_source"] += len(s_nums)
            sc, tc = Counter(s_nums), Counter(t_nums)
            missing_nums = list((sc - tc).elements())
            extra_nums = list((tc - sc).elements())
            if missing_nums:
                number_stats["pairs_failed"] += 1
                number_stats["tokens_missing"] += len(missing_nums)
                seg["_has_num_issue"] = True
                add_issue(
                    "number_missing", "high", seg,
                    f"译文中缺少原文数字/数值: {', '.join(dict.fromkeys(missing_nums))[:160]}",
                    "把缺失的数值按原文原样补回译文（不换算、不四舍五入，保留单位与 %）",
                    {"missing_numbers": list(dict.fromkeys(missing_nums))[:30],
                     "source_excerpt": excerpt(src, missing_nums[0], 60),
                     "translation_excerpt": excerpt(tr, "", 70)},
                )
            if extra_nums:
                add_issue(
                    "number_extra", "low", seg,
                    f"译文出现原文没有的数字: {', '.join(dict.fromkeys(extra_nums))[:120]}",
                    "确认这些数字是否有原文依据（如把英文数词转成阿拉伯数字可保留；否则删除）",
                    {"extra_numbers": list(dict.fromkeys(extra_nums))[:20]},
                )

        # --- citations ---
        s_cites = extract_citations(src) if _on("citations") else []
        t_cites = extract_citations(tr) if _on("citations") else []
        if s_cites:
            cite_stats["pairs_checked"] += 1
            cite_stats["tokens_source"] += len(s_cites)
            sc, tc = Counter(s_cites), Counter(t_cites)
            missing_cites = list((sc - tc).elements())
            if missing_cites:
                cite_stats["pairs_failed"] += 1
                cite_stats["tokens_missing"] += len(missing_cites)
                add_issue(
                    "citation_missing", "high", seg,
                    f"文献引用标记缺失/改变: {', '.join(dict.fromkeys(missing_cites))[:160]}",
                    "保留原文引用标记（如 [12]、[1–3]、(Author et al., 2020)）原样不动",
                    {"missing_citations": list(dict.fromkeys(missing_cites))[:20]},
                )

        # --- cross references ---
        s_x = extract_crossrefs(src) if _on("crossrefs") else []
        t_x = extract_crossrefs(tr) if _on("crossrefs") else []
        if s_x:
            xref_stats["pairs_checked"] += 1
            xref_stats["tokens_source"] += len(s_x)
            sc, tc = Counter(s_x), Counter(t_x)
            missing_x = list((sc - tc).elements())
            if missing_x:
                xref_stats["pairs_failed"] += 1
                xref_stats["tokens_missing"] += len(missing_x)
                add_issue(
                    "crossref_missing", "medium", seg,
                    f"图表/章节/公式交叉引用缺失或编号不一致: {', '.join(dict.fromkeys(missing_x))[:160]}",
                    "保留交叉引用编号：Fig. 2→图 2、Table 1→表 1、Eq. (3)→式 (3)、Section 4→第 4 节",
                    {"missing_crossrefs": list(dict.fromkeys(missing_x))[:20]},
                )

        # --- formulas ---
        s_math, _ = math_spans(src) if _on("formulas") else ([], [])
        t_math, _ = math_spans(tr) if _on("formulas") else ([], [])
        if s_math:
            math_stats["pairs_checked"] += 1
            math_stats["spans_source"] += len(s_math)
            sc, tc = Counter(s_math), Counter(t_math)
            missing_m = list((sc - tc).elements())
            if missing_m:
                math_stats["pairs_failed"] += 1
                math_stats["spans_missing"] += len(missing_m)
                add_issue(
                    "formula_missing_or_altered", "critical", seg,
                    f"行内公式缺失或被改写（应原样保留定界符与内容）: {', '.join(missing_m[:4])[:200]}",
                    "把原公式整段复制回译文；只翻译公式外文字，不改变量名/上下标/符号",
                    {"missing_formulas": missing_m[:6]},
                )

        # --- notes requirement (auditability) ---
        if rec is not None and _on("notes"):
            if rec.get("notes", "").strip():
                sent_stats["notes_present"] += 1
            else:
                sent_stats["notes_missing"] += 1
                add_issue(
                    "notes_missing", "low", seg,
                    "本段未填写 notes 译法依据（术语/指代/限定/保留项说明）",
                    "在译文记录补写 notes（至少 1 条：用到的锁定术语、处理的关键句式或保留的引用/公式/数字）；result.json 已自动附带基础依据",
                    {"locator": seg["locator"]},
                )

        # --- sentence-level alignment & omission check ---
        src_sents = seg.get("sentences") or []
        if _on("sentence") and len(src_sents) >= 2 and seg.get("type") not in ("equation", "table", "figure_label"):
            sent_stats["multi_sentence_segments"] += 1
            tr_sents = rec.get("sentences") or [] if rec else []
            aligned = False
            if tr_sents:
                sent_stats["with_sentence_array"] += 1
                if len(tr_sents) != len(src_sents):
                    sent_stats["mismatch_segments"] += 1
                    add_issue(
                        "sentence_alignment_mismatch", "high", seg,
                        f"句级对齐数量不一致：源文 {len(src_sents)} 句，译文 sentences {len(tr_sents)} 条",
                        "按任务包的源句切分修正 sentences：长度与顺序必须与源句一一对应，不得合并/拆分/漏句；整段 translation 为各句按序拼接",
                        {"source_sentence_count": len(src_sents), "translation_sentence_count": len(tr_sents),
                         "source_sentences": [excerpt(x, "", 90) for x in src_sents[:12]],
                         "translation_sentences": [excerpt(x, "", 90) for x in tr_sents[:12]]},
                    )
                else:
                    aligned = True
                    empty_idx = [i + 1 for i, x in enumerate(tr_sents) if not str(x).strip()]
                    if empty_idx:
                        sent_stats["omitted_sentences"] += len(empty_idx)
                        aligned = False
                        add_issue(
                            "sentence_missing", "critical", seg,
                            f"以下源句无对应译文（空句）: 第 {', '.join(map(str, empty_idx))} 句",
                            "补齐这些句子的译文，保持 sentences 索引与源句一致",
                            {"empty_sentence_indexes": empty_idx,
                             "source_sentences": {str(i): excerpt(src_sents[i - 1], "", 110) for i in empty_idx[:8]}},
                        )
                    else:
                        # a translated sentence that is simply a verbatim copy of the English source
                        def _sent_is_untranslated(x):
                            if not target_is_zh or not str(x).strip():
                                return False
                            cjk = len(CJK_RE.findall(x))
                            en_words = re.findall(r"[A-Za-z][A-Za-z'\-]*", strip_math(x))
                            if cjk <= 2 and len(en_words) >= 5:
                                return True
                            return extract_untranslated_flags(x)[2] >= 0.20 and len(x.split()) >= 6
                        copied = [i + 1 for i, (a, b) in enumerate(zip(src_sents, tr_sents)) if _sent_is_untranslated(b)]
                        if copied:
                            sent_stats["omitted_sentences"] += len(copied)
                            aligned = False
                            add_issue(
                                "sentence_untranslated", "high", seg,
                                f"第 {', '.join(map(str, copied))} 句译文疑似仍为英文原文（未翻译）",
                                "逐句翻译这些句子，不要保留英文原句",
                                {"sentence_indexes": copied,
                                 "translation_sentences": {str(i): excerpt(tr_sents[i - 1], "", 100) for i in copied[:6]}},
                            )
                if aligned:
                    sent_stats["aligned_segments"] += 1
            else:
                # no explicit array: heuristic review prompt only (do not block on Chinese punctuation style)
                zh_sents = split_sentences(tr, args.target_lang)
                if len(zh_sents) < len(src_sents) - 1:
                    add_issue(
                        "sentence_alignment_missing", "medium", seg,
                        f"源文 {len(src_sents)} 句，译文仅切出 {len(zh_sents)} 句且未提供 sentences 数组，可能合并/漏译句子",
                        "按任务包源句切分提供 sentences 数组（长度=源句数，逐句对应）",
                        {"source_sentence_count": len(src_sents), "zh_sentence_count": len(zh_sents),
                         "source_sentences": [excerpt(x, "", 90) for x in src_sents[:10]]},
                    )

        # --- cues: negation / hedging / causal / contrast / restriction ---
        src_groups = cue_groups_in_source(src, cue_compiled) if _on("cues") else []
        for group in src_groups:
            spec = cue_compiled[group]
            cue_stats[group]["segments_with_cue"] += 1
            if has_target_cue(tr, spec["target"]):
                cue_stats[group]["preserved"] += 1
            else:
                if group == "negation":
                    sev, code = "medium", "negation_unmarked"
                elif group in ("hedging", "causal"):
                    sev, code = "medium", f"{group}_unmarked"
                elif group == "contrast":
                    sev, code = "low", "contrast_unmarked"
                elif group == "strengthening":
                    sev, code = "low", "strengthening_unmarked"
                else:
                    sev, code = "low", "restriction_unmarked"
                cue_word = ""
                for pat in spec["patterns"]:
                    mm = pat.search(src)
                    if mm:
                        cue_word = mm.group(0)
                        break
                add_issue(
                    code, sev, seg,
                    f"原文有{spec['label']}线索「{cue_word}」，译文未检出对应中文标记，请人工确认语义是否保留",
                    f"核对原句{spec['label']}关系（如 not/only/may/although/because/at least），必要时补明译出",
                    {"source_excerpt": excerpt(src, cue_word, 60), "translation_excerpt": excerpt(tr, "", 70)},
                )

        # --- untranslated residue / length ratio ---
        if target_is_zh and _on("untranslated"):
            func_n, word_n, func_ratio = extract_untranslated_flags(tr)
            no_cjk = len(CJK_RE.findall(strip_math(tr))) == 0
            latin_tokens = re.findall(r"[A-Za-z][A-Za-z'\-]+", strip_math(tr))
            meaningful = [w for w in latin_tokens if not (w.isupper() and len(w) >= 2) and len(w) >= 3]
            if (func_n >= 4 and func_ratio >= 0.12) or (no_cjk and meaningful and len(normalize_ws(tr)) >= 6):
                untranslated_segments.append(sid)
                add_issue(
                    "likely_untranslated", "high", seg,
                    f"译文疑似未翻译/残留英文（无中文且含英文实词: {', '.join(meaningful[:4]) or '—'}；功能词 {func_n}/{word_n}）",
                    "检查本段是否只做了术语替换/保留原文；除专名、公式、引用外应译为中文",
                    {"translation_excerpt": excerpt(tr, "", 90)},
                )
            src_words = len(re.findall(r"[A-Za-z][A-Za-z\-']*", strip_math(src)))
            if src_words >= 25:
                cjk = len(CJK_RE.findall(tr))
                ratio = cjk / src_words
                ratio_values.append(ratio)
                if _on("length") and ratio < 0.72:
                    ratio_low.append((sid, round(ratio, 2)))
                    add_issue(
                        "length_ratio_low", "medium", seg,
                        f"译文长度偏短（中文字/英文词 = {ratio:.2f}，阈值 <0.72），可能漏译或过度压缩",
                        "对照原文逐句检查是否漏译从句、限定语或图注内容；不要摘要式翻译",
                        {"source_words": src_words, "target_cjk": cjk},
                    )
                elif _on("length") and ratio > 3.3:
                    ratio_high.append((sid, round(ratio, 2)))
                    add_issue(
                        "length_ratio_high", "low", seg,
                        f"译文长度偏长（中文字/英文词 = {ratio:.2f}，阈值 >3.3），可能加入解释或重复",
                        "删除原文没有的解释性内容；译注放入 notes 而非译文正文",
                        {"source_words": src_words, "target_cjk": cjk},
                    )

    # duplicate translation text across different segments
    seen_text = {}
    for seg in segments:
        rec = rec_map.get(seg["id"])
        if not rec:
            continue
        trn = normalize_ws(rec["translation"])
        if len(trn) < 40:
            continue
        if trn in seen_text and seen_text[trn] != seg["id"]:
            duplicate_text_groups.append([seen_text[trn], seg["id"]])
            add_issue("duplicate_translation_text", "medium", seg,
                      f"本段译文与 {seen_text[trn]} 完全相同（原文不同），疑似复制错位",
                      "核对两段原文并重新翻译本段", {"same_as": seen_text[trn]})
        else:
            seen_text[trn] = seg["id"]

    # glossary violations -> issues
    term_summary = {"entry_count": 0, "pairs": 0, "compliant": 0, "consistency_rate": None}
    if gl_check and _on("terms"):
        t = gl_check["totals"]
        term_summary = {
            "version": gl_check.get("glossary_version", ""),
            "entry_count": gl_check.get("entry_count", 0),
            "pairs": t["pairs"], "occurrences": t["occurrences"],
            "compliant": t["compliant"], "missing": t["missing"], "forbidden": t["forbidden"],
            "variant_used": t["variant_used"], "consistency_rate": t["consistency_rate"],
            "terms_with_issues": [x for x in gl_check["terms"] if x["segments"] and x["compliant"] < x["segments"]][:30],
            "sample_term_evidence": [x for x in gl_check["terms"] if x["segments"]][:40],
        }
        for v in gl_check["violations"]:
            seg = seg_by_id.get(v["segment_id"])
            if seg is None:
                continue
            sev = "high"
            code = "term_forbidden" if v["kind"] in ("forbidden", "mixed_forbidden") else "term_missing"
            if v["kind"] == "mixed_forbidden":
                code = "term_mixed_variant"
            add_issue(
                code, sev, seg,
                f"术语「{v['source_term']}」未按锁定译名「{v['expected_translation']}」翻译（{v['kind']}）",
                v["fix_hint"],
                {"source_term": v["source_term"], "expected": v["expected_translation"],
                 "violation_kind": v["kind"], "forbidden_hit": v.get("forbidden_hit", []),
                 "source_excerpt": v.get("source_excerpt", ""), "translation_excerpt": v.get("translation_excerpt", "")},
            )

    # ---------------- aggregate metrics ----------------
    def rate(num, den):
        return round(num / den, 4) if den else None

    severity_counts = Counter(i["severity"] for i in issues)
    blockers = [i for i in issues if i["severity"] in ("critical", "high")]
    review_flags = [i for i in issues if i["severity"] in ("medium", "low")]

    coverage_rate = rate(len(required_ids) - len(missing_ids) - len(empty_ids), len(required_ids)) if required_ids else 1.0
    numeric_retention = round(1 - (number_stats["tokens_missing"] / number_stats["tokens_source"]), 4) if number_stats["tokens_source"] else 1.0
    citation_retention = round(1 - (cite_stats["tokens_missing"] / cite_stats["tokens_source"]), 4) if cite_stats["tokens_source"] else 1.0
    xref_retention = round(1 - (xref_stats["tokens_missing"] / xref_stats["tokens_source"]), 4) if xref_stats["tokens_source"] else 1.0
    formula_retention = round(1 - (math_stats["spans_missing"] / math_stats["spans_source"]), 4) if math_stats["spans_source"] else 1.0
    cues_out = {}
    for g, st in cue_stats.items():
        cues_out[g] = {
            "label": cue_compiled[g]["label"],
            "segments_with_cue": st["segments_with_cue"],
            "preserved": st["preserved"],
            "retention_rate": rate(st["preserved"], st["segments_with_cue"]),
        }
    gate_pass = coverage_rate == 1.0 and len(blockers) == 0
    metrics = {
        "coverage": {
            "required": len(required_ids), "translated": len(required_ids) - len(missing_ids) - len(empty_ids),
            "missing_ids": missing_ids, "empty_ids": empty_ids, "rate": coverage_rate,
            "total_segments": len(segments),
        },
        "terminology": term_summary,
        "numbers": {**number_stats, "retention_rate": numeric_retention},
        "citations": {**cite_stats, "retention_rate": citation_retention},
        "crossrefs": {**xref_stats, "retention_rate": xref_retention},
        "formulas": {**math_stats, "retention_rate": formula_retention,
                     "equation_segments_preserved": sum(1 for s in segments if s["type"] == "equation")},
        "cues": cues_out,
        "untranslated": {"flagged_segments": untranslated_segments, "rate": rate(len(untranslated_segments), len(required_ids))},
        "length_ratio": {
            "segments_checked": len(ratio_values),
            "low": ratio_low, "high": ratio_high,
            "median_cjk_per_en_word": round(statistics.median(ratio_values), 3) if ratio_values else None,
        },
        "sentence_alignment": {
            **sent_stats,
            "alignment_rate": rate(sent_stats["aligned_segments"], sent_stats["multi_sentence_segments"]) if sent_stats["multi_sentence_segments"] else 1.0,
            "array_rate": rate(sent_stats["with_sentence_array"], sent_stats["multi_sentence_segments"]) if sent_stats["multi_sentence_segments"] else 1.0,
        },
        "notes_coverage": {
            "present": sent_stats["notes_present"],
            "missing": sent_stats["notes_missing"],
            "rate": rate(sent_stats["notes_present"], sent_stats["notes_present"] + sent_stats["notes_missing"]) if (sent_stats["notes_present"] + sent_stats["notes_missing"]) else 1.0,
        },
        "uncertainty": {"translator_declared": sum(1 for u in uncertainties if u["origin"] == "translator_declared"),
                        "inline_markers": marker_count},
    }
    gate = {
        "pass": gate_pass,
        "blocker_count": len(blockers),
        "blockers_by_code": dict(Counter(i["code"] for i in blockers)),
        "review_flag_count": len(review_flags),
        "review_by_code": dict(Counter(i["code"] for i in review_flags)),
        "severity_counts": dict(severity_counts),
        "rule": "PASS 需要：覆盖率=100% 且没有 critical/high 问题；medium/low 为人工复核提示，不阻塞但应尽量处理或在 result.json 说明。",
    }
    issues_sorted = sorted(issues, key=lambda x: ({"critical": 0, "high": 1, "medium": 2, "low": 3}.get(x["severity"], 9), x["segment_id"] or "~"))
    report = {
        "summary": {
            "segments_total": len(segments),
            "translatable_segments": len(required_ids),
            "translations_received": len(rec_map),
            "segments_flagged": len(segment_issues),
            "gate_passed": gate_pass,
        },
        "language": {"source": args.source_lang, "target": args.target_lang},
        "metrics": metrics,
        "gate": gate,
        "issues": issues_sorted,
        "glossary_check_violations": (gl_check["violations"] if gl_check else []),
    }
    write_json(out_dir / "qa_report.json", report)

    # fix queue
    fix_queue = []
    for sid, iss_list in segment_issues.items():
        seg = seg_by_id.get(sid, {})
        sevs = [i["severity"] for i in iss_list]
        priority = "P0" if ("critical" in sevs or "high" in sevs) else ("P1" if "medium" in sevs else "P2")
        rec = rec_map.get(sid, {})
        current_tr = rec.get("translation", "")
        # deterministic auto-patch preview for forbidden term variants (review before using)
        patch_preview = current_tr
        patch_notes = []
        for i in iss_list:
            if i["code"] in ("term_forbidden", "term_mixed_variant"):
                ev = i.get("evidence") or {}
                exp = ev.get("expected") or ""
                hits = ev.get("forbidden_hit") or []
                if isinstance(hits, str):
                    hits = [hits]
                for h in hits:
                    if exp and h and h in patch_preview and h != exp:
                        patch_preview = patch_preview.replace(h, exp)
                        patch_notes.append(f"{h}→{exp}")
        fq = {
            "priority": priority,
            "segment_id": sid,
            "locator": seg.get("locator", ""),
            "type": seg.get("type", ""),
            "issue_codes": sorted({i["code"] for i in iss_list}),
            "risk": "blocker" if priority == "P0" else ("review" if priority == "P1" else "low"),
            "hints": [i["fix_hint"] for i in iss_list][:4],
            "messages": [i["message"] for i in iss_list][:6],
            "source": seg.get("source", ""),
            "current_translation": current_tr,
        }
        if patch_notes and patch_preview != current_tr:
            fq["auto_patch_preview"] = {
                "translation": patch_preview,
                "replacements": sorted(set(patch_notes)),
                "applies_to": "term_forbidden / term_mixed_variant",
                "caveat": "仅做禁用译名→锁定译名的确定替换；仍需核对数字/引用/句子通顺并重跑 verify",
            }
        fix_queue.append(fq)
    fix_queue.sort(key=lambda x: ({"P0": 0, "P1": 1, "P2": 2}[x["priority"]], x["segment_id"]))
    write_jsonl(out_dir / "fix_queue.jsonl", fix_queue)
    write_jsonl(out_dir / "uncertainties.jsonl", uncertainties)

    # markdown summary
    lines = []
    lines.append("# 译文核验报告（QA summary）\n")
    lines.append(f"- Gate: **{'PASS' if gate_pass else 'FAIL'}** — blockers(critical/high) = {len(blockers)}, review flags(medium/low) = {len(review_flags)}")
    lines.append(f"- Segments: {len(required_ids)} translatable / {len(segments)} total; translated {metrics['coverage']['translated']}; coverage {coverage_rate:.1%}")
    if term_summary["consistency_rate"] is not None:
        lines.append(f"- Glossary: {term_summary['entry_count']} entries, consistency {term_summary['consistency_rate'] * 100:.1f}% ({term_summary['compliant']}/{term_summary['pairs']} segment-term pairs)")
    lines.append("")
    lines.append("## Metrics\n")
    lines.append("| 指标 | 结果 | 说明 |")
    lines.append("|---|---|---|")
    lines.append(f"| 段落覆盖 | {metrics['coverage']['translated']}/{metrics['coverage']['required']} ({coverage_rate:.1%}) | 缺失: {', '.join(missing_ids[:10]) or '无'} |")
    if term_summary["consistency_rate"] is not None:
        lines.append(f"| 术语一致率 | {term_summary['consistency_rate'] * 100:.1f}% | {term_summary['compliant']}/{term_summary['pairs']} 段-术语对；missing {term_summary['missing']}, forbidden {term_summary['forbidden']} |")
    lines.append(f"| 数字/单位保留 | {numeric_retention * 100:.1f}% | 缺失 {number_stats['tokens_missing']}/{number_stats['tokens_source']} 个数值 token |")
    lines.append(f"| 文献引用保留 | {citation_retention * 100:.1f}% | 缺失 {cite_stats['tokens_missing']}/{cite_stats['tokens_source']} 个引用 token |")
    lines.append(f"| 交叉引用保留 | {xref_retention * 100:.1f}% | 缺失 {xref_stats['tokens_missing']}/{xref_stats['tokens_source']} |")
    lines.append(f"| 公式保留 | {formula_retention * 100:.1f}% | 行内公式 {math_stats['spans_source']} 处，缺失 {math_stats['spans_missing']}；公式段 {metrics['formulas']['equation_segments_preserved']} 个原样保留 |")
    for g, st in cues_out.items():
        rr = "n/a" if st["retention_rate"] is None else f"{st['retention_rate'] * 100:.1f}%"
        lines.append(f"| {st['label']}线索保留 | {rr} | 含线索段 {st['segments_with_cue']}，检出 {st['preserved']}（启发式，仅复核提示） |")
    sa = metrics["sentence_alignment"]
    lines.append(f"| 句级对齐 | {sa['aligned_segments']}/{sa['multi_sentence_segments']} 多句段对齐 | 提供 sentences 数组 {sa['with_sentence_array']} 段；数量不一致 {sa['mismatch_segments']}；空句/漏句 {sa['omitted_sentences']} |")
    nc = metrics["notes_coverage"]
    lines.append(f"| 译法依据(notes) | {nc['present']}/{nc['present'] + nc['missing']} 段 | 缺失 {nc['missing']} 段；result.json 另含自动依据（术语/数字/引用/公式保留清单） |")
    lines.append(f"| 疑似未翻译段 | {len(untranslated_segments)} | {', '.join(untranslated_segments[:10]) or '无'} |")
    lines.append(f"| 长度比中位数 | {metrics['length_ratio']['median_cjk_per_en_word']} | 中文汉字/英文词；偏短 {len(ratio_low)} 段，偏长 {len(ratio_high)} 段 |")
    lines.append(f"| 存疑标注 | {metrics['uncertainty']['translator_declared']} 条译者声明 + {marker_count} 处行内标记 | 详见 uncertainties.jsonl |")
    lines.append("")

    lines.append("## Blockers（必须修复后再交付）\n")
    if blockers:
        lines.append("| # | 段号 | 定位 | 问题码 | 问题 | 修复建议 |")
        lines.append("|---|---|---|---|---|---|")
        for n, i in enumerate(blockers[: args.max_summary_rows], 1):
            msg = i["message"].replace("|", "/")[:110]
            hint = i["fix_hint"].replace("|", "/")[:90]
            lines.append(f"| {n} | {i['segment_id']} | {i['locator']} | `{i['code']}` | {msg} | {hint} |")
        if len(blockers) > args.max_summary_rows:
            lines.append(f"\n（其余 {len(blockers) - args.max_summary_rows} 条见 qa_report.json / fix_queue.jsonl）")
    else:
        lines.append("无。\n")

    lines.append("## Review flags（复核提示，不阻塞）\n")
    if review_flags:
        by_code = Counter(i["code"] for i in review_flags)
        lines.append("- 按类型: " + ", ".join(f"`{k}`×{v}" for k, v in by_code.most_common()))
        lines.append("")
        lines.append("| # | 段号 | 定位 | 问题码 | 问题（节选） |")
        lines.append("|---|---|---|---|---|")
        for n, i in enumerate(review_flags[: args.max_summary_rows], 1):
            msg = i["message"].replace("|", "/")[:120]
            lines.append(f"| {n} | {i['segment_id']} | {i['locator']} | `{i['code']}` | {msg} |")
        if len(review_flags) > args.max_summary_rows:
            lines.append(f"\n（其余 {len(review_flags) - args.max_summary_rows} 条见 qa_report.json）")
    else:
        lines.append("无。\n")

    if term_summary.get("terms_with_issues"):
        lines.append("\n## 术语偏离明细\n")
        lines.append("| 术语 | 锁定译名 | 合规/命中段 | 问题段 |")
        lines.append("|---|---|---|---|")
        for t in term_summary["terms_with_issues"][:20]:
            ids = ", ".join(v["segment_id"] for v in t["violations"][:8])
            lines.append(f"| {t['source_term']} | {t['translation']} | {t['compliant']}/{t['segments']} | {ids} |")
    lines.append("")
    lines.append("## 修复流程\n")
    lines.append("1. 打开 `fix_queue.jsonl`，按 `P0 → P1 → P2` 处理；仅重译问题段，把修订行写入 `work/translations/fix_001.jsonl`（同一 ID 覆盖旧译文），必要时在 `notes` 说明修改依据。")
    lines.append("2. 重跑 `python3 scripts/finalize.py --case /input/case.json --work /app/work --out /app/output`，直到 Gate PASS 或预算耗尽。")
    lines.append("3. 预算耗尽仍有 blocker：不得隐瞒，在 result.json 的 `status=partial`、`uncertainty` 与 `limitations` 中逐条列出未解决段号和原因。")
    write_text(out_dir / "qa_summary.md", "\n".join(lines) + "\n")

    print(f"QA gate={'PASS' if gate_pass else 'FAIL'} coverage={metrics['coverage']['translated']}/{metrics['coverage']['required']} blockers={len(blockers)} review_flags={len(review_flags)} issues={len(issues)}")
    print(f"metrics: numbers={numeric_retention:.3f} citations={citation_retention:.3f} xrefs={xref_retention:.3f} formulas={formula_retention:.3f} untranslated={len(untranslated_segments)} sentences_aligned={sent_stats['aligned_segments']}/{sent_stats['multi_sentence_segments']} notes={sent_stats['notes_present']}/{sent_stats['notes_present']+sent_stats['notes_missing']}" + (f" term_consistency={term_summary['consistency_rate']:.3f}" if term_summary.get("consistency_rate") is not None else ""))
    if blockers:
        codes = Counter(i["code"] for i in blockers)
        print("blockers by code:", ", ".join(f"{k}={v}" for k, v in codes.most_common()))
    print(f"report: {out_dir / 'qa_summary.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
