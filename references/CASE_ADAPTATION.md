# 案例适配指南（CASE_ADAPTATION）

平台会用 3 个固定案例、相同输入分别运行基础 Agent 与加载本 Skill 的 Agent。案例结构可能各不相同；本文件给出不依赖字段名的适配步骤、常见情境对应命令和决策规则，**不要假设案例内容与答案**（固定案例原文只在评测时注入）。

## 1. 先读懂输入（不超过 2 次工具调用）

1. 读 `/input/task.md`（题面/案例任务）：记录目标语言、翻译范围、必须遵守的格式/术语/引用要求、`output_contract` 字段、是否给出现成译文或术语表、异常提示（如"扫描件""部分页面缺失"）。
2. 读 `/input/case.json`：它可能把材料写在 `materials/files/inputs/attachments` 等任意键里，或只给路径字符串。
3. 运行 `prepare.py --case /input/case.json --task /input/task.md --work /app/work`：
   - 自动扫描 `case.json` 路径字符串、**递归**列举 `/input` 与 case 目录下文件（忽略 work/output/.git 等），按大小选主材料（PDF 优先，其次文档类），抽取并分段；支持 PDF/DOCX/HTML/TXT/MD/TeX；
   - 把 `case_id`、语言方向、`output_contract` 识别字段、文件清单、分段摘要写进 `/app/work/case_brief.md`；
   - 若 `case.json` 内嵌术语表（`glossary: [{source_term, translation}]` 或 `{term, target}`）或附带术语/约束 CSV（含 `source_term,translation` 表头），自动预填到 `/app/work/glossary.csv`；
   - `case.json` 显式引用的次要材料（如 `materials/appendix.docx`、补充表）按页码顺延追加在正文后（`raw_pages.json.secondary_sources` 记录）。
4. 读 `/app/work/case_brief.md` 与 `/app/work/segmentation_report.json`；不要盲信"标签/文件名"，以实际抽取文本为准。

## 2. 范围判定（决定覆盖率分母）

| task.md / case.json 的表述 | 处理 |
|---|---|
| "翻译全文/整篇论文/Full translation" 或未限制 | 不调用 `scope.py`，翻译全部 `translatable=true` 段（标题、摘要、正文、小节标题、图注、表注、表格文本；公式/参考文献/署名/出版信息/图内标签保留原文） |
| "翻译摘要（Abstract）" / "翻译第 3 节" / "Sections 3–4" / "给定段落区间" | 用 `scope.py` 限定：`--types title,abstract` 或 `--sections "Abstract,3 BERT"` 或 `--ids Sxxx-Sxxx`；`--reason` 引用题面原句；之后 `plan_batches` 只规划范围内段，`verify` 只按范围内可译段计算覆盖率，范围外段自动记入 `unreported_or_unavailable` |
| "只翻译图表题注与表头" | `scope.py --types caption,table --reason "…"` |
| "审校/修订已有译文/检查译文错误" | 不走全文翻译：`prepare` →（术语表）→ `import_translation.py` → `finalize` → 按 `fix_queue` 写 `fix_XXX.jsonl` 定点修订 → 再 `finalize`；输出保留原文/旧译修订链 |
| 题面未明说，但案例输入只给了一段/一页 | 先看 `segments.jsonl` 实际内容：若材料本身就是节选，直接按全量翻译；在 `result.json.limitations` 说明材料范围 |

## 3. 三种常见案例形态的操作序列

### 形态 A：术语约束型全文/长节选翻译（最常见）

