# Changelog

## v1.1.0 — 2026-12-21

### Added
- **句级对齐与漏句门禁**：`pipeline_lib.split_sentences` 为中英段落切句；`segment.py` 输出 `sentences/sentence_count/source_lang`；批次包强制 `sentences` 数组；`merge_batches.py`/`verify.py` 校验空句（`sentence_missing`, critical）、数量不符（`sentence_alignment_mismatch`, high）、整句留英文（`sentence_untranslated`, high）；`render.py` 输出句级对照表与 TSV 列；`result.json` 证据含逐句对。
- **`notes` 必填化与自动依据**：核验记录 `notes_coverage`，缺写给 `notes_missing` 复核提示；`result.json.evidence.translation_basis` 为每段生成定位/原文摘录/句级对齐/翻译摘录（notes 缺失仍有基础证据）。
- **公式等价归一化**：`normalize_math_span` 处理 `x_i ≡ x_{i}`、`\left/\right`、空格/`\dfrac` 等语义等价写法，消除 critical 误报；真缺失/改写仍 critical。
- **术语禁用子串误报修复**：检查禁用变体前先遮蔽锁定译名与允许变体（“可并行化”不再因含“并行化”被判违规）。
- **`output_contract` 多形态解析**：`required` / `properties` / `fields` / dict-of-desc / list-of-{name|field|field_name|字段} / markdown 或单行字符串 / `output_schema` / 嵌套对象；自动跳过 `case_id/status`。
- **材料与输入兼容**：递归发现子目录材料；`case.json` 显式引用的次要材料（PDF/TXT/DOCX/HTML…）按页码顺延追加；新增 DOCX（stdlib zip+XML）与 HTML 抽取；`case.json` 内嵌术语表自动种子；无标题节选首段不再误判为 metadata。
- **表格与结构加固**：pdfplumber `find_tables` 网格表格矩阵重建（过滤图框伪表格）；`Table 2 summarizes…` 不再误判题注；数字碎片不再成标题；会议脚注归 `footnote`；公式+正文混块按 `(n)` 拆分。
- **修复队列增强**：每条含 `priority/risk/issue_codes/hints`；禁用术语违规带 `auto_patch_preview`（确定替换预览）。
- **消融开关**：`verify.py --disable-checks` 可关闭检查族，用于量化机制贡献。
- **测试与基准**：`tests/benchmark.py` 错误注入（14 类注入 14/14 召回、0 误报）+ 9 个检查族消融；`references/BENCHMARKS.md` 两案例同口径对照与规模实测。
- **交付物**：输出目录改用 `uncertainties.json` / `source_segments.json`（不再交付 `.jsonl` 静态/运行文件）；新增 `LICENSE`（MIT）与 `CHANGELOG.md`。

### Changed
- 批次规划加入 `--request-budget`（默认 64），按“2 请求/批 + 10 开销”自动限制批数并记录 `effective_max_batches`/`estimated_requests`。
- `SKILL.md` 顶部新增“最短路径”摘要；`plan_batches.py` 表格块说明保留行结构；`result.json` 证据上限提升并包含每段依据。
- 版本号 `1.0.0` → `1.1.0`。

## v1.0.0 — 2026-12-21
- 首个提交版本：抽取/分段/术语锁定/分批/合并/核验/渲染/result.json/合同检查/示例与对照；Playground attempt 174088 = 71/100，174193（GitHub 链接）= 76/100。
