# 对照自测记录（示例，非正式成绩）

**目的**：在同一篇文献、同一术语表口径下，验证“加载本 Skill 的流程”相比“基础单次直译”是否真的更准、更全、更可核验。
**材料**：`examples/demo_input.txt`（598 词，9 个可译段）；**术语口径**：`examples/demo_glossary.csv`（15 条，锁定版本 `g1-21850d40`）。
**条件 A（基线）**：`examples/demo_baseline_translation.txt` —— 一次成稿的流畅学术中文，不注入锁定术语表、不做机器核验与回修（示例自测用）。
**条件 B（Skill 流程）**：示例术语表锁定 → 批次包（含锁定术语与规则）→ 示例译文 → `finalize.py`（合并、术语检查、机器核验、渲染、`result.json`）。示例译文见 `examples/demo_output_bilingual.md`。

## 结果对比（同一检查器 `verify.py` + `glossary.py check` 复算）

| 指标 | A 基线直译 | B Skill 流程 | 变化 |
|---|---|---|---|
| 段落覆盖 | 9/9（100%） | 9/9（100%） | 持平（节选较短，基线也完整翻译） |
| 术语一致率（段-术语对） | **29/36 = 80.6%** | **36/36 = 100%** | **+19.4 个百分点** |
| 术语阻塞项 | 7（禁用译名 4：`表征` 替代 `表示`；术语未译 3：`token` 保留英文） | 0 | −7 |
| 数字/单位保留率 | 100% | 100% | 持平 |
| 文献引用保留率 | 100% | 100% | 持平 |
| 交叉引用/公式保留率 | 不适用（节选无图表交叉引用与公式） | 不适用 | 见下方反例测试 |
| Gate 结论 | FAIL（需回填 7 处后才能交付） | PASS（0 blockers / 0 review flags） | — |
| 规则检查+渲染+打包耗时（不含翻译） | — | ≈ 0.41 秒（本机 Python 3.13，9 段） | `finalize.py` 实测 |

基线在数字/引用上与 Skill 持平；它的主要问题集中在术语一致性（`representation` 混用“表征/表示”，`token` 留英文），这类问题在更长、术语更密集的论文上会被放大。为了证明核验器能抓住更多类型的事实错误，另做了**反例单元测试**（合成样例，见 `references/SCORING_ALIGNMENT.md §3`）：删除/改写数字、删除 `[12]`/`[1–3]`/作者-年份引用、破坏 `$...$` 公式定界符、漏译整段、删除否定 `not`/推测 `may`、整段保留英文——分别被 `number_missing`、`citation_missing`、`formula_missing_or_altered`、`missing_translation`、`negation_unmarked`/`hedging_unmarked`、`likely_untranslated` 检出，Gate 正确判为 FAIL。

## 复算命令（在 `submission/` 目录下）

```bash
# 1) 用示例输入准备分段（若尚无 work 目录）
python3 scripts/prepare.py --case examples/demo_case.json --source examples/demo_input.txt --work work_demo

# 2) 复算基线：同一 segments + 同一锁定术语表 + 基线译文
python3 scripts/glossary.py check --segments work_demo/segments.jsonl --glossary work_demo/glossary.locked.json \
  --translations examples/demo_baseline_translation.txt --out work_demo/baseline_glossary_check.json
python3 scripts/verify.py --segments work_demo/segments.jsonl --translations examples/demo_baseline_translation.txt \
  --glossary work_demo/glossary.locked.json --out-dir work_demo/baseline_qa
# 预期：consistency=80.6%（29/36）；Gate FAIL；blockers = term_forbidden×4 + term_missing×3

# 3) 复算 Skill 流程
python3 scripts/finalize.py --case examples/demo_case.json --work work_demo --out work_demo/output
# 预期：consistency=100%（36/36）；QA gate=PASS；RESULT CHECK: PASS
```

## 诚实说明

- 以上数字来自本机实际运行脚本的输出，可用上面的命令逐项复算；不是人工估计，也不是平台正式得分。
- 示例节选较短且为摘要/引言，基线在数字/引用方面没有出错；不能据此推断正式案例的分数差距。正式效果以平台在 3 个固定案例上的对照与评审为准。
- `examples/demo_output_*`、`example_baseline_translation.jsonl` 及本文件均为**示例/自测材料**，不是正式案例答案。
