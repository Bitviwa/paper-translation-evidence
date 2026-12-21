# Machine-verification benchmark（错误注入 + 消融）

由 `tests/benchmark.py` 自动生成；语料 = 示例节选（598 词，9 段）+ 2 个合成段（公式/引用/交叉引用/线索词/句级对齐）。
每次仅注入 1 类错误，使用与正式流程相同的 `verify.py` 与 Gate 规则复算；`formula_cosmetic` 为语义等价写法（`$x_i$`→`$x_{i}$`），预期**不应**报错。

- 干净语料：Gate **PASS**，issues=0，零误报=True
- 注入错误：14/14 被检出，召回率 **100.0%**
- 语义等价公式误报：0

## 逐项结果

| 注入错误 | 段号 | 预期检出 | 实际检出代码 | 严重度 | Gate | 检出 |
|---|---|---|---|---|---|---|
| term_forbidden | S003 | term_forbidden, term_mixed_variant | term_forbidden | term_forbidden:high | FAIL | ✅ |
| term_missing | S006 | term_missing, term_mixed_variant | term_missing | term_missing:high | FAIL | ✅ |
| number_missing | S004 | number_missing | number_missing | number_missing:high | FAIL | ✅ |
| number_altered | S004 | number_missing, number_extra | number_extra, number_missing | number_missing:high, number_extra:low | FAIL | ✅ |
| citation_missing | S008 | citation_missing | citation_missing, number_missing | number_missing:high, citation_missing:high | FAIL | ✅ |
| formula_missing | T901 | formula_missing_or_altered | formula_missing_or_altered | formula_missing_or_altered:critical | FAIL | ✅ |
| formula_cosmetic(expect_no_issue) | T901 | __clean__ | — | — | PASS | ✅ |
| crossref_altered | T901 | crossref_missing | crossref_missing | crossref_missing:medium | PASS | ✅ |
| sentence_missing | T902 | sentence_missing | negation_unmarked, sentence_missing | sentence_missing:critical, negation_unmarked:medium | FAIL | ✅ |
| sentence_alignment_mismatch | S007 | sentence_alignment_mismatch | sentence_alignment_mismatch | sentence_alignment_mismatch:high | FAIL | ✅ |
| sentence_untranslated | T902 | sentence_untranslated | sentence_untranslated | sentence_untranslated:high | FAIL | ✅ |
| negation_unmarked | T901 | negation_unmarked | negation_unmarked | negation_unmarked:medium | PASS | ✅ |
| hedging_unmarked | S008 | hedging_unmarked | hedging_unmarked | hedging_unmarked:medium | PASS | ✅ |
| notes_missing | S009 | notes_missing | notes_missing | notes_missing:low | PASS | ✅ |
| segment_untranslated | S005 | likely_untranslated | likely_untranslated | likely_untranslated:high | FAIL | ✅ |

## 消融（关闭对应检查族后召回率变化）

| 检查族 | 注入数 | 全量召回 | 关闭该族后召回 | 贡献（Δ召回） |
|---|---|---|---|---|
| citations | 1 | 100% | 0% | +100% |
| crossrefs | 1 | 100% | 0% | +100% |
| cues | 2 | 100% | 0% | +100% |
| formulas | 1 | 100% | 0% | +100% |
| notes | 1 | 100% | 0% | +100% |
| numbers | 2 | 100% | 0% | +100% |
| sentence | 3 | 100% | 0% | +100% |
| terms | 2 | 100% | 0% | +100% |
| untranslated | 1 | 100% | 0% | +100% |

> 说明：数字/引用/公式/术语等检查为确定性规则；线索词检查为启发式复核提示；消融基于 `verify.py --disable-checks`，仅用于量化各机制贡献，不代表实际运行关闭检查。
