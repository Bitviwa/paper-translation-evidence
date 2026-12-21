---
name: paper-translation-evidence
description: "Translate research papers or excerpts into evidence-linked bilingual output with locked terminology, deterministic QA and locatable source anchors. Use when asked to do 文献翻译 / 论文翻译 / 科研论文翻译 / 双语对照 / 术语一致 / 译文核验 / 修订译文, when the input is a research PDF or paper text, or when /input/case.json requires a translation result with evidence, uncertainty and output_contract fields. Handles PDF/text extraction, OCR fallback, glossary mining and locking, long-text batch continuation, terminology/numbers/citations/formulas/hedges verification, bilingual Markdown/TSV/HTML and result.json packaging."
---

# 文献翻译：术语锁定 × 段落对齐 × 可核验证据链

本 Skill 把一个真实的科研文献翻译任务拆成可执行、可复算、可人工接管的流水线：
**抽取 → 结构分段 → 术语表锁定 → 上下文携带的分批翻译 → 机器核验与定点回修 → 双语对照渲染 → `result.json` 交付**。
每个译文段都有稳定段号与原文定位（页码 · 章节 · 段序），每个关键结论都能回到原文。

- 该 Skill 安装在 `/skills/weekly-skill`（若在别处，以下路径把 `/skills/weekly-skill` 换成本文件所在目录）。
- 所有脚本仅依赖 Python 3.9+ 标准库；PDF 抽取自动尝试 `pdfplumber → PyMuPDF → pypdf → pdftotext`，都不可用时转入 OCR 回退；另支持 DOCX / HTML / TXT / MD / TeX / JSON pages 输入与多材料追加。
- 默认语言对：英文 → 简体中文（可用 `--source-lang/--target-lang` 调整；规则同样适用于其他目标语言）。

> **最短路径（先照这个跑，细节再查下文）**
> 1) `python3 $SKILL/scripts/prepare.py --case /input/case.json --task /input/task.md --work /app/work`
> 2) 读 `work/case_brief.md` + `work/glossary_candidates.csv`，写 `work/glossary.csv`，`python3 $SKILL/scripts/glossary.py lock --csv work/glossary.csv --out work/glossary.locked.json`
> 3) `python3 $SKILL/scripts/plan_batches.py --work /app/work --target-lang zh --max-words 650`
> 4) 逐批阅读 `work/batches/batch_XXX.md` 并把 JSONL 写到 `work/translations/part_XXX.jsonl`（**多句段必须带 `sentences` 数组，`notes` 必填**）
> 5) `python3 $SKILL/scripts/finalize.py --case /input/case.json --work /app/work --out /app/output`；按 `work/qa/fix_queue.jsonl` 写 `work/translations/fix_001.jsonl` 重跑，直到 **Gate PASS** 且 **result_check PASS**。
> 记住 3 条硬规则：**术语逐字用锁定译名；逐句对齐不漏句（`sentences` 长度=源句数）；数字/引用/交叉引用/公式原样保留。**

## 1. 何时触发 / 适用边界

触发：`文献翻译`、`论文翻译`、`translate this paper/PDF`、`双语对照`、`术语统一`、`译文核验/修订`、或输入含 `/input/case.json` + 论文材料且要求翻译/证据定位的任务。

适用：整篇论文、摘要/章节/段落区间、图表题注与表头、已有译文的核验与修订、带术语约束的翻译。
不适用（转入异常处理并如实标注，不编造）：无文字层又无法 OCR 的扫描件、加密/损坏文件、要求脱离原文的改写或摘要、非文本图片内容。

## 2. 目录地图

