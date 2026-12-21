#!/usr/bin/env python3
"""Self-contained mutation benchmark + ablation for verify.py.

Runs the demo corpus (examples/) plus two synthetic segments covering formulas,
citations and cross-references, injects one error at a time, and records whether
the deterministic QA gate catches it. Then disables each check family in turn to
quantify its contribution (ablation).

Usage:
    python3 tests/benchmark.py [--out-dir tests]     # writes benchmark_report.md / .json
"""
from __future__ import annotations

import argparse
import copy
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL_DIR = HERE.parent
SCRIPTS = SKILL_DIR / "scripts"
EXAMPLES = SKILL_DIR / "examples"


def run(cmd):
    p = subprocess.run([sys.executable] + cmd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def load_jsonl(path):
    rows = []
    for ln in Path(path).read_text(encoding="utf-8-sig").splitlines():
        ln = ln.strip()
        if ln:
            rows.append(json.loads(ln))
    return rows


def write_jsonl(path, rows):
    Path(path).write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
                          encoding="utf-8")


def prepare_work(tmp: Path):
    work = tmp / "work"
    rc, out = run([str(SCRIPTS / "prepare.py"), "--case", str(EXAMPLES / "demo_case.json"),
                   "--source", str(EXAMPLES / "demo_input.txt"), "--work", str(work)])
    if rc != 0:
        raise SystemExit(f"prepare failed: {out[-800:]}")
    shutil.copyfile(EXAMPLES / "demo_glossary.csv", work / "glossary.csv")
    rc, out = run([str(SCRIPTS / "glossary.py"), "lock", "--csv", str(work / "glossary.csv"),
                   "--out", str(work / "glossary.locked.json")])
    if rc != 0:
        raise SystemExit(f"glossary lock failed: {out[-500:]}")
    segs = load_jsonl(work / "segments.jsonl")
    trs = load_jsonl(EXAMPLES / "demo_translations.txt")

    # synthetic segments: formulas, citations, cross-references and multi-sentence layout
    syn_segs = [
        {"id": "T901", "index": 901, "type": "paragraph", "section": "Synthetic", "page_start": 1, "page_end": 1,
         "locator": "p.1 · §Synthetic · ¶1",
         "source": "As shown in Fig. 2 and Table 1, Eq. (3) follows [12]. The value $x_i$ is not constant, although it may vary.",
         "translatable": True, "preserve": [], "flags": [], "char_count": 10, "word_count": 25,
         "source_lang": "en", "sentence_count": 2,
         "sentences": ["As shown in Fig. 2 and Table 1, Eq. (3) follows [12].",
                       "The value $x_i$ is not constant, although it may vary."],
         "source_sha1": "syn0000000000001"},
        {"id": "T902", "index": 902, "type": "paragraph", "section": "Synthetic", "page_start": 1, "page_end": 1,
         "locator": "p.1 · §Synthetic · ¶2",
         "source": "Large language models are widely used today. We propose a calibration method without extra labels. Three benchmarks confirm the effect.",
         "translatable": True, "preserve": [], "flags": [], "char_count": 10, "word_count": 24,
         "source_lang": "en", "sentence_count": 3,
         "sentences": ["Large language models are widely used today.",
                       "We propose a calibration method without extra labels.",
                       "Three benchmarks confirm the effect."],
         "source_sha1": "syn0000000000002"},
    ]
    syn_trs = [
        {"id": "T901", "translation": "如图 2 和表 1 所示，式 (3) 由 [12] 给出。值 $x_i$ 并非常数，尽管它可能变化。",
         "sentences": ["如图 2 和表 1 所示，式 (3) 由 [12] 给出。", "值 $x_i$ 并非常数，尽管它可能变化。"],
         "notes": "保留交叉引用编号、引用 [12]、公式 $x_i$ 与否定（并非）/让步（尽管）线索。", "uncertainty": []},
        {"id": "T902", "translation": "大型语言模型如今已被广泛使用。我们提出一种无需额外标签的校准方法。三个基准证实了该效果。",
         "sentences": ["大型语言模型如今已被广泛使用。", "我们提出一种无需额外标签的校准方法。", "三个基准证实了该效果。"],
         "notes": "保留 without 的否定（无需）；数字 three 译为三个。", "uncertainty": []},
    ]
    write_jsonl(work / "segments.jsonl", segs + syn_segs)
    write_jsonl(work / "translations.jsonl", trs + syn_trs)
    return work


