# 输出契约（OUTPUT_CONTRACT）

本文件定义 `/app/output/result.json`、证据/不确定性字段、状态判定与 `output_contract` 适配规则。`build_result.py` 按此生成，`result_check.py` 按此校验。

## 1. `/app/output` 文件清单

| 文件 | 内容 |
|---|---|
| `result.json` | 机器可读主结果：case_id、状态、输出索引、指标、证据、不确定性、变更记录、文件清单 |
| `bilingual.md` | 段号对齐双语对照稿（原文、译文、译法依据/备注、保留原文标注） |
| `bilingual.tsv` | 表格化对齐（id/type/section/page/locator/status/source/translation/notes/uncertainty/`sentence_alignment`/`translated_sentences`） |
| `bilingual.html` | 自包含离线查看页（统计卡、筛选：全部/有核验提示/仅可译/仅保留原文、搜索、打印） |
| `glossary_final.csv` | 锁定术语表 + 全文出现次数、命中段数、合规段数、一致率、定位样例 |
| `qa_summary.md` | 人工可读核验报告（指标表、Blockers、复核提示、术语偏离明细、修复流程） |
| `qa_report.json` | 完整机器核验结果（metrics/gate/issues） |
| `uncertainties.json` | 全部显式存疑项（JSON 数组；译者声明 + 行内 `〔…〕` 标记） |
| `source_segments.json` | 带稳定段号/定位/句切分的源分段（JSON 数组，审计与复算输入） |
| `manifest.json` | 产出清单（文件名、字节数、SHA-256、Gate/结果检查标志），由 `finalize.py` 最后生成 |

`/app/work` 保留可编辑中间产物（`segments.jsonl`、`glossary.csv`、`glossary.locked.json`、`batches/`、`translations/`、`qa/fix_queue.jsonl`、`scope.json`、可选 `result_extra.json`、`change_log.jsonl`），用于复核与重跑。

## 2. `result.json` 标准结构

```json
{
  "schema": "paper-translation-evidence.result/v1",
  "skill": {"name": "paper-translation-evidence", "version": "1.1.0"},
  "case_id": "由 case.json 的 case_id/caseId/task_id/id 等识别",
  "status": "success | partial | unable | refused",
  "status_reason": "一句话说明状态依据",
  "language_pair": {"source": "en", "target": "zh-CN"},
  "summary": "翻译段数/词数、术语一致率、数字保留率、Gate 结论摘要",
  "outputs": {
    "bilingual_markdown": "bilingual.md",
    "bilingual_alignment_tsv": "bilingual.tsv",
    "bilingual_html_viewer": "bilingual.html",
    "glossary_with_usage_stats": "glossary_final.csv",
    "qa_summary": "qa_summary.md",
    "qa_report": "qa_report.json",
    "uncertainties_json": "uncertainties.json",
    "source_segments_json": "source_segments.json"
  },
  "counts": {
    "segments_total": 0, "segments_translatable": 0, "segments_translated": 0,
    "segments_preserved_verbatim": 0, "segments_missing": 0,
    "pages": 0, "words_to_translate": 0, "glossary_entries": 0,
    "out_of_scope_segments": 0
  },
  "metrics": { "coverage": {}, "terminology": {}, "numbers": {}, "citations": {}, "crossrefs": {}, "formulas": {}, "cues": {}, "sentence_alignment": {}, "notes_coverage": {}, "untranslated": {}, "length_ratio": {}, "uncertainty": {} },
  "gate": {"pass": true, "blocker_count": 0, "blockers_by_code": {}, "review_flag_count": 0, "review_by_code": {}, "severity_counts": {}, "rule": "…"},
  "evidence": [ {"type": "…", "…": "…"} ],
  "uncertainty": [ {"segment_id": "S012", "locator": "p.4 · §3.2 · ¶2", "type": "term|formula|ambiguous|ocr|missing_translation|unresolved_qa_blocker|low_text_or_ocr_page|no_locked_glossary", "detail": "…", "source_excerpt": "…", "translation_excerpt": "…", "origin": "translator_declared|inline_marker|qa_auto", "needs_human": true} ],
  "unreported_or_unavailable": [ {"item": "…", "count": 0, "handling": "…"} ],
  "limitations": ["…"],
  "human_takeover": [ {"reason": "…", "segment_ids": [], "where": "work/qa/fix_queue.jsonl"} ],
  "change_log": [ {"step": "extract+segment|glossary|translate+merge|revision|verify|finalize|人工追加", "action": "…", "evidence": "…"} ],
  "files": [ {"path": "bilingual.md", "bytes": 0, "sha256": "…"} ],
  "output_contract_required_fields": ["case_id", "status", "…"]
}
```
（以上为字段说明用的示意，不是正式答案；实际值由运行流水线填充。）