```
SKILL.md                         本文件：触发、流程、命令、异常处理
references/
  PROTOCOL.md                    方法学细节：分段/术语/核验的规则、公式、阈值与字段
  TRANSLATION_RULES.md           译者规则：逐类难点（术语、数字、引用、公式、否定/限定…）
  OUTPUT_CONTRACT.md             result.json / evidence / uncertainty 字段契约与状态判定
  CASE_ADAPTATION.md             如何适配不同案例：范围、output_contract、已有译文、异常
  SCORING_ALIGNMENT.md           评分维度 → 产物/证据对照（供复核与自检）
  BENCHMARKS.md                  错误注入基准、消融与两案例对照实测（可复算）
assets/
  glossary_seed.csv              可选通用学术词表种子（复制后按领域增删，勿盲用）
  cue_lexicon.json               否定/推测/因果/转折/限定线索词表（verify.py 使用）
scripts/
  prepare.py                     一键：扫描 case.json → 抽取 → 分段 → 术语候选挖掘
  extract_pdf.py                 多后端 PDF/文本抽取（列感知、旋转文字过滤）
  segment.py                     结构分类、页眉页脚剔除、跨页/跨栏接续、段号与定位
  glossary.py                    mine / lock / hits / check 术语表全生命周期
  scope.py                       仅翻译指定段落/章节时裁剪可译范围（可逆）
  plan_batches.py                预算感知分批 + 自包含批次任务包（含前文锚点与锁定术语）
  merge_batches.py               合并 JSONL、容错解析、按 ID 应用修订覆盖、报告缺失
  import_translation.py          审校模式：导入已有译文（JSONL/TSV/Markdown/顺序段落）
  verify.py                      机器核验：覆盖率/句级对齐漏句/术语/数字/引用/交叉引用/公式/线索/未翻译/notes
  render.py                      双语 Markdown/TSV（含句级对齐列）+ 可筛选/可打印 HTML + 术语使用统计
  build_result.py                汇总 result.json（状态、证据、不确定性、变更记录）
  result_check.py                对照 case.output_contract 与标准 schema 做交付前检查
  finalize.py                    一键：合并→术语核验→译文核验→渲染→result→检查→manifest
  pipeline_lib.py                公共工具（IO/词数/语言/片段处理/中英句子切分/公式归一化）
tests/
  benchmark.py                   错误注入基准 + 消融脚本（独立临时目录运行，不改交付物）
  benchmark_report.md / .json    实测结果（14 类错误注入 100% 召回、0 误报、9 项消融）
templates/
  glossary_template.csv          术语表表头模板（含一行 # 注释示例，可保留）
  result_extra.example.json      案例 output_contract 额外字段写法示例
  translation_record_example.txt 单段译文 JSONL 记录示例（标明为示例）
examples/                        最小调用示例（真实公开论文节选，全部标注“示例”）
  demo_input.txt / demo_glossary.csv / demo_case.json / demo_commands.md
  demo_translations.txt          示例译文 JSONL（含 sentences 句级对齐与 notes，.txt 后缀仅为提交格式）
  demo_output_*.md / demo_comparison.md
LICENSE / CHANGELOG.md           开源许可与版本变更记录
README.md                        人类可读的使用、复用与维护说明
SUBMISSION.md                    本题提交说明：好任务 / 好作品 / 好效果
```

## 3. 输入、输出与运行约定

输入（评测时）：`/input/case.json`、`/input/task.md` 与平台提供的研究材料（PDF/TXT/MD 等）。
工作区：`/app/work`（可编辑中间产物）。最终产物：`/app/output`。

先读题，再动手：
1. 通读 `/input/task.md`（或对话中的任务说明），划出：语言方向、翻译范围（全文/某节/某段）、必须遵守的术语或格式约束、`output_contract` 要求的字段、证据与不确定性要求。
2. 读 `/input/case.json` 的键与材料路径；不要假定字段名固定，`scripts/prepare.py` 会自动扫描路径并识别常见 `output_contract` 结构，把结果写到 `work/case_brief.md`。

`/app/output` 最终应包含（由 `finalize.py` 生成）：
`result.json`、`bilingual.md`、`bilingual.tsv`（新增 `sentence_alignment`、`translated_sentences` 列）、`bilingual.html`、`glossary_final.csv`、`qa_summary.md`、`qa_report.json`、`uncertainties.json`、`source_segments.json`、`manifest.json`（输出目录一律用 `.json`，中间 `work/` 仍用 `.jsonl`）。
`result.json` 必含 `case_id`、`status`（`success|partial|unable|refused`）、`status_reason`、`outputs`、`evidence`、`uncertainty`、`change_log`，并覆盖案例 `output_contract` 的每个字段（见 §6）。

