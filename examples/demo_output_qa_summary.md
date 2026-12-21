# 译文核验报告（QA summary）

> **示例输出（非正式评测结果）**：由 `paper-translation-evidence v1.1.0` 在 `examples/demo_input.txt`（公开论文 BERT 节选，598 词，9 段）上实际运行生成，仅用于演示接口与完整流程，不是平台正式案例答案。

- Gate: **PASS** — blockers(critical/high) = 0, review flags(medium/low) = 0
- Segments: 9 translatable / 9 total; translated 9; coverage 100.0%
- Glossary: 15 entries, consistency 100.0% (36/36 segment-term pairs)

## Metrics

| 指标 | 结果 | 说明 |
|---|---|---|
| 段落覆盖 | 9/9 (100.0%) | 缺失: 无 |
| 术语一致率 | 100.0% | 36/36 段-术语对；missing 0, forbidden 0 |
| 数字/单位保留 | 100.0% | 缺失 0/26 个数值 token |
| 文献引用保留 | 100.0% | 缺失 0/15 个引用 token |
| 交叉引用保留 | 100.0% | 缺失 0/0 |
| 公式保留 | 100.0% | 行内公式 0 处，缺失 0；公式段 0 个原样保留 |
| 否定线索保留 | 100.0% | 含线索段 1，检出 1（启发式，仅复核提示） |
| 推测/限定语气线索保留 | 100.0% | 含线索段 1，检出 1（启发式，仅复核提示） |
| 强化/断言线索保留 | n/a | 含线索段 0，检出 0（启发式，仅复核提示） |
| 因果线索保留 | 100.0% | 含线索段 1，检出 1（启发式，仅复核提示） |
| 转折/让步线索保留 | n/a | 含线索段 0，检出 0（启发式，仅复核提示） |
| 范围/程度限定线索保留 | 100.0% | 含线索段 2，检出 2（启发式，仅复核提示） |
| 句级对齐 | 6/6 多句段对齐 | 提供 sentences 数组 6 段；数量不一致 0；空句/漏句 0 |
| 译法依据(notes) | 9/9 段 | 缺失 0 段；result.json 另含自动依据（术语/数字/引用/公式保留清单） |
| 疑似未翻译段 | 0 | 无 |
| 长度比中位数 | 1.602 | 中文汉字/英文词；偏短 0 段，偏长 0 段 |
| 存疑标注 | 0 条译者声明 + 0 处行内标记 | 详见 uncertainties.jsonl |

## Blockers（必须修复后再交付）

无。

## Review flags（复核提示，不阻塞）

无。


## 修复流程

1. 打开 `fix_queue.jsonl`，按 `P0 → P1 → P2` 处理；仅重译问题段，把修订行写入 `work/translations/fix_001.jsonl`（同一 ID 覆盖旧译文），必要时在 `notes` 说明修改依据。
2. 重跑 `python3 scripts/finalize.py --case /input/case.json --work /app/work --out /app/output`，直到 Gate PASS 或预算耗尽。
3. 预算耗尽仍有 blocker：不得隐瞒，在 result.json 的 `status=partial`、`uncertainty` 与 `limitations` 中逐条列出未解决段号和原因。