### 2.1 必含字段（`result_check.py` 强制）

`case_id`、`status`（四值枚举）、`status_reason`、`outputs`、`evidence`（非空列表）、`uncertainty`（列表，可为空但需真实）、`change_log`（非空列表）。另要求：`status=success` 时 `gate.pass` 必须为 `true`；`outputs` 指向的文件必须存在；`result.json` 不得含账号/API Key（脚本会扫描 `sk-…`、`hht_…`、`Bearer …`、`API_KEY=…` 等模式）。

### 2.2 `evidence` 条目类型（`build_result.py` 自动生成）

| type | 字段 | 含义 |
|---|---|---|
| `source_extraction` | file/extractor/pages/total_chars/low_text_pages/segmentation_counts/removed_headers_footers | 原文抽取范围与质量 |
| `title` / `abstract` | segment_id, locator, quote, translation_excerpt | 关键结构段定位与译文 |
| `cross_page_or_column_merge` | pages, flag, preview | 跨页/跨栏接续合并记录 |
| `qa_metrics` | coverage_rate, missing_ids, term_consistency_rate, number/citation/crossref/formula retention, untranslated_segments, gate_passed, blockers_by_code | 可复算指标汇总（证据） |
| `terminology` | source_term, translation, occurrences, segments, compliant_segments, consistency_rate, sample_locators, glossary_version | 每个高频术语的全篇使用证据（最多 15 条） |
| `translation_basis` | segment_id, locator, page_start, source_sha1, note, source_excerpt, translation_excerpt, sentence_alignment{sentence_pairs} | 每段译法依据与句级对齐（最多 60 段，notes 缺失仍有基础依据） |
| `equation_preserved` | segment_id, locator, equation | 原样保留的独立公式（最多 8 条） |

追加证据：可在 `work/change_log.jsonl` 或 `work/result_extra.json` 中加字段；若需自定义 `evidence` 条目，直接放到 `result_extra.json` 会覆盖核心字段（不允许）；建议写入 `result_extra.json` 的独立字段（如 `additional_evidence`）并在 `result.json` 中索引。

## 3. 状态判定（`status`）

| 状态 | 含义 | 触发条件（`--status auto`） |
|---|---|---|
| `success` | 范围内全部可译段已译，规则层无阻断项 | `segments` 非空、可译段非空、`coverage_rate == 1.0` 且 `gate.pass == true`（无 critical/high 问题） |
| `partial` | 有可交付译文但不完整/有未解决阻碍 | 已译 > 0，但覆盖率 <100% 或存在 blocker；或预算耗尽 |
| `unable` | 无法产生有效译文 | 无文本段（无文字层且 OCR 未完成/失败）、无可译段、尚无任何译文 |
| `refused` | 拒答（仅在任务违法/越权/要求伪造数据等明确不应执行时手工指定，需写清理由） | 显式 `--status refused --status-reason "…"` |

- 显式传入 `--status success` 但 Gate 未通过时，`build_result.py` 自动降级 `partial` 并在 `status_reason` 说明（除非 `--force-status`，不推荐）。
- 任何"部分完成"必须同时有 `uncertainty` / `human_takeover` 明细；禁止把未解决项藏在 `limitations` 里了事。
- 材料缺失、无法判断、运行失败分别说明：缺失→ `missing_translation` + uncertainty；无法判断→ `type=ambiguous/term/formula`；运行失败→ `status=unable/partial` + `status_reason`。

## 4. `output_contract` 适配规则