## 4. 主流程（新翻译任务；照此执行）

设 `SKILL=/skills/weekly-skill`，`W=/app/work`，`OUT=/app/output`。以下命令可整段复制。
若 Shell 变量不生效，直接把 `$SKILL` 换成绝对路径、`$W` 换成 `/app/work`。

### 第 0 步：准备（检查 + 抽取 + 分段 + 术语候选）

```bash
python3 $SKILL/scripts/prepare.py --case /input/case.json --task /input/task.md --work $W
```

读取输出与 `$W/case_brief.md`：
- 记录 `case_id`、语言方向、`output_contract` 字段、输入文件、`segments/words`、警告。
- 若输出 `needs_ocr=true` 或 `WARNING: no_text_layer/many_low_text_pages`：按 §5 异常 A 处理后再继续。
- 打开 `$W/source_numbered.md` 快速浏览：标题/摘要/章节/图表题注/公式/参考文献是否分类合理；若发现明显错位，记录到 `$W/change_log.jsonl`（可选）。

**范围裁剪（仅当 task.md/case.json 明确只要求部分内容时）**：

```bash
# 例：只译 Abstract 与 Introduction；或只译某几段
python3 $SKILL/scripts/scope.py --segments $W/segments.jsonl --sections "Abstract,Introduction" --reason "task.md: 仅翻译摘要与引言"
# 或：--ids S006-S012   /   --types title,abstract,caption
```
`scope.py` 会把范围外段落标为 `out_of_scope`（保留原文、不计入覆盖率），可重复运行改范围（从 `segments.full.jsonl` 恢复）。
任务要求全文时**不要**裁剪。

### 第 1 步：建立并锁定术语表（术语稳的关键）

```bash
# 查看自动挖掘的候选术语（CSV 可用任意编辑器/命令读取）
cat $W/glossary_candidates.csv
```
编写 `$W/glossary.csv`（UTF-8，表头固定）：
`source_term,translation,allowed_variants,forbidden_variants,case_sensitive,match_plural,notes,evidence`
- 规则：**先纳入 task.md/case.json 明确给出的术语与译名（逐字照用，优先级最高）**；再从候选与全文（标题/摘要/正文/图表题注/结论）补充 15–40 个高频领域术语。
- 每条只给**一个锁定译名**；常见错误译法放 `forbidden_variants`（分号分隔）；可接受变体放 `allowed_variants`；缩写/专名可 `translation` 与原文相同；`evidence` 写首次出现位置（如 `p.1 Abstract`）。
- 纯规则引擎会在每批提示中注入本批命中的术语，并在核验阶段逐段检查译文是否逐字使用锁定译名——这不是“写在提示里”，而是可复算的约束。
- 若 `case.json` 内嵌术语表（如 `glossary: [{source_term, translation}]` 或 `{term, target}`），`prepare.py` 会自动提取并预填 `$W/glossary.csv`（`case_brief.md` 有提示）；若上游另附术语/约束 CSV 也会自动复制为 `$W/glossary.csv`。两者都仍需人工检查后再 `lock`。
- 锁定后 `forbidden_variants` 与锁定译名重叠不会再误报（例如“可并行化”不会因包含“并行化”被判违规）；`glossary.py check` 会给出逐段违反类型与修复提示。

```bash
python3 $SKILL/scripts/glossary.py lock --csv $W/glossary.csv --out $W/glossary.locked.json
```
出现 `ERROR`（空译名、重复冲突、禁用译名含批准译名等）必须修正后重锁；`WARN: translation equals source` 对专名/缩写是正常的。
翻译中途若发现新的高频术语，追加到 `glossary.csv` 后重新 `lock`（版本号会更新；已译段落将被新表复检，必要时列入修复队列）。

### 第 2 步：规划分批（长文分段 + 上下文携带）