def verify(work: Path, disabled=""):
    out_dir = work / "qa_bench"
    if out_dir.exists():
        shutil.rmtree(out_dir)
    cmd = [str(SCRIPTS / "verify.py"), "--work", str(work), "--out-dir", str(out_dir)]
    if disabled:
        cmd += ["--disable-checks", disabled]
    rc, out = run(cmd)
    report = json.loads((out_dir / "qa_report.json").read_text(encoding="utf-8"))
    return report


def mut_set(rows, sid, **kw):
    rows2 = copy.deepcopy(rows)
    for r in rows2:
        if r["id"] == sid:
            r.update(kw)
            return rows2
    raise KeyError(sid)


def build_mutations(base_rows):
    """Each item: (name, family, expected_code, mutated_rows)."""
    muts = []

    def add(name, family, expected, rows, sid):
        muts.append({"name": name, "family": family, "expected": expected, "rows": rows, "sid": sid})

    # 1 term forbidden: replace locked 表示 with forbidden 表征 in S003
    rows = copy.deepcopy(base_rows)
    for r in rows:
        if r["id"] == "S003":
            r["translation"] = r["translation"].replace("表示", "表征")
            if r.get("sentences"):
                r["sentences"] = [x.replace("表示", "表征") for x in r["sentences"]]
    add("term_forbidden", "terms", ("term_forbidden", "term_mixed_variant"), rows, "S003")

    # 2 term missing: replace 词元 with a non-locked synonym 词语
    rows = copy.deepcopy(base_rows)
    for r in rows:
        if r["id"] == "S006":
            r["translation"] = r["translation"].replace("词元", "词语")
            if r.get("sentences"):
                r["sentences"] = [x.replace("词元", "词语") for x in r["sentences"]]
    add("term_missing", "terms", ("term_missing", "term_mixed_variant"), rows, "S006")

    # 3 number missing
    rows = mut_set(base_rows, "S004", translation=[r for r in base_rows if r["id"] == "S004"][0]["translation"].replace("80.5%", "").replace("（绝对提升 7.7%）", ""))
    add("number_missing", "numbers", ("number_missing",), rows, "S004")

    # 4 number altered / extra
    rows = mut_set(base_rows, "S004", translation=[r for r in base_rows if r["id"] == "S004"][0]["translation"].replace("93.2", "93.1"))
    add("number_altered", "numbers", ("number_missing", "number_extra"), rows, "S004")

    # 5 citation missing
    rows = copy.deepcopy(base_rows)
    for r in rows:
        if r["id"] == "S008":
            r["translation"] = r["translation"].replace("（Vaswani et al., 2017）", "")
            if r.get("sentences"):
                r["sentences"] = [x.replace("（Vaswani et al., 2017）", "") for x in r["sentences"]]
    add("citation_missing", "citations", ("citation_missing",), rows, "S008")

    # 6 formula altered (drop $x_i$)
    rows = mut_set(base_rows, "T901",
                   translation="如图 2 和表 1 所示，式 (3) 由 [12] 给出。值 并非常数，尽管它可能变化。",
                   sentences=["如图 2 和表 1 所示，式 (3) 由 [12] 给出。", "值 并非常数，尽管它可能变化。"])
    add("formula_missing", "formulas", ("formula_missing_or_altered",), rows, "T901")

    # 7 formula cosmetic variant (semantically equivalent LaTeX) -> should NOT be flagged
    rows = mut_set(base_rows, "T901",
                   translation="如图 2 和表 1 所示，式 (3) 由 [12] 给出。值 $x_{i}$ 并非常数，尽管它可能变化。",
                   sentences=["如图 2 和表 1 所示，式 (3) 由 [12] 给出。", "值 $x_{i}$ 并非常数，尽管它可能变化。"])
    add("formula_cosmetic(expect_no_issue)", "formulas", ("__clean__",), rows, "T901")

    # 8 crossref altered (图 2 -> 图 5)
    rows = mut_set(base_rows, "T901",
                   translation="如图 5 和表 1 所示，式 (3) 由 [12] 给出。值 $x_i$ 并非常数，尽管它可能变化。",
                   sentences=["如图 5 和表 1 所示，式 (3) 由 [12] 给出。", "值 $x_i$ 并非常数，尽管它可能变化。"])
    add("crossref_altered", "crossrefs", ("crossref_missing",), rows, "T901")

    # 9 sentence empty (sentence_missing)
    rows = copy.deepcopy(base_rows)
    for r in rows:
        if r["id"] == "T902":
            r["sentences"] = ["大型语言模型如今已被广泛使用。", "", "三个基准证实了该效果。"]
            r["translation"] = "大型语言模型如今已被广泛使用。三个基准证实了该效果。"
    add("sentence_missing", "sentence", ("sentence_missing",), rows, "T902")

    # 10 sentence array mismatch (drop one sentence)
    rows = copy.deepcopy(base_rows)
    for r in rows:
        if r["id"] == "S007":
            r["sentences"] = r["sentences"][:-1]
    add("sentence_alignment_mismatch", "sentence", ("sentence_alignment_mismatch",), rows, "S007")

    # 11 sentence untranslated (copy English source sentence into one slot)
    rows = copy.deepcopy(base_rows)
    for r in rows:
        if r["id"] == "T902":
            r["sentences"] = ["大型语言模型如今已被广泛使用。",
                              "We propose a calibration method without extra labels.",
                              "三个基准证实了该效果。"]
    add("sentence_untranslated", "sentence", ("sentence_untranslated",), rows, "T902")

    # 12 negation dropped (T901 并非 -> 是)
    rows = mut_set(base_rows, "T901",
                   translation="如图 2 和表 1 所示，式 (3) 由 [12] 给出。值 $x_i$ 是常数，尽管它可能变化。",
                   sentences=["如图 2 和表 1 所示，式 (3) 由 [12] 给出。", "值 $x_i$ 是常数，尽管它可能变化。"])
    add("negation_unmarked", "cues", ("negation_unmarked",), rows, "T901")

    # 13 hedging dropped (可能 -> removed)
    rows = copy.deepcopy(base_rows)
    for r in rows:
        if r["id"] == "S008":
            r["translation"] = r["translation"].replace("可能", "")
            if r.get("sentences"):
                r["sentences"] = [x.replace("可能", "") for x in r["sentences"]]
    add("hedging_unmarked", "cues", ("hedging_unmarked",), rows, "S008")

    # 14 notes missing
    rows = copy.deepcopy(base_rows)
    for r in rows:
        if r["id"] == "S009":
            r["notes"] = ""
    add("notes_missing", "notes", ("notes_missing",), rows, "S009")

    # 15 untranslated segment (copy English source to S006)
    src_s006 = [s for s in load_jsonl(EXAMPLES.parent.parent / "work_demo" / "segments.jsonl") if s["id"] == "S006"] if (EXAMPLES.parent.parent / "work_demo" / "segments.jsonl").exists() else []
    rows = copy.deepcopy(base_rows)
    for r in rows:
        if r["id"] == "S005":
            r["translation"] = "1 Introduction"
            r.pop("sentences", None)
    add("segment_untranslated", "untranslated", ("likely_untranslated",), rows, "S005")

    return muts


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default=str(HERE))
    args = ap.parse_args(argv)

    tmp = Path(tempfile.mkdtemp(prefix="pt_bench_"))
    try:
        work = prepare_work(tmp)
        base_rows = load_jsonl(work / "translations.jsonl")
        base_report = verify(work)
        clean_ok = base_report["gate"]["pass"] and len(base_report["issues"]) == 0

        muts = build_mutations(base_rows)
        results = []
        for m in muts:
            write_jsonl(work / "translations.jsonl", m["rows"])
            rep = verify(work)
            found = sorted({i["code"] for i in rep["issues"]})
            sev = {i["code"]: i["severity"] for i in rep["issues"]}
            if m["expected"] == ("__clean__",):
                ok = len(rep["issues"]) == 0
                detected = ok
            else:
                detected = any(code in found for code in m["expected"])
                ok = detected and rep["gate"]["pass"] is False
            results.append({
                "mutation": m["name"], "family": m["family"], "segment": m["sid"],
                "expected_codes": list(m["expected"]),
                "found_codes": found,
                "severities": sev,
                "gate_pass": rep["gate"]["pass"],
                "detected": bool(detected),
                "blocking": bool(rep["gate"]["blocker_count"] > 0),
            })

        # ablation: for each family, disable that check family and re-test its mutations
        family_check = {"terms": "terms", "numbers": "numbers", "citations": "citations",
                        "crossrefs": "crossrefs", "formulas": "formulas", "sentence": "sentence",
                        "cues": "cues", "notes": "notes", "untranslated": "untranslated"}
        ablation = []
        families = sorted({m["family"] for m in muts if m["family"] in family_check})
        for fam in families:
            fam_muts = [m for m in muts if m["family"] == fam and m["expected"] != ("__clean__",)]
            if not fam_muts:
                continue
            hit_all = sum(1 for r in results if r["family"] == fam and r["expected_codes"] != ["__clean__"] and r["detected"])
            hit_disabled = 0
            for m in fam_muts:
                write_jsonl(work / "translations.jsonl", m["rows"])
                rep = verify(work, disabled=family_check[fam])
                codes = {i["code"] for i in rep["issues"]}
                if any(c in codes for c in m["expected"]):
                    hit_disabled += 1
            ablation.append({
                "family": fam, "mutations": len(fam_muts),
                "recall_full": round(hit_all / len(fam_muts), 3),
                "recall_without_family": round(hit_disabled / len(fam_muts), 3),
                "delta": round((hit_all - hit_disabled) / len(fam_muts), 3),
            })

        write_jsonl(work / "translations.jsonl", base_rows)
        total_mut = sum(1 for r in results if r["expected_codes"] != ["__clean__"])
        detected_mut = sum(1 for r in results if r["expected_codes"] != ["__clean__"] and r["detected"])
        clean_mut = [r for r in results if r["expected_codes"] == ["__clean__"]]
        summary = {
            "clean_corpus": {"gate_pass": base_report["gate"]["pass"], "issues": len(base_report["issues"]),
                             "zero_false_positive": clean_ok,
                             "metrics": {"sentence_alignment": base_report["metrics"]["sentence_alignment"],
                                         "notes_coverage": base_report["metrics"]["notes_coverage"],
                                         "terminology": base_report["metrics"].get("terminology", {}).get("consistency_rate"),
                                         "numbers": base_report["metrics"]["numbers"]["retention_rate"],
                                         "citations": base_report["metrics"]["citations"]["retention_rate"],
                                         "formulas": base_report["metrics"]["formulas"]["retention_rate"]}},
            "mutations_total": total_mut,
            "mutations_detected": detected_mut,
            "detection_recall": round(detected_mut / total_mut, 4) if total_mut else None,
            "equivalent_variant_false_positive": sum(1 for r in clean_mut if not r["detected"]),
            "results": results,
            "ablation": ablation,
        }
        out_dir = Path(args.out_dir)
        (out_dir / "benchmark_report.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

        lines = ["# Machine-verification benchmark（错误注入 + 消融）\n"]
        lines.append("由 `tests/benchmark.py` 自动生成；语料 = 示例节选（598 词，9 段）+ 2 个合成段（公式/引用/交叉引用/线索词/句级对齐）。")
        lines.append("每次仅注入 1 类错误，使用与正式流程相同的 `verify.py` 与 Gate 规则复算；`formula_cosmetic` 为语义等价写法（`$x_i$`→`$x_{i}$`），预期**不应**报错。\n")
        lines.append(f"- 干净语料：Gate **{'PASS' if summary['clean_corpus']['gate_pass'] else 'FAIL'}**，issues={summary['clean_corpus']['issues']}，零误报={summary['clean_corpus']['zero_false_positive']}")
        lines.append(f"- 注入错误：{summary['mutations_detected']}/{summary['mutations_total']} 被检出，召回率 **{summary['detection_recall']:.1%}**")
        lines.append(f"- 语义等价公式误报：{summary['equivalent_variant_false_positive']}\n")
        lines.append("## 逐项结果\n")
        lines.append("| 注入错误 | 段号 | 预期检出 | 实际检出代码 | 严重度 | Gate | 检出 |")
        lines.append("|---|---|---|---|---|---|---|")
        for r in results:
            codes = ", ".join(r["found_codes"]) or "—"
            sev = ", ".join(f"{k}:{v}" for k, v in r["severities"].items()) or "—"
            lines.append(f"| {r['mutation']} | {r['segment']} | {', '.join(r['expected_codes'])} | {codes} | {sev} | {'PASS' if r['gate_pass'] else 'FAIL'} | {'✅' if r['detected'] else '❌'} |")
        lines.append("\n## 消融（关闭对应检查族后召回率变化）\n")
        lines.append("| 检查族 | 注入数 | 全量召回 | 关闭该族后召回 | 贡献（Δ召回） |")
        lines.append("|---|---|---|---|---|")
        for a in ablation:
            lines.append(f"| {a['family']} | {a['mutations']} | {a['recall_full']:.0%} | {a['recall_without_family']:.0%} | +{a['delta']:.0%} |")
        lines.append("\n> 说明：数字/引用/公式/术语等检查为确定性规则；线索词检查为启发式复核提示；消融基于 `verify.py --disable-checks`，仅用于量化各机制贡献，不代表实际运行关闭检查。")
        (out_dir / "benchmark_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"clean_issues={summary['clean_corpus']['issues']} recall={summary['detection_recall']:.1%} ({summary['mutations_detected']}/{summary['mutations_total']}) cosmetic_fp={summary['equivalent_variant_false_positive']}")
        print("ablation:", ", ".join(f"{a['family']}:{a['recall_full']:.0%}->{a['recall_without_family']:.0%}" for a in ablation))
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