特征：案例给术语表或术语要求，评分看术语一致率、数字/引用/公式准确率、段落完整率。
```bash
python3 $SKILL/scripts/prepare.py --case /input/case.json --task /input/task.md --work /app/work
# 若 task/case 指定了术语：逐条写入 /app/work/glossary.csv（优先于自动候选）
python3 $SKILL/scripts/glossary.py lock --csv /app/work/glossary.csv --out /app/work/glossary.locked.json
python3 $SKILL/scripts/plan_batches.py --work /app/work --target-lang zh --max-words 650 --max-batches 28
# 逐批翻译 -> /app/work/translations/part_XXX.jsonl
python3 $SKILL/scripts/finalize.py --case /input/case.json --work /app/work --out /app/output
# Gate FAIL：按 /app/work/qa/fix_queue.jsonl 写 fix_001.jsonl -> 重跑 finalize
```
要点：题面给的术语即使与通用译法不同也必须逐字采用（把常见习惯译法放 `forbidden_variants`）；**每个多句段必须输出与源句数一致的 `sentences` 数组**（漏句/数量不符会阻断 Gate），每批 `notes` 必填，供 `evidence.translation_basis` 与可核验性使用。

### 形态 B：长文/复杂版式 PDF（跨页、双栏、图表、公式，甚至扫描页）

特征：页数多（10+ 页），含图（矢量标签）、表、公式；可能有低文字页或 OCR 需求。
```bash
python3 $SKILL/scripts/prepare.py --case /input/case.json --task /input/task.md --work /app/work
cat /app/work/segmentation_report.json      # 看 warnings、low_text_pages、cross_page_or_column_merges
```
- 若 `needs_ocr=true`：按 `SKILL.md §5 异常 A` 用 `ocr-tool` / `tesseract` / 渲染页识别，把页文本写回 `raw_pages.json`（或保存为 `ocr.txt` 后 `prepare.py --source ocr.txt`），再继续。
- 检查 `source_numbered.md`：图内标签应成批为 `figure_label`（非可译）；跨页段应有 `跨页接续` 标记且 `page_end` 正确；节标题不应混入正文（若少量混入，可在 `segments.jsonl` 手工拆分并在 `change_log.jsonl` 记录，保持既有 ID 不变、新 ID 续号）。
- 预算：9000 词 ≈ 14 批（650 词/批），加术语/修复留出 <30 次请求；若案例如 15000 词，用 `--max-words 800 --max-batches 22` 并在 `limitations` 注明单批较长。
- 表格块（`table`）译文保留数值与 `|` 行结构；公式段原样保留；标题层级、图注、脚注与表格块已按结构分类（脚注不再混入摘要、数字碎片不再成标题）；低文字页与公式图写入 `uncertainty`，不要编造。

### 形态 C：已有译文核验 / 修改建议 / 双语对齐

特征：case 提供一份 `draft translation`（md/txt/tsv/jsonl），要求找错、给修改建议或产出修订双语稿。
```bash
python3 $SKILL/scripts/prepare.py --case /input/case.json --task /input/task.md --work /app/work
# 术语表：题面若给标准译名，写入 glossary.csv 并 lock；否则按候选建表
python3 $SKILL/scripts/import_translation.py --segments /app/work/segments.jsonl --input /input/<draft> --out /app/work/translations.jsonl
python3 $SKILL/scripts/finalize.py --case /input/case.json --work /app/work --out /app/output
```
- 导入报告 `imported N/M translatable segments (alignment=…)`：`id_marker/table/id` 可靠；`sequential`（纯段落顺序对齐）**必须人工核对**——若错位，把草稿整理成 `## [S001]` 形式的 Markdown 或 `id<TAB>translation` 的 TSV 后重导。
- `qa_summary.md` 的 Blockers（术语/数字/引用/公式/句级漏句/未译）与 Review flags（否定/限定/长度比/notes 缺失/句数组缺失等）就是“错误清单 + 修改建议”；每条带 `fix_hint`，禁用术语类还带 `auto_patch_preview`；把修订写入 `/app/work/translations/fix_001.jsonl`（`"revised": true`），重跑 `finalize.py` 得到修订双语稿与 `change_log` 修订记录。
- 如果任务只需要"列出问题与建议"而不要求重译全文：仍需运行 `finalize.py` 生成证据与报告；在 `result_extra.json` 提供任务命名字段（如 `issues`、`revision_suggestions`），可以直接引用 `qa_report.json.issues` 的字段子集。

## 4. 题面额外字段（output_contract）适配