```bash
python3 $SKILL/scripts/plan_batches.py --work $W --target-lang zh --max-words 650 --max-batches 28
```
- 生成 `$W/batches/batch_001.md …`、`batch_index.json`、`plan_summary.md`；`$W/translations/` 用于放结果。
- 每个任务包自包含：输出 JSONL 规范、翻译约束、锁定术语表（小表全量；大表为本批命中 + 核心术语）、**上文锚点**（上一段原文末尾与定位）、待译段落（含段号/定位/类型/词数/命中术语）。
- 预算参考：平台每案例 64 次模型请求 / 900 秒 / 单次 16k tokens。脚本按 `--request-budget 64` 自动限制批数（估 `2 请求/批 + 10 请求开销` → 最多约 26 批），超限时自动调大每批词数并在 `plan_summary.md` 警告。默认 650 词/批时，9000 词论文约 14 批，留足余量；常按 `--max-words 650`（长文）或 `--max-words 800`（紧张）规划，`--request-budget` 可按实际调整。

### 第 3 步：逐批翻译并写入 JSONL

对每个 `batch_XXX.md`：
1. 完整阅读任务包（尤其：锁定术语表、上文锚点、每条约束）。
2. 逐段翻译，输出到对应文件（默认 `$W/translations/part_XXX.jsonl`，以任务包头写的绝对路径为准）。
3. 每行一个 JSON 对象，**每个 ID 恰好一次**：
   `{"id":"S012","translation":"……","sentences":["第1句译文","第2句译文"],"notes":"……","uncertainty":[]}`
   - `translation`：完整译文（不要摘要/改写/漏句；不改段号，不合并段落）。
   - `sentences`：**多句段落必填**。任务包已给出源句切分 `[1][2]…`，`sentences` 长度与顺序必须与源句一一对应、每项非空；`translation` 为各句按序拼接。单句段/表格段可省略。空句会触发 `sentence_missing`(critical)，数量不符触发 `sentence_alignment_mismatch`(high)，整句留英文触发 `sentence_untranslated`(high)，全部阻断 Gate。
   - `notes`：**必填**，至少 1 条本段译法依据（锁定术语、指代/否定/限定处理、保留的引用/公式/数字）；缺 notes 记 `notes_missing`(low) 且 `result.json` 证据不足。
   - `uncertainty`：`[{"type":"term|formula|ambiguous|ocr|other","detail":"…"}]`；无则 `[]`。译不准处在译文正文用 `〔译名待核: …〕`/`〔原文不清: …〕` 显式标出，禁止含糊带过或编造。
4. 严格按 `references/TRANSLATION_RULES.md` 执行，尤其：
   - 术语逐字用锁定译名、禁用译名不得出现；
   - 数字/单位/统计量/年份原样保留（阿拉伯数字+原单位，不换算、不四舍五入）；
   - 文献引用 `[12]`、`[1–3]`、`(Author et al., 2020)` 原样；交叉引用本地化但编号不变（`Fig. 2→图 2`、`Table 1→表 1`、`Eq. (3)→式 (3)`、`Section 4.2→第 4.2 节`）；
   - 行内公式（`$...$`、`\(...\)`、`\[...\]`、`\begin{...}...\end{...}`）原样拷贝；
   - 保留否定、限定、因果、让步与推测语气（not/only/except/unless/although/because/lead to/may/suggest…）；
   - 标题、小节标题、图注、表注、表头/单元格都翻译；表格保持行列/分隔符；参考文献条目、独立公式段、作者署名、出版信息与图内标签按约定保留原文。
5. 建议每完成 3–4 批跑一次轻量合并检查缺失（不渲染）：
   ```bash
   python3 $SKILL/scripts/merge_batches.py --work $W
   ```
   若 `missing ids` 非空，立即补写缺失 ID（可写进 `part_XXX.jsonl` 或单独的 `fix_001.jsonl`），不要把缺失带入下一阶段。
6. 不要在对话里长篇粘贴译文；写文件。不要重复翻译已完成的段落。

### 第 4 步：一键核验 → 定点回修 → 交付

