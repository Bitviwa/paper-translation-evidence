#!/usr/bin/env python3
"""Assemble /app/output/result.json from work artifacts and case metadata.

Usage:
    python3 build_result.py --case /input/case.json --work /app/work --out /app/output/result.json
                            [--status auto|success|partial|unable|refused] [--status-reason "..."]
                            [--extra work/result_extra.json]

The produced result.json always carries: case_id, status, status_reason,
language_pair, summary, outputs, counts, metrics, gate, evidence, uncertainty,
unreported_or_unavailable, limitations, human_takeover, change_log, files.
Case-specific output_contract fields can be supplied via --extra (top-level keys);
core safety fields are never overwritten by extras.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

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
    shorten,
    write_json,
    write_text,
)

CORE_KEYS = {
    "schema", "skill", "case_id", "status", "status_reason", "language_pair",
    "summary", "outputs", "counts", "metrics", "gate", "evidence", "uncertainty",
    "unreported_or_unavailable", "limitations", "human_takeover", "change_log", "files",
}
STATUS_ENUM = {"success", "partial", "unable", "refused"}


def _string_contract_fields(text: str):
    """Parse field names out of a prose/markdown/string output contract."""
    out = []
    if not text:
        return out
    raw_lines = [ln.strip() for ln in str(text).replace("\\n", "\n").split("\n") if ln.strip()]
    pieces = raw_lines if len(raw_lines) > 1 else [text]
    for ln in pieces:
        ln = ln.strip(" -\t*•·")
        # prefer backticked identifier or leading key before a colon/colon-like separator
        m = re.match(r"^`?([A-Za-z_][A-Za-z0-9_\-.]{1,40})`?\s*(?:[:：]|\s+[-—–]\s+|\s+\()", ln)
        if m:
            out.append(m.group(1))
            continue
        m = re.match(r"^`?([\u4e00-\u9fff][\u4e00-\u9fffA-Za-z0-9_]{1,20})`?\s*[:：]\s*(.+)$", ln)
        if m and not re.search(r"包含|需要|要求|如下|以下|输出|格式|说明", m.group(1)):
            out.append(m.group(1))
            continue
        for bt in re.findall(r"`([A-Za-z_][A-Za-z0-9_\-.]{1,40})`", ln):
            out.append(bt)
    if len(pieces) == 1:
        # comma /顿号 separated single line without newlines
        line = pieces[0]
        for part in re.split(r"[,，、;；]\s*", line):
            mm = re.match(r"^`?([A-Za-z_][A-Za-z0-9_\-.]{1,40})`?\s*$", part.strip())
            if mm:
                out.append(mm.group(1))
    return out


def _extract_candidates(obj):
    candidates = []
    if isinstance(obj, str):
        candidates = _string_contract_fields(obj)
    elif isinstance(obj, list):
        for x in obj:
            if isinstance(x, str):
                candidates.extend(_string_contract_fields(x) if (" " in x or "：" in x or ":" in x) else [x.strip()])
            elif isinstance(x, dict):
                picked = False
                for k in ("name", "field", "field_name", "fieldName", "key", "id", "字段", "字段名", "名称"):
                    if isinstance(x.get(k), str) and x[k].strip():
                        candidates.append(x[k].strip())
                        picked = True
                        break
                if not picked:
                    for k in ("required_fields", "required", "fields", "properties"):
                        if k in x:
                            candidates.extend(_extract_candidates(x[k]))
    elif isinstance(obj, dict):
        if isinstance(obj.get("required"), list):
            candidates.extend(_extract_candidates(obj["required"]))
        if isinstance(obj.get("properties"), dict):
            candidates.extend(list(obj["properties"].keys()))
        if isinstance(obj.get("fields"), (list, dict)):
            f = obj["fields"]
            candidates.extend(list(f.keys()) if isinstance(f, dict) else _extract_candidates(f))
        if isinstance(obj.get("required_fields"), (list, dict)):
            candidates.extend(_extract_candidates(obj["required_fields"]))
        if not candidates:
            skip = {"description", "notes", "note", "$schema", "type", "title", "instructions", "rules", "examples"}
            for k, v in obj.items():
                if k in skip or k.startswith("_"):
                    continue
                if isinstance(v, str) and (" " in v or "：" in v or "\n" in v) and k.lower() in ("text", "prompt", "instruction", "description", "spec"):
                    candidates.extend(_string_contract_fields(v))
                else:
                    candidates.append(k)
    return candidates


def collect_required_fields(case: dict):
    """Best-effort extraction of required output field names from common contract shapes.

    Handles: output_contract.required / properties / fields / dict-of-desc / list of names /
    list of {name|field|field_name|字段} / markdown or prose string / output_schema / nested.
    """
    found = []
    if not isinstance(case, dict):
        return found

    CONTRACT_KEYS = {
        "output_contract", "outputContract", "output_schema", "outputSchema",
        "required_outputs", "requiredOutputs", "output_spec", "outputSpec",
        "required_fields", "requiredFields", "result_contract", "resultContract",
        "contract", "expected_output", "expectedOutput", "output_format", "outputFormat",
    }

    contract_objs = []
    def walk(node, depth=0):
        if depth > 3:
            return
        if isinstance(node, dict):
            for k, v in node.items():
                if k in CONTRACT_KEYS and v not in (None, [], {}):
                    contract_objs.append(v)
                elif isinstance(v, (dict, list)) and k not in ("materials", "resources", "datasets"):
                    walk(v, depth + 1)
        elif isinstance(node, list):
            for x in node:
                if isinstance(x, (dict, list)):
                    walk(x, depth + 1)
    walk(case)
    for obj in contract_objs:
        for c in _extract_candidates(obj):
            c = str(c).strip().strip("`")
            if not c or len(c) > 60 or " " in c:
                continue
            if c.lower() in ("case_id", "status"):
                continue
            if c not in found:
                found.append(c)
    return found


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main(argv=None):
    setup_stdio()
    ap = argparse.ArgumentParser(description="Build result.json with evidence, uncertainty and change log.")
    ap.add_argument("--case", default="", help="case.json from the evaluation harness")
    ap.add_argument("--work", required=True)
    ap.add_argument("--out", required=True, help="Output result.json path (e.g. /app/output/result.json)")
    ap.add_argument("--status", default="auto")
    ap.add_argument("--status-reason", default="")
    ap.add_argument("--extra", default="", help="Optional JSON with case-specific contract fields")
    ap.add_argument("--source-lang", default="")
    ap.add_argument("--target-lang", default="")
    ap.add_argument("--output-dir", default="", help="Output directory for relative file listing (default: parent of --out)")
    ap.add_argument("--force-status", action="store_true", help="Do not downgrade an explicit 'success' when QA gate fails")
    args = ap.parse_args(argv)

    work = Path(args.work)
    out_path = Path(args.out)
    out_dir = ensure_dir(Path(args.output_dir) if args.output_dir else out_path.parent)

    case = {}
    if args.case and Path(args.case).exists():
        try:
            case = read_json(args.case)
        except Exception:
            try:
                case = json.loads(Path(args.case).read_text(encoding="utf-8-sig"))
            except Exception:
                case = {}
    case_id = find_case_id(case, work.resolve().parent.name or "unknown-case")
    src_lang, tgt_lang = guess_languages(case, "")
    if args.source_lang:
        src_lang = args.source_lang
    if args.target_lang:
        tgt_lang = args.target_lang

    seg_path = work / "segments.jsonl"
    segments = load_segments(seg_path)[0] if seg_path.exists() else []
    tr_path = work / "translations.jsonl"
    translations = read_jsonl(tr_path, tolerant=True)[0] if tr_path.exists() else []
    rec_map = {r["id"]: r for r in translations if isinstance(r, dict) and r.get("id")}
    seg_report = read_json(work / "segmentation_report.json") if (work / "segmentation_report.json").exists() else {}
    merge_report = read_json(work / "merge_report.json") if (work / "merge_report.json").exists() else {}
    qa = read_json(work / "qa" / "qa_report.json") if (work / "qa" / "qa_report.json").exists() else None
    gl_check = read_json(work / "glossary_check.json") if (work / "glossary_check.json").exists() else None
    gl_locked = None
    if (work / "glossary.locked.json").exists():
        gl_locked = read_json(work / "glossary.locked.json")
    uncertainties_in = read_jsonl(work / "qa" / "uncertainties.jsonl", tolerant=True)[0] if (work / "qa" / "uncertainties.jsonl").exists() else []
    user_changes = read_jsonl(work / "change_log.jsonl", tolerant=True)[0] if (work / "change_log.jsonl").exists() else []

    req = [s for s in segments if s.get("translatable", True)]
    translated = [s for s in req if rec_map.get(s["id"], {}).get("translation", "").strip()]
    missing_ids = [s["id"] for s in req if s["id"] not in {x["id"] for x in translated}]
    cov_rate = round(len(translated) / len(req), 4) if req else (1.0 if segments else 0.0)

    # ---------------- status ----------------
    auto_status = "success"
    reasons = []
    if not segments:
        auto_status = "unable"
        reasons.append("未能从输入材料中切分出任何文本段（可能为扫描件/无文字层或文件不可读）")
    elif not req:
        auto_status = "unable"
        reasons.append("未识别到可译段落")
    else:
        gate_pass = bool(qa and qa.get("gate", {}).get("pass"))
        blockers = qa.get("gate", {}).get("blocker_count", 0) if qa else None
        if gate_pass and cov_rate >= 1.0:
            reasons.append(f"全部 {len(req)} 个可译段落已翻译，术语/数字/引用/公式等机器核验通过（Gate PASS）")
        elif len(translated) > 0:
            auto_status = "partial"
            reasons.append(f"已译 {len(translated)}/{len(req)} 段；仍有 {blockers if blockers is not None else '未核验的'} 个阻碍项或缺失段未解决")
        else:
            auto_status = "unable"
            reasons.append("尚无任何可交付译文")

    requested = (args.status or "auto").lower()
    status = auto_status if requested == "auto" else requested
    if status not in STATUS_ENUM:
        print(f"ERROR: invalid --status {status}; choose from {sorted(STATUS_ENUM)} or auto", file=sys.stderr)
        return 1
    if requested == "success" and auto_status != "success" and not args.force_status:
        status = "partial"
        reasons.append(f"请求状态 success 已降级为 partial：{('；'.join(reasons)) or 'QA Gate 未通过'}")
    status_reason = args.status_reason.strip() or ("；".join(reasons) if reasons else "见 metrics 与 gate")

    # ---------------- metrics/gate ----------------
    metrics = qa.get("metrics", {}) if qa else {}
    gate = qa.get("gate", {}) if qa else {"pass": False, "blocker_count": None, "note": "QA 未运行"}
    term_rate = None
    if gl_check:
        term_rate = gl_check.get("totals", {}).get("consistency_rate")

    counts = {
        "segments_total": len(segments),
        "segments_translatable": len(req),
        "segments_translated": len(translated),
        "segments_preserved_verbatim": len(segments) - len(req),
        "segments_missing": len(missing_ids),
        "pages": seg_report.get("source", {}).get("page_count", 0),
        "words_to_translate": seg_report.get("translatable_words", 0),
        "glossary_entries": len(gl_locked.get("entries", [])) if gl_locked else 0,
        "out_of_scope_segments": sum(1 for s in segments if "out_of_scope" in (s.get("flags") or [])),
    }

    # ---------------- evidence ----------------
    evidence = []
    src_meta = seg_report.get("source", {})
    evidence.append({
        "type": "source_extraction",
        "claim": "原文抽取与页数范围",
        "file": src_meta.get("file", ""),
        "extractor": src_meta.get("extractor", ""),
        "pages": src_meta.get("page_count", 0),
        "total_chars": src_meta.get("total_chars", 0),
        "low_text_pages": src_meta.get("low_text_pages", []),
        "segmentation_counts": seg_report.get("counts_by_type", {}),
        "removed_headers_footers": seg_report.get("removed_headers_footers", {}).get("count", 0),
    })
    for seg in segments:
        if seg["type"] in ("title", "abstract") and len([e for e in evidence if e.get("type") == seg["type"]]) == 0:
            evidence.append({
                "type": seg["type"],
                "segment_id": seg["id"],
                "locator": seg["locator"],
                "quote": shorten(seg["source"], 320),
                "translation_excerpt": shorten(rec_map.get(seg["id"], {}).get("translation", ""), 320),
            })
    for m in seg_report.get("cross_page_or_column_merges", [])[:20]:
        evidence.append({
            "type": "cross_page_or_column_merge",
            "pages": m.get("pages"),
            "flag": m.get("flag"),
            "preview": m.get("preview"),
            "claim": "跨页/跨栏/分块接续的段落已合并为同一段号，避免漏段或重复",
        })
    if qa:
        m = qa["metrics"]
        evidence.append({
            "type": "qa_metrics",
            "claim": "机器核验汇总指标（脚本可复算）",
            "coverage_rate": m["coverage"]["rate"],
            "missing_ids": m["coverage"]["missing_ids"],
            "term_consistency_rate": term_rate,
            "number_retention_rate": m["numbers"]["retention_rate"],
            "citation_retention_rate": m["citations"]["retention_rate"],
            "crossref_retention_rate": m["crossrefs"]["retention_rate"],
            "formula_retention_rate": m["formulas"]["retention_rate"],
            "untranslated_segments": m["untranslated"]["flagged_segments"],
            "gate_passed": gate.get("pass"),
            "blockers_by_code": gate.get("blockers_by_code", {}),
        })
    if gl_check:
        terms_sorted = sorted(
            [t for t in gl_check.get("terms", []) if t.get("segments", 0) > 0],
            key=lambda t: (-t["segments"], t["source_term"]),
        )
        for t in terms_sorted[:15]:
            evidence.append({
                "type": "terminology",
                "source_term": t["source_term"],
                "translation": t["translation"],
                "occurrences": t["occurrences"],
                "segments": t["segments"],
                "compliant_segments": t["compliant"],
                "consistency_rate": t["consistency_rate"],
                "sample_locators": t.get("sample_locators", [])[:3],
                "glossary_version": gl_check.get("glossary_version", ""),
            })
    basis_limit = 60
    for seg in segments:
        rec = rec_map.get(seg["id"])
        if not rec or not str(rec.get("translation", "")).strip():
            continue
        src_s = seg.get("sentences") or []
        tr_s = rec.get("sentences") or []
        basis = {
            "type": "translation_basis",
            "segment_id": seg["id"],
            "locator": seg["locator"],
            "page_start": seg.get("page_start"),
            "source_sha1": seg.get("source_sha1", ""),
            "note": shorten(rec.get("notes", ""), 220) if rec.get("notes") else "",
            "source_excerpt": shorten(seg["source"], 120),
            "translation_excerpt": shorten(rec.get("translation", ""), 120),
        }
        if len(src_s) >= 2:
            basis["sentence_alignment"] = {"source_sentences": len(src_s), "translated_sentences": len(tr_s),
                                            "aligned": len(tr_s) == len(src_s) and all(str(x).strip() for x in tr_s)}
            if basis["sentence_alignment"]["aligned"] and len(tr_s) == len(src_s):
                basis["sentence_pairs"] = [
                    {"n": k, "source": shorten(a, 110), "translation": shorten(b, 110)}
                    for k, (a, b) in enumerate(zip(src_s, tr_s), 1)
                ][:12]
        evidence.append(basis)
        if len([e for e in evidence if e.get("type") == "translation_basis"]) >= basis_limit:
            break
    for seg in segments:
        if seg["type"] == "equation":
            evidence.append({
                "type": "equation_preserved",
                "segment_id": seg["id"],
                "locator": seg["locator"],
                "equation": shorten(seg["source"], 160),
            })
            if len([e for e in evidence if e.get("type") == "equation_preserved"]) >= 8:
                break

    # ---------------- uncertainty ----------------
    uncertainty = []
    for u in uncertainties_in:
        uncertainty.append({
            "segment_id": u.get("segment_id"),
            "locator": u.get("locator"),
            "type": u.get("type", "other"),
            "detail": shorten(u.get("detail", ""), 240),
            "source_excerpt": u.get("source_excerpt", ""),
            "translation_excerpt": u.get("translation_excerpt", ""),
            "origin": u.get("origin", "translator_declared"),
            "needs_human": True,
        })
    seen_unc = {(u.get("segment_id"), u.get("type"), u.get("detail")) for u in uncertainty}
    for sid in missing_ids:
        seg = next((s for s in segments if s["id"] == sid), None)
        detail = "本段在交付时仍无译文（预算/解析/OCR 限制）"
        key = (sid, "missing_translation", detail)
        if key not in seen_unc:
            uncertainty.append({
                "segment_id": sid, "locator": seg["locator"] if seg else "", "type": "missing_translation",
                "detail": detail, "source_excerpt": shorten(seg["source"], 140) if seg else "",
                "translation_excerpt": "", "origin": "qa_auto", "needs_human": True,
            })
            seen_unc.add(key)
    low_pages = src_meta.get("low_text_pages", [])
    if low_pages:
        uncertainty.append({
            "segment_id": None, "locator": f"p.{','.join(str(p) for p in low_pages)}", "type": "low_text_or_ocr_page",
            "detail": f"以下页面抽取字符 <120，可能为扫描页/纯图页/公式图，其内容覆盖不完整，需 OCR 或人工核对：{low_pages}",
            "source_excerpt": "", "translation_excerpt": "", "origin": "qa_auto", "needs_human": True,
        })
    if not gl_locked:
        uncertainty.append({
            "segment_id": None, "locator": "", "type": "no_locked_glossary",
            "detail": "未生成锁定术语表；术语一致性未做机器核验（小型/非术语密集型文本可接受，但应在局限中说明）",
            "source_excerpt": "", "translation_excerpt": "", "origin": "qa_auto", "needs_human": False,
        })
    if qa and not gate.get("pass"):
        blockers = [i for i in qa.get("issues", []) if i.get("severity") in ("critical", "high")]
        for i in blockers[:20]:
            uncertainty.append({
                "segment_id": i.get("segment_id"), "locator": i.get("locator"), "type": "unresolved_qa_blocker",
                "detail": f"{i['code']}: {shorten(i['message'], 160)}",
                "source_excerpt": shorten(i.get("evidence", {}).get("source_excerpt", ""), 100),
                "translation_excerpt": shorten(i.get("evidence", {}).get("translation_excerpt", ""), 100),
                "origin": "qa_auto", "needs_human": True,
            })

    # ---------------- unreported / unavailable / limitations ----------------
    unreported = []
    if low_pages:
        unreported.append({
            "item": "低文字量页面（扫描/图片/公式图）",
            "pages": low_pages,
            "handling": "已标记于 uncertainty 与 human_takeover；未臆造其内容",
        })
    if seg_report.get("counts_by_type", {}).get("reference", 0):
        unreported.append({
            "item": "参考文献条目",
            "count": seg_report["counts_by_type"]["reference"],
            "handling": "按学术翻译惯例保留原文并在双语稿中逐条保留，不做翻译；修改建议：若案例要求译参考文献标题，应额外翻译 reference 段",
        })
    if seg_report.get("counts_by_type", {}).get("equation", 0):
        unreported.append({
            "item": "独立公式段",
            "count": seg_report["counts_by_type"]["equation"],
            "handling": "原样保留公式与编号，不翻译变量名；公式内部细节如由图片给出则可能无法从文本层恢复",
        })
    if seg_report.get("counts_by_type", {}).get("table", 0):
        unreported.append({
            "item": "表格文本块",
            "count": seg_report["counts_by_type"]["table"],
            "handling": "按文本块翻译；表格合并单元格/跨列结构可能因 PDF 抽取而简化，数值已逐项保留",
        })
    out_scope = [s for s in segments if "out_of_scope" in (s.get("flags") or [])]
    if out_scope:
        scope_path = work / "scope.json"
        reason = ""
        if scope_path.exists():
            reason = read_json(scope_path).get("reason", "")
        unreported.append({
            "item": "任务范围外段落（按 task.md/case.json 范围约束未翻译）",
            "count": len(out_scope),
            "reason": reason,
            "segment_ids_sample": [s["id"] for s in out_scope[:30]],
            "handling": "保留原文并在双语稿标记为范围外；coverage 仅统计范围内可译段。若任务实际要求全文，请删除 scope 限制后重跑 scope/plan/translate。",
        })
    for w in seg_report.get("warnings", []):
        unreported.append({"item": "segmentation_warning", "detail": w})

    limitations = [
        "抽取过程依赖 PDF 文字层；双栏/跨页已做列感知与接续合并，但复杂版式（侧栏、脚注、表格合并单元格）仍可能需要人工复核。",
        "机器核验为确定性启发式检查：数字、引用、交叉引用、公式、术语与线索词可按规则复算；语义等价、指代消解与领域精度仍需人工审阅（存疑项已单列）。",
        "否定/限定/因果/让步线索检查基于双语线索词表，可能产生漏报或误报，仅作为复核提示，不单独构成结论。",
        "参考文献、公式段、作者署名与出版信息按约定保留原文；若任务明确要求翻译这些内容，需要按任务说明扩展。",
        "单次运行受平台请求/时长预算约束；如未覆盖全部段或仍有 blocker，status 标为 partial 并在 uncertainty/human_takeover 中列明。",
    ]
    if counts.get("out_of_scope_segments"):
        limitations.append(f"本次仅翻译任务指定范围；范围外 {counts['out_of_scope_segments']} 段保留原文，未做译文覆盖（见 unreported_or_unavailable）。")

    human_takeover = []
    if missing_ids:
        human_takeover.append({
            "reason": "缺失译文段落", "segment_ids": missing_ids,
            "where": "work/qa/fix_queue.jsonl；补译后写入 work/translations/fix_001.jsonl 并重跑 finalize",
        })
    if qa and not gate.get("pass"):
        blocker_ids = sorted({i["segment_id"] for i in qa.get("issues", []) if i.get("severity") in ("critical", "high") and i.get("segment_id")})
        human_takeover.append({
            "reason": "未解决的 QA 阻碍项（critical/high）", "segment_ids": blocker_ids,
            "where": "work/qa/qa_summary.md 的 Blockers 表 / work/qa/fix_queue.jsonl",
        })
    if low_pages:
        human_takeover.append({
            "reason": "低文字量页面需 OCR 或人工核对", "pages": low_pages,
            "where": "work/raw_pages.json 对应页；可用 ocr-tool 重新抽取后重跑 segment/prepare",
        })
    for u in uncertainty:
        if u.get("needs_human") and u.get("type") in ("term", "formula", "ambiguous", "ocr", "inline_marker", "low_text_or_ocr_page"):
            human_takeover.append({
                "reason": f"存疑（{u.get('type')}）",
                "segment_id": u.get("segment_id"),
                "locator": u.get("locator"),
                "detail": u.get("detail"),
            })
            if len(human_takeover) > 40:
                break

    # ---------------- change log ----------------
    change_log = []
    if seg_report:
        change_log.append({
            "step": "extract+segment",
            "action": f"使用 {src_meta.get('extractor', '')} 抽取 {counts['pages']} 页文本，切成 {len(segments)} 段（可译 {len(req)} 段）",
            "evidence": f"work/segmentation_report.json; merges={len(seg_report.get('cross_page_or_column_merges', []))}",
        })
    if gl_locked:
        change_log.append({
            "step": "glossary",
            "action": f"锁定术语表 {gl_locked.get('version', '')}（{len(gl_locked.get('entries', []))} 条）并在翻译中逐段注入",
            "evidence": "work/glossary.locked.json; work/glossary_check.json",
        })
    if merge_report:
        change_log.append({
            "step": "translate+merge",
            "action": f"合并 {len(merge_report.get('files_used', []))} 个批次文件，得到 {len(translated)} 段译文；覆盖/修订记录 {len(merge_report.get('overridden_records', []))} 条",
            "evidence": "work/merge_report.json; work/translations.jsonl",
        })
        for ov in merge_report.get("overridden_records", [])[:30]:
            change_log.append({
                "step": "revision",
                "action": f"{ov['id']} 由 {ov['old_file']} 更新自 {ov['new_file']}" + ("（译文内容变更）" if ov.get("changed_text") else "（记录覆盖）"),
            })
    if qa:
        change_log.append({
            "step": "verify",
            "action": f"机器核验 Gate={'PASS' if gate.get('pass') else 'FAIL'}；coverage={metrics.get('coverage', {}).get('rate')}，blockers={gate.get('blocker_count')}，review_flags={gate.get('review_flag_count')}",
            "evidence": "work/qa/qa_report.json; work/qa/qa_summary.md",
        })
    for uc in user_changes[:50]:
        if isinstance(uc, dict):
            change_log.append(uc)
    change_log.append({
        "step": "finalize",
        "action": f"生成 result.json（status={status}）与双语 Markdown/TSV/HTML",
    })

    # ---------------- files & extras ----------------
    extra = {}
    if args.extra and Path(args.extra).exists():
        try:
            raw_extra = read_json(args.extra)
            if isinstance(raw_extra, dict):
                extra = raw_extra
        except Exception as exc:  # noqa: BLE001
            print(f"WARNING: could not read --extra {args.extra}: {exc}", file=sys.stderr)

    required_contract_fields = collect_required_fields(case)
    outputs_map = {}
    for fname, key in (
        ("bilingual.md", "bilingual_markdown"),
        ("bilingual.tsv", "bilingual_alignment_tsv"),
        ("bilingual.html", "bilingual_html_viewer"),
        ("glossary_final.csv", "glossary_with_usage_stats"),
        ("qa_summary.md", "qa_summary"),
        ("qa_report.json", "qa_report"),
        ("uncertainties.json", "uncertainties_json"),
        ("source_segments.json", "source_segments_json"),
    ):
        if (out_dir / fname).exists():
            outputs_map[key] = fname

    files_list = []
    for p in sorted(out_dir.rglob("*")):
        if p.is_file() and p.name not in ("result.json", "manifest.json"):
            files_list.append({
                "path": str(p.relative_to(out_dir)).replace("\\", "/"),
                "bytes": p.stat().st_size,
                "sha256": sha256_file(p),
            })

    result = {
        "schema": "paper-translation-evidence.result/v1",
        "skill": {"name": SKILL_SLUG, "version": SKILL_VERSION},
        "case_id": case_id,
        "status": status,
        "status_reason": status_reason,
        "language_pair": {"source": src_lang, "target": language_name(tgt_lang)},
        "summary": (
            f"将 {src_meta.get('file', 'source')} 的 {len(segments)} 个文本段（可译 {len(req)} 段，约 {counts['words_to_translate']} 词）"
            f"译为 {language_name(tgt_lang)}，输出段号对齐的双语对照稿；已译 {len(translated)} 段，"
            f"术语一致率 {('%.1f%%' % (term_rate * 100)) if term_rate is not None else 'n/a'}，"
            f"数字保留 {('%.1f%%' % (metrics.get('numbers', {}).get('retention_rate', 0) * 100)) if metrics else 'n/a'}，"
            f"QA Gate {'PASS' if gate.get('pass') else 'FAIL'}。"
        ),
        "outputs": outputs_map,
        "counts": counts,
        "metrics": metrics,
        "gate": gate,
        "evidence": evidence,
        "uncertainty": uncertainty,
        "unreported_or_unavailable": unreported,
        "limitations": limitations,
        "human_takeover": human_takeover,
        "change_log": change_log,
        "files": files_list,
    }
    if required_contract_fields:
        result["output_contract_required_fields"] = required_contract_fields

    # merge extras: contract-specific fields go to top-level; core safety keys are protected
    protected_hits = []
    for k, v in extra.items():
        if k in CORE_KEYS:
            protected_hits.append(k)
            continue
        result[k] = v
    if "contract_fields" in extra and isinstance(extra["contract_fields"], dict):
        for k, v in extra["contract_fields"].items():
            if k not in CORE_KEYS:
                result[k] = v
    if protected_hits:
        print("NOTE: extra keys matching core fields were not applied:", ", ".join(protected_hits), file=sys.stderr)

    # case metadata echoed for traceability (without credentials)
    if isinstance(case, dict):
        for k in ("task_id", "title", "name"):
            if isinstance(case.get(k), str) and case[k].strip() and k not in result:
                result[k] = case[k].strip()

    write_json(out_path, result)
    print(f"result.json written: status={status} case_id={case_id} outputs={len(outputs_map)} evidence={len(evidence)} uncertainty={len(uncertainty)} -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