- `case_brief.md` 的 `Output contract fields detected` 列出识别到的字段名；`result_check.py` 会逐一核对。
- 任务正文（task.md）里若写明"结果需包含 X、Y、Z"而 `case.json` 未结构化，也要把它们当作合同字段：在 `/app/work/result_extra.json` 写入这些顶层键：
  ```json
  {
    "translated_abstract": "……",
    "bilingual_segments": "见 outputs.bilingual_markdown（S001–S0xx）",
    "qa_findings": [{"segment_id": "S012", "issue": "…", "evidence": "…"}],
    "contract_fields": {"任意其他字段": "…"}
  }
  ```
- 可为空/不适用的字段写 `null` 或 `[]` 并在 `notes` 说明原因，不要省略键（`result_check` 以键存在为准，值由评审阅读）。
- 若合同字段与核心字段同名（如 `status`），核心字段优先且已满足；不要试图用 extra 改 `status`/`evidence`/`uncertainty`。

## 5. 术语表来源的优先级

1. `task.md` 明文规定的术语/译名/禁用写法（最高，逐字照用）；
2. `case.json` 或随附文件（如 `glossary.csv`、`terminology.json`、约束说明）给出的术语；
3. 从论文标题/摘要/正文/图注/表头挖掘的高频领域术语（`glossary_candidates.csv`，人工筛选 15–40 条）；
4. `assets/glossary_seed.csv` 仅作通用学术词起点，按领域删改（不要直接整表锁定：可能强制不合适的译名）。

## 6. 预算与降级决策

| 情况 | 决策 |
|---|---|
| 预算按 `--request-budget 64` 自动限制（约 26 批），预计批数在限额内 | 默认 650 词/批，逐批翻译；每 3–4 批 `merge_batches.py` 查缺失；`finalize` + 一轮修复 |
| 预计批数 > 28 或剩余请求 < 批数 + 8 | `plan_batches.py --max-words 800 --max-batches 20` 重新规划（自动均分，不超限）；优先级：缺译/公式/术语/数字/引用问题（P0）先修 |
| 剩余请求不足 2 次仍有 P0 | 停止修复，运行 `finalize.py` 生成 `partial` 结果；在 `result_extra.json` 写 `"unresolved_summary"` 或直接依赖自动 `uncertainty`/`human_takeover`；绝不伪报 `success` |
| 文本层缺失且无 OCR 工具可用 | 若 case 提供可读文本/摘要则只译可读部分并标注；否则 `--status unable --status-reason "无文字层且无法OCR"` 交付诚实结果 |
| 抽取出现大量乱码（>30% 段不可读） | 检查 `extractor` 后端切换（设环境变量或直接用 `pypdf`）；仍乱码则 `partial`，把不可读页写入 `uncertainty(type=ocr)` |

## 7. 适配常见失败模式（对照基础 Agent 的典型问题）

| 典型失败 | 本 Skill 的对应机制 |
|---|---|
| 同一术语在摘要/正文/图注译法不一致 | 术语表锁定 + 每批注入 + `glossary.py check` 全篇回填检查（逐段命中，禁用变体） |
| 长文漏段/跨页断句/双栏错序/图标签混入 | 列感知抽取、跨页/跨栏接续、图注上方标签识别为 `figure_label`、覆盖率逐 ID 检查 |
| 数字/引用/公式被改写或漏掉 | 数值 token 多重集、引用编号/年份、交叉引用归一化、数学 span 原样比对（critical/high） |
| 语气被强化/否定丢失 | 六组线索词表做段级复核提示（不把 may 译成“证明”等） |
| 把"没把握"写得很确定 | `〔译名待核: …〕`/`〔原文不清: …〕` 行内标记 + `uncertainty` 强制记录 |
| 只给大意/摘要式翻译、漏掉整句 | 句级对齐 `sentences` 必填 + 空句/数量不符/整句未译阻断（sentence_missing critical、sentence_alignment_mismatch high、sentence_untranslated high）+ 长度比提示 |
| 声称完成但缺字段/无证据 | `result_check.py` 合同字段校验 + 自动生成 evidence/uncertainty/change_log + `status` 诚实降级 |