```bash
python3 $SKILL/scripts/finalize.py --case /input/case.json --work $W --out $OUT
```
`finalize.py` 依次执行：合并批次 → 术语一致率检查 → 译文核验 → 复制 QA 产物 → 渲染双语稿（md/tsv/html + 术语统计）→ 生成 `result.json` → `result_check.py` 校验 → 写 `manifest.json`，并打印：
- `QA gate=PASS/FAIL`、`coverage`、`blockers`、`review_flags`、`result_check`；
- 需要修复的 `P0` 段号列表（critical/high 问题）。

**修复闭环**（最多循环到 Gate PASS 或预算剩余不足 2 次请求）：
1. 打开 `$W/qa/qa_summary.md`（Blockers / Review flags 表）与 `$W/qa/fix_queue.jsonl`（按段聚合：原文、当前译文、问题、修复提示）。
2. 只重译/修订被标记的段，写入 `$W/translations/fix_001.jsonl`（后续 `fix_002.jsonl`…；同一 ID 覆盖旧译文并自动在 `change_log` 记录修订）。每行仍需 `id` 与 `translation`（多句段保留/修正 `sentences`），可带 `notes`/`uncertainty`/`"revised": true`。`fix_queue.jsonl` 每条带 `priority`(P0/P1/P2)、`risk`、`issue_codes`、`hints`；禁用译名类问题还带 `auto_patch_preview`（确定替换预览，须核对后再用）。
   - 例：术语缺失 → 将本段该术语改为锁定译名；数字缺失 → 把缺失数值原样补回；引用缺失 → 恢复 `[12]`/`(Author, Year)`；公式缺失 → 整段公式原样复制；漏译段 → 补完整段译文。
3. 重跑 `finalize.py`。直到 `QA gate=PASS` 且 `result_check=PASS`。
4. **预算耗尽仍有 blocker 时不得隐瞒**：保持 `finalize.py` 的默认状态（会自动降级为 `partial`），在 `work/result_extra.json` 或 `work/change_log.jsonl` 中说明未解决段号与原因；`result.json` 的 `uncertainty` / `human_takeover` 会逐条列出。
5. 若 `result_check.py` 报 `missing output_contract fields`：把缺失字段写入 `$W/result_extra.json`（顶层 key，见 §6），重跑 `finalize.py`。

### 第 5 步：交付前自检（30 秒）

```bash
python3 $SKILL/scripts/result_check.py --case /input/case.json --result $OUT/result.json
python3 $SKILL/scripts/verify.py --work $W --out-dir $W/qa   # 如需单独重跑核验
python3 $SKILL/tests/benchmark.py --out-dir /tmp/pt_bench    # 可选：自检核验器（14 类错误注入召回 + 消融，约 15 秒）
```
检查并汇报：`status`、`gate.pass`、覆盖率、术语一致率、数字/引用/公式保留率、未解决 blocker 段号、存疑清单数量、输出文件列表。最终回复用户时给出简明摘要（不要贴整篇译文），并说明 `status` 与仍需人工确认的位置。

## 5. 异常处理（先识别，再处置，始终如实记录）

