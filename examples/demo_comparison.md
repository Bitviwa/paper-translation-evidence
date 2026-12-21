# 对照自测记录（示例，非正式成绩）

**目的**：在同一篇文献、同一术语表口径下，验证“加载本 Skill 的流程”相比“基础单次直译”是否更准、更全、更可核验。
**材料**：`examples/demo_input.txt`（598 词，9 个可译段，6 个多句段）；**术语口径**：`examples/demo_glossary.csv`（15 条，锁定版本 `g1-21850d40`）。
**条件 A（基线）**：`examples/demo_baseline_translation.txt` —— 一次成稿的流畅学术中文，不注入锁定术语表、不带 `sentences`/`notes`、不做机器核验与回修（示例自测用）。
**条件 B（Skill 流程）**：示例术语表锁定 → 批次包（含锁定术语/规则/源句切分）→ 示例译文（`examples/demo_translations.txt`）→ `finalize.py`（合并、术语检查、机器核验、渲染、`result.json`）。

## 结果对比（同一检查器 `verify.py` + `glossary.py check` 复算）

| 指标 | A 基线直译 | B Skill 流程 | 变化 |
|---|---|---|---|
| 段落覆盖 | 9/9（100%） | 9/9（100%） | 持平（节选较短，基线也完整翻译） |
| **术语一致率（段-术语对）** | **29/36 = 80.6%** | **36/36 = 100%** | **+19.4 个百分点** |
| 术语阻塞项（high） | 7（禁用译名 4：`表征` 替代 `表示`；术语未译 3：`token` 留英文） | 0 | −7 |
| **句级对齐（6 个多句段）** | **0/6 提供 `sentences`** | **6/6 对齐（长度=源句数、无空句）** | **+6/6** |
| **段级译法依据 notes** | **0/9** | **9/9** | **+9/9** |
| 数字/引用保留率 | 100% / 100% | 100% / 100% | 持平 |
| Gate 结论 | **FAIL**（7 blockers / 10 review flags：含 notes_missing 9、number_extra 1） | **PASS**（0 / 0） | — |
| 规则检查+渲染+打包耗时（不含翻译） | — | ≈ 1.3 秒（本机 Python 3.13，9 段） | `finalize.py` 实测 |

说明：基线在数字/引用上与 Skill 持平；主要问题在术语一致性、句级对齐与译法依据。**整句漏译**在 v1.0 会被长度比漏过，v1.1 增加 `sentence_missing`(critical)/`sentence_alignment_mismatch`(high)/`sentence_untranslated`(high) 拦截；**公式等价写法**（`$x_i$`→`$x_{i}$`）在 v1.1 不再误报 critical。完整错误注入基准（14/14 召回、0 误报、9 检查族消融）与第二案例（Attention 节选：术语 75.0%→100%、blockers 5→0）见 `references/BENCHMARKS.md` 与 `tests/benchmark_report.md`。

## 复算命令（在 `submission/` 目录下）

```bash
# 1) 用示例输入准备分段（含源句切分）
python3 scripts/prepare.py --case examples/demo_case.json --source examples/demo_input.txt --work work_demo

# 2) 复算基线：同一 segments + 同一锁定术语表 + 基线译文
python3 scripts/glossary.py check --segments work_demo/segments.jsonl --glossary work_demo/glossary.locked.json \
  --translations examples/demo_baseline_translation.txt --out work_demo/baseline_glossary_check.json
python3 scripts/verify.py --segments work_demo/segments.jsonl --translations examples/demo_baseline_translation.txt \
  --glossary work_demo/glossary.locked.json --out-dir work_demo/baseline_qa
# 预期：consistency=80.6%（29/36）；Gate FAIL；blockers = term_forbidden×4 + term_missing×3；sentence arrays 0/6；notes 0/9
# 修复队列另给出 auto_patch_preview（表征→表示，4 段）与 token 缺失的定点提示

# 3) 复算 Skill 流程（同 demo_commands.md）
python3 scripts/import_translation.py --segments work_demo/segments.jsonl --input examples/demo_translations.txt --out work_demo/translations/part_001.jsonl --format jsonl
cp examples/demo_result_extra.json work_demo/result_extra.json
python3 scripts/finalize.py --case examples/demo_case.json --work work_demo --out work_demo/output
# 预期：consistency=100%（36/36）；QA gate=PASS；sentences_aligned=6/6；notes=9/9；RESULT CHECK: PASS

# 4) 复算核验器基准（约 15 秒，独立临时目录，不改交付物）
python3 tests/benchmark.py --out-dir /tmp/pt_bench
# 预期：clean_issues=0 recall=100.0% (14/14) cosmetic_fp=0；9 检查族消融 100%->0%
```

## 诚实说明

- 以上数字来自本机实际运行脚本的输出，可用上面的命令逐项复算；不是人工估计，也不是平台正式得分。
- 示例节选较短，基线由同一模型一次成稿（非独立人类盲测），基线在数字/引用方面没有出错；不能据此推断正式案例的分数差距。正式效果以平台在 3 个固定案例上的对照与评审为准。
- `examples/demo_output_*`、`demo_baseline_translation.txt` 及本文件均为**示例/自测材料**，不是正式案例答案。

## 一键重新生成示例输出（维护用，可选）

```bash
python3 scripts/prepare.py --case examples/demo_case.json --source examples/demo_input.txt --work work_demo
python3 scripts/glossary.py lock --csv work_demo/glossary.csv --out work_demo/glossary.locked.json
python3 scripts/import_translation.py --segments work_demo/segments.jsonl --input examples/demo_translations.txt --out work_demo/translations/part_001.jsonl --format jsonl
cp examples/demo_result_extra.json work_demo/result_extra.json
python3 scripts/finalize.py --case examples/demo_case.json --work work_demo --out work_demo/output
# 再把 work_demo/output 下的 bilingual.md/html/qa_summary.md/glossary_final.csv/result.json 复制为 examples/demo_output_* 并加示例说明
```