`case.json` 的结构不固定。`build_result.py` 的 `collect_required_fields()` 递归查找契约键（`output_contract` / `output_schema` / `required_outputs` / `required_fields` / `result_contract` / `contract` / `expected_output` / `output_format` 等，含 `outputContract` 驼峰），再按值形态提取：
1. 字符串：按换行/逗号解析（支持 `- translated_text：…`、`` `key`: … ``、单行逗号分隔），跳过“输出需包含”等标题行；
2. 列表：字符串 → 提取；对象 → `name/field/field_name/key/id/字段/名称` 或嵌套 `required/fields/properties`；
3. 字典：`required` / `properties` / `fields` / `required_fields`，否则取键名（跳过 `description/notes/$schema/type/title/instructions/rules/examples`）；
4. 自动跳过 `case_id/status`（核心字段已保证）。已用 8 种结构单测（`required`、`properties`、dict 描述、`field_name`、中文 `name`、`output_schema`、markdown 字符串、嵌套对象）。
3. 识别到的字段名写入 `result.json.output_contract_required_fields`，`result_check.py` 逐项检查它们是否出现在 `result.json` 顶层或 `outputs/fields/contract_fields/answers` 容器中；缺失即报错。

**补充字段做法**：把任务要求的额外输出写进 `work/result_extra.json`（顶层 JSON 对象）。`finalize.py` 自动合并：
```json
{
  "translated_abstract": "……（若任务要求单独字段）",
  "glossary_terms": [{"source_term": "…", "translation": "…"}],
  "terminology_decisions": [{"term": "…", "choice": "…", "reason": "…"}],
  "contract_fields": { "任何其他必需字段": "…" }
}
```
- 核心安全字段（`schema/skill/case_id/status/status_reason/language_pair/summary/outputs/counts/metrics/gate/evidence/uncertainty/unreported_or_unavailable/limitations/human_takeover/change_log/files`）不会被 `result_extra.json` 覆盖；冲突键会被忽略并在 stderr 提示（可放入 `contract_fields` 下的非核心键）。
- 若 `case.json` 要求的 `case_id` 键名特殊（如 `instance_id`），`find_case_id()` 按 `case_id→caseId→id→task_id→taskId→slug→meta.case_id/meta.id` 查找；仍不对时在 `result_extra.json` 写 `"case_id": "正确值"` 并在提交前用 `result_check.py` 确认（`case_id` 属核心字段，不通过 extra 覆盖——此时应检查 `--case` 是否传对，或让 `prepare.py` 生成的 `case_brief.md` 显示实际键）。

## 5. 最小结果示例（**示例，不是正式评测答案**）

见 `examples/demo_output_result.json`（由 `examples/demo_case.json` + `demo_input.txt` 实际运行生成，`case_id=demo-bert-excerpt`）。关键结构：
- `status="success"`，`gate.pass=true`，`counts={segments_total:9, segments_translatable:9, segments_translated:9, …}`；
- `metrics.coverage.rate=1.0`，`metrics.terminology.consistency_rate=1.0`，数字/引用/公式保留率 1.0；`metrics.sentence_alignment.aligned_segments=6/6`，`metrics.notes_coverage.rate=1.0`；
- `evidence` 含 `source_extraction`、`title`、`abstract`、`qa_metrics`、`terminology`、逐段 `translation_basis`（带 `sentence_pairs`）；
- `uncertainty=[]`（示例译文无显式存疑）；`change_log` 5+ 条；`files` 列出全部产出文件（含 `manifest.json` 外的 9 个文件，文件清单以实际运行为准）。

## 6. 与其他文件的一致性

- 修改 `glossary.csv` 后必须重跑 `glossary.py lock` 与 `finalize.py`，保证 `glossary_final.csv`、`glossary_check.json` 与 `result.json.metrics.terminology` 的版本号一致（`glossary_version`）。
- `result.json` 只反映最后一次 `finalize.py` 的产物；不要手工改 `qa_report.json` 或 `result.json` 的数字（评审可复算）。人工修订必须通过 `fix_XXX.jsonl` 与重跑 `finalize.py` 完成，以便 `change_log` 记录。
- 产出均为文本文件（md/tsv/html/csv/json；中间 `work/` 用 jsonl），无二进制文档；不写账号凭证/API Key。