| 情况 | 识别信号 | 处置 | 状态/记录 |
|---|---|---|---|
| A. 扫描件/无文字层 | `prepare.py` 返回 `needs_ocr=true`；`raw_pages.json.warnings` 含 `no_text_layer` 或 `low_text_pages` 多 | 用环境自带 `ocr-tool`（或 tesseract / 渲染页 + 视觉识别）逐页 OCR，把页文本写入 `raw_pages.json` 的 `pages[].text`（保持 JSON 形状；可直接改已有文件或新建后替换），然后重跑 `segment.py --raw ... --out-dir $W`、`glossary.py mine ...`，再按主流程走并把 `prepare_status` 视为已准备 | 若全部页不可读：`status=unable`，`status_reason` 写明；部分页不可读：可译可读部分，`status=partial`，低文字页写进 `uncertainty`/`unreported` |
| B. 文件加密/损坏/非论文 | 抽取报错、0 页、文本与任务明显不符 | 尝试其他候选材料文件（`case_files.json`）；`prepare.py` 会递归扫描子目录、支持 DOCX/HTML/TXT/MD/TeX，并把 `case.json` 显式引用的次要材料（附录/补充表）接在正文后；都不要时 `status=unable` 并说明 | `unable`；不编造内容 |
| B2. 无标题节选/摘要直入 | 输入首段即正文或“Abstract: …”且无标题块 | 已自动按正文/摘要处理，不再误判为出版元数据；仍请核对 `source_numbered.md` | 正常继续 |
| C. 双栏/跨页/跨栏错位 | `source_numbered.md` 段落明显拼接错误、跨页接续被切开或标题混入正文 | 检查 `segmentation_report.json` 的 `cross_page_or_column_merges` 与 `figure_labels_marked`；必要时用 `scope.py` 规避问题块或手工修正 `segments.jsonl` 的 `source`（保留 `id` 稳定）并在 `change_log.jsonl` 记录 | 修正后继续；无法修正段写入 `uncertainty` |
| D. 图内文字/矢量图标签混入正文 | 出现大量 `[CLS]`、`T ’`、单字母碎片被当作标题 | 本流水线已用“图注上方短块 → `figure_label` 保留原文”处理；若仍有残留，可手工把这些段 `translatable` 改为 `false` 并在 `change_log` 记录 | 保留原文，计入 `unreported` |
| E. 公式/表格为图片或 PDF 抽取丢失 | 页面文字突然缺失、公式只剩编号、`low_text_pages` 命中 | 用 `pdf-render-tool`/OCR 或视觉检查该页；能恢复的写入 raw 文本重跑；无法恢复的在正文用 `〔原文不清: …〕` 标注并记 `uncertainty(type=ocr)` | `partial`（若影响关键内容） |
| F. 残缺/语言混杂/OCR 噪声 | 句子断裂、拼写异常、夹杂他语 | 只翻译可辨认内容，断句处 `〔原文不清: …〕`，不补造缺失数据；`uncertainty(type=ocr/ambiguous)` | 记录并在结果中标注 |
| G. 案例只要求部分段落/章节 | task.md/case.json 写明范围 | 用 `scope.py` 裁剪；**不要**手工删除 segments；未译范围写入 `unreported_or_unavailable`（自动） | 覆盖率按范围内计算 |
| H. 案例给出已有译文（审校/修订模式） | case 提供 draft translation | 先 `prepare.py`；然后 `import_translation.py --segments $W/segments.jsonl --input <draft> --out $W/translations.jsonl`；再 `finalize.py`，按 `fix_queue` 修订（写 `fix_001.jsonl`，`revised:true`）；若导入为顺序对齐（`alignment=sequential`）必须检查段号对应，错位时改用手工 `[Sxxx]` 标记文件 | 输出中 `revised` 修订会在 `change_log` 体现 |
| I. 术语约束与默认习惯冲突 | task 指定译名与通用译法不同 | **以 task 指定为准**；写入术语表 `translation` 并把常见译法放 `forbidden_variants` | 证据条目记录术语出处 |
| J. 语言方向不是 en→zh | task.md/case.json 指定其他语言 | `--source-lang/--target-lang` 传入对应代码；`verify.py` 的中文专属检查（未翻译残留、长度比、线索词）自动跳过或按词表适用；仍需人工精读 | 局限写入 `result.json.limitations` |
| K. 预算将尽仍有 blocker | `fix_queue` 的 P0 多、剩余请求少 | 优先修 P0 中影响最大的段（缺译、公式、数字、引用、术语），其余保持 `pending`；不修改 `qa_report.json`，不伪造成功 | `status=partial`，`uncertainty` 列明未解决项 |
| L. 输入极短（单句/摘要） | 可译段 < 3 或词数 < 60 | 仍走同一流程但可跳过复杂分批（自动 1 批）；术语表 0–5 条即可，无术语表时术语指标为 n/a 而非失败 | 正常输出 |

## 6. output_contract 与 result.json 额外字段

