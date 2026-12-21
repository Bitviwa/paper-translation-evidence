# 最小调用示例（示例，非正式评测结果）

本目录是一组**可直接运行**的最小示例：输入为公开论文 *BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding*（Devlin et al., arXiv:1810.04805）摘要与第 1 节前 4 段的节选（598 词，9 个可译段；出处已注明，仅作演示，不是平台固定案例，也不含正式答案）。

## 文件

| 文件 | 说明 |
|---|---|
| `demo_input.txt` | 示例输入（英文论文节选，纯文本） |
| `demo_case.json` | 示例 case 配置（`case_id=demo-bert-excerpt`；含 `output_contract.required` 示例字段 `bilingual_translation`、`glossary_terms` 等） |
| `demo_glossary.csv` | 示例术语表（15 条，演示锁定译名/允许变体/禁用变体/大小写与复数规则） |
| `demo_baseline_translation.txt` | 对照用“单次直译基线”译文（示例自测，未注入锁定术语表、未做核验回修） |
| `demo_output_bilingual.md` | Skill 输出的段号对齐双语稿（**示例输出**） |
| `demo_output_bilingual.html` | 自包含双语对照查看页（**示例输出**；可离线打开、筛选、搜索、打印） |
| `demo_output_qa_summary.md` | 机器核验报告（**示例输出**） |
| `demo_output_glossary_final.csv` | 锁定术语表 + 全文使用统计（**示例输出**） |
| `demo_output_result.json` | 结构化主结果 `result.json`（**示例输出**） |
| `demo_comparison.md` | 同一术语口径下的基线 vs Skill 对照记录与复算命令 |

## 复现命令（在 `submission/` 目录下运行；Linux 用 `python3`，Windows 可用 `python`）

```bash
# 0) 准备：读取 demo_case.json，发现同目录的 demo_input.txt 与 demo_glossary.csv，
#    自动抽取/分段/挖掘术语，并把 demo_glossary.csv 预填为 work_demo/glossary.csv
python3 scripts/prepare.py --case examples/demo_case.json --source examples/demo_input.txt --work work_demo

# 1) 锁定术语表（版本 g1-21850d40）
python3 scripts/glossary.py lock --csv work_demo/glossary.csv --out work_demo/glossary.locked.json

# 2) 规划批次（598 词 → 1 批）
python3 scripts/plan_batches.py --work work_demo --target-lang zh --max-words 800

# 3) 阅读 work_demo/batches/batch_001.md，按其中的 JSONL 规范把 9 段译文写入
#    work_demo/translations/part_001.jsonl（本示例的示例译文可从 demo_output_bilingual.md 回读：
#    python3 scripts/import_translation.py --segments work_demo/segments.jsonl --input examples/demo_output_bilingual.md --out work_demo/translations/part_001.jsonl --format markdown ）

# 4) 示例 output_contract 额外字段（bilingual_translation / glossary_terms）：复制预置示例
cp examples/demo_result_extra.json work_demo/result_extra.json

# 5) 一键：合并 → 术语检查 → 译文核验 → 渲染 → result.json → 合同检查 → manifest
python3 scripts/finalize.py --case examples/demo_case.json --work work_demo --out work_demo/output
```

## 示例运行的预期输出（节选）

- `glossary_check`: `version=g1-21850d40 pairs=36 compliant=36 missing=0 forbidden=0 consistency=100.0%`
- `QA gate=PASS coverage=9/9 blockers=0 review_flags=0`
- `RESULT CHECK: PASS (status=success, case_id=demo-bert-excerpt)`
- 产出：`bilingual.html / bilingual.md / bilingual.tsv / glossary_final.csv / qa_report.json / qa_summary.md / result.json / source_segments.jsonl / uncertainties.jsonl / manifest.json`

> 注意：`examples/demo_output_*` 与上述命令生成的 `work_demo/output/*` 均为**示例输出**，不得当作任何正式测试案例的标准答案提交。