平台固定案例可能要求 `result.json` 含标准字段之外的键（如 `translated_abstract`、`terminology_table`、`qa_findings` 等）：
1. `prepare.py` 会把 `case.json` 中 `output_contract` / `required_outputs` / `output_spec` 等结构里可识别的字段名写进 `case_brief.md` 与 `result.json.output_contract_required_fields`。
2. 把额外字段写入 `$W/result_extra.json`（顶层 key；可用 `templates/result_extra.example.json` 参考），`finalize.py` 自动合并进 `result.json`。
3. `result_check.py` 会逐项检查缺失并报错；核心安全字段（`case_id/status/evidence/uncertainty/change_log/outputs` 等）不会被 `result_extra.json` 覆盖。
4. 若 `case.json` 的 `case_id` 字段名不同（如 `task_id`），`build_result.py` 会自动识别；仍不确定时在 `result_extra.json` 里显式写 `case_id` 并核对 `case_brief.md`。

## 7. 审校 / 修订已有译文（模式 B）

```bash
python3 $SKILL/scripts/prepare.py --case /input/case.json --task /input/task.md --work $W
# 如果还没有锁定术语表，先按第 1 步完成 glossary.csv 与 lock
python3 $SKILL/scripts/import_translation.py --segments $W/segments.jsonl --input <draft_file> --out $W/translations.jsonl
python3 $SKILL/scripts/finalize.py --case /input/case.json --work $W --out $OUT
# 阅读 qa_summary.md / fix_queue.jsonl；只把需要改的段落写入 $W/translations/fix_001.jsonl
python3 $SKILL/scripts/finalize.py --case /input/case.json --work $W --out $OUT
```
支持草稿格式：带 `[Sxxx]` 标记的 Markdown（本 Skill 生成的 `bilingual.md` 可无损回读）、JSONL/JSON、带 `id` 与 `translation` 列的 TSV/CSV、无标记的纯段落文本（顺序对齐，会警告需人工核对）。
修订项在 `change_log` 中记录“旧文件→新文件、内容是否变更”，双语稿备注标“已修订”。

## 8. 复用到新学科 / 新语言

- 换学科：不改脚本，按第 1 步为新领域建立术语表即可；`assets/glossary_seed.csv` 仅作通用学术词种子（复制后增删，不要盲用）。
- 换语言对：`--source-lang/--target-lang`（如 `de→zh`、`en→ja`）；`verify.py` 的数字/引用/交叉引用/公式/术语检查与语言无关，中文专属启发式自动跳过，需人工加强审读。
- 只做质量门（不换译文）：`verify.py` 可独立运行在任意 `segments.jsonl + translations.jsonl + glossary.locked.json` 上，输出机器可读 `qa_report.json` 与修复队列。

## 9. 版本与限制

- 版本：`paper-translation-evidence v1.1.0`（脚本与文档同版本号，见 `result.json.skill.version`）。v1.1 新增：句级对齐与漏句门禁、公式等价归一化、术语禁用子串误报修复、output_contract 多形态解析、DOCX/HTML/多材料支持、内嵌术语表自动种子、notes 覆盖与自动依据、修复队列 `auto_patch_preview`、错误注入基准与消融。
- 机器核验是确定性启发式（可复算），不等于语义等价的最终判定：语义、指代、领域精度与线索词误报/漏报仍需人工复核；存疑项已单列，不得把“Gate PASS”当作“无需人工校对”的保证。
- PDF 版式复杂（多栏侧栏、跨页表格、图内公式）时抽取可能丢失结构；相关影响会记录在 `limitations` 与 `unreported_or_unavailable`。

## 10. 参考文件（按需读取）

- 规则细节：`references/TRANSLATION_RULES.md`
- 字段与状态机：`references/OUTPUT_CONTRACT.md`
- 算法、公式与阈值：`references/PROTOCOL.md`
- 不同案例的适配步骤：`references/CASE_ADAPTATION.md`
- 复现命令与示例：`examples/demo_commands.md`、`README.md`
- 基准与消融实测：`references/BENCHMARKS.md`、`tests/benchmark_report.md`
