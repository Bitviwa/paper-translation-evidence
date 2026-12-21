# 方法学协议（PROTOCOL）

本文件说明 `paper-translation-evidence v1.1.0` 的确定性流程、数据结构、匹配规则、指标公式与阈值，任何复核者可用同一输入复算全部数字。

## 1. 流水线与中间产物

```
输入: case.json / task.md / paper.pdf|txt|md
  │
  ├─ extract_pdf.py ──► raw_pages.json        (每页 text + blocks[bbox,text] + 警告；PDF/DOCX/HTML/TXT/MD/TeX)
  ├─ segment.py ──────► segments.jsonl        (稳定段号 Sxxx + type/section/page/locator/source/sentences)
  │                     source_numbered.md    (人/Agent 可读编号原文)
  │                     segmentation_report.json
  ├─ glossary.py mine ► glossary_candidates.csv
  ├─ [人工/Agent] ────► glossary.csv ──lock──► glossary.locked.json (+ .csv)
  ├─ scope.py(可选) ──► segments.jsonl 标记 out_of_scope + scope.json
  ├─ plan_batches.py ─► batches/batch_XXX.md + batch_index.json + plan_summary.md (预算感知：request-budget=64)
  ├─ [Agent 翻译] ────► translations/part_XXX.jsonl (+ fix_XXX.jsonl 修订)
  ├─ merge_batches.py ► translations.jsonl + merge_report.json
  ├─ glossary.py check► glossary_check.json
  ├─ verify.py ───────► qa/qa_report.json, qa_summary.md, fix_queue.jsonl, uncertainties.jsonl (支持 --disable-checks 消融)
  ├─ render.py ───────► out/bilingual.md, bilingual.tsv, bilingual.html, glossary_final.csv
  ├─ build_result.py ─► out/result.json
  └─ result_check.py ─► 合同/模式检查；finalize.py 汇总并写 manifest.json
```

### 1.1 抽取（extract_pdf.py）

- 后端顺序：`pdfplumber`（列感知）→ `PyMuPDF/fitz` → `pypdf` → `pdftotext -layout`。
- pdfplumber 路径：`extract_words(extra_attrs=["size","upright"], x_tolerance=2, y_tolerance=3)`；丢弃 `upright=False` 的旋转文字（避免 arXiv 侧边竖排印章插入正文）。
- 行聚类：按 `top` 坐标 2.6pt 容差聚成视觉行；行内按 x 排序，以词间空隙 > `min(max(12, med_h), 16)` 切分为“行片段”（列间空白约 17–20pt，普通词距 2–4pt，标题编号后空隙约 11pt 不切）。
- 栏归属：片段明显跨中线（`x0 < mid-0.08W` 且 `x1 > mid+0.08W`）→ 通栏 `F`；否则中心在中线左/右 → `L/R`。两栏判定：左右两栏均有 ≥3 个宽度 >0.18W 的片段，且通栏片段不过多。
- 阅读顺序：通栏片段把页面切成若干横向带；带内先左栏（上→下）再右栏（上→下），随后通栏片段；避免双栏交错成句。
- 块（段落）切分：栏变化、标题行独立（编号标题正则 `HEAD_LINE_RE` / 节名正则 `SECTION_WORD_RE` / 全大写标题）、字号变化 >15%、垂直间距 >1.35 行高、句末且缩进/间距变大等触发新块。
- 断词还原：行末 `-` + 下一行小写 → 去连字符合并（复合词如 `well-`、`left-to-` 保留连字符）；`/` 结尾直接拼接。
- 表格：pdfplumber `find_tables()` 检出网格表格（密度 ≥0.45 且 ≥2 行有 ≥2 个非空单元格，过滤稀疏图框），整表区域内的词从正文流中移除，按行序列化为 `a | b | c` 的 `table` 块（`kind=table`、`table_rows`）。
- 其他输入：`.docx` 用标准库 zip+XML 抽段落与表格；`.html/.htm` 用 HTMLParser 抽块（跳过 script/style/nav/footer）；纯文本/markdown 按空行分段。
- 质量信号：PDF 页字符数 <120 记为 `low_text_pages`；半数以上页低文字 → `many_low_text_pages`；PDF 总字符 <200（非 PDF 为 <20）→ `no_text_layer`（退出码 2，需 OCR）。

### 1.2 分段与分类（segment.py）

- 页眉/页脚/页码剔除：短块（≤140 字符）在 ≥3 页且 ≥40% 页面的首/尾重复签名（数字归一化）→ 移除并记入 `removed_headers_footers`；纯页码行移除。
- 类型判定优先级（高→低）：
  1. `figure_label`（图注上方、同一几何区域、≤35 词、非声明式长句且非结构标题的短块）→ `translatable=false`，保留原文；
  2. 标题（`heading`）：节名/编号标题/全大写标题（要求 ≥2 个字母词且仅字母空格连字符，避免 `(L=24,`、`A A` 等数学碎片误判）；更新当前章节；
  3. 首页前部：`metadata`（arXiv/DOI/收稿/版权等）→ `title` → `authors`（保留原文）→ `affiliation`（翻译）→ `abstract` 标题/正文；
  4. `table`（`hint=table_extracted` 网格表格优先，保留行列文本；或表注后数值占比 ≥0.25/含 `|`/换行的块，或数字 token 占比 ≥0.40 的短块）、`keywords`、`footnote`（`FOOTNOTE_RE`：∗/† 等符号或 corresponding author/equal contribution，长度 <1400）、`reference`（`in_refs` 之后，每条 `[n]` 独立）、`caption`（Fig/Figure/Table/Scheme/Algorithm 等 + 编号，要求编号后有冒号/句点/破折号/空白+大写或行尾，避免 `Table 2 summarizes…` 误判）、`equation`（含关系符且数学字符比例高，或 LaTeX 环境；公式与后文混块按末尾 `(n)` 拆分为 equation + paragraph）、`list_item`（拆分为多个项目）、`abstract`、`paragraph`。
  5. 首页无标题节选：若首个文本块为长段落/句末标点开头（无标题块），按正文/摘要处理而非 metadata。
  6. 句切分：`pipeline_lib.split_sentences(text, lang)`（英文处理缩写/小数/首字母；中文按 `。！？`），每段写 `sentence_count` 与 `sentences`（equation/table/figure_label 为空）。
- 跨页/跨栏/分块接续：前段类型属于 `{paragraph, abstract, list_item, footnote}` 且未以句末标点结束、后段同章节、后段以小写/数字/逗号等续接开头 → 合并为同一段，`page_end` 更新，flags 加 `跨页接续` 或 `跨栏/分块接续`；图注续行（前段 caption 未结束、后段 ≤15 词且小写续接）也合并（`caption_continuation`）。
- 表格块合并：相邻同类 `table` 块（同章节、前块未以句末符号结束，常见于跨页/跨栏续表）合并为一段并保留换行与 `|`。
- 段号：按最终顺序编号 `S001…`（补零 3 位，>999 自动 4 位）；ID 稳定，不受翻译/修订/范围裁剪影响。
- 定位 `locator`：`p.{start}` 或 `p.{start}-{end} · §{section} · ¶{n}`（段落/摘要/列表项按章节累计段序）；标题/作者/机构/关键词/公式/图注/表格/参考文献分别用 `caption n`、`table n`、`equation n`、`References · [n]` 等。
- 可译矩阵：

| type | translatable | 处理 |
|---|---|---|
| title, heading, abstract, paragraph, list_item, caption, footnote, affiliation, keywords, table | true | 翻译 |
| equation | false | 原样保留（含编号） |
| reference | false | 保留原文条目 |
| authors | false | 保留署名 |
| metadata | false | 保留出版/版式信息 |
| figure_label | false | 保留图内矢量标签 |
| 任意类型 + flag out_of_scope | false | 保留原文，标注范围外 |

### 1.3 术语表（glossary.py）

- CSV 列：`source_term, translation, allowed_variants, forbidden_variants, case_sensitive, match_plural, notes, evidence`（必填前两列；变体用 `;`/`；`/`|` 分隔）。
- 默认值：`case_sensitive` 未填时，术语含大写字母则 **True**，否则不区分大小写；`match_plural` 未填时，全小写单词术语默认 **True**（匹配 `-s/-es/-ies`），多词与含大写术语默认 False。
- 锁定校验：空译名、源术语重复且译名冲突、批准译名同时列在禁用变体中 → 报错阻止锁定；`translation == source_term` 仅警告（专名/缩写允许）。版本号 `g1-<sha1(规则串)[:8]>`，规则串包含源词、译名、允许/禁用变体、大小写与复数规则（规则变化必换版本）。
- 源词匹配：按空白/连字符切分后允许 `[\s\-]+` 变体；边界 `(?<![A-Za-z0-9]) … (?![A-Za-z0-9])`；单复数按规则扩展。只对 `translatable=true` 的段统计。
- 判定（段-术语对，同一段同一术语计 1 对；`occurrences` 另计原始出现次数）：
  - 禁用变体匹配前先把锁定译名与允许变体从译文遮蔽，避免“可并行化”包含“并行化”这类子串误报；禁用变体按 `case_sensitive` 决定是否区分大小写；
  - `forbidden`：译文含任一禁用变体且不含批准译名/允许变体；
  - `mixed_forbidden`：含禁用变体且同时含批准译名/允许变体；
  - `no_translation`：该段无译文；
  - `ok`：译文含批准译名；`ok_variant`：含允许变体（不算缺失）；
  - `missing`：译文不含任何批准/允许译名且无禁用命中。
- 指标：`consistency_rate = compliant / pairs`，其中 `compliant = ok + ok_variant`，`pairs = ok + ok_variant + forbidden + mixed_forbidden + missing + no_translation`。按术语与整体分别统计。

### 1.4 分批规划（plan_batches.py）

- 仅选择 `translatable=true` 的段（`--ids` 可再限定）；按文档顺序贪心装箱，每批词数上限 `--max-words`（默认 650）；预算约束：`effective_max_batches = min(--max-batches, max(4, (--request-budget - 12)//2))`（默认 `--request-budget 64` → 26 批）；若估算批数超过限额，自动按 `ceil(total_words / effective_max_batches)` 重算词数上限并均分。
- 每批任务包包含：翻译规则与 JSONL 输出格式（**多句段必须 `sentences`，`notes` 必填**）、锁定术语表（条目 ≤35 全量；否则本批命中术语 ∪ 全文词频 Top15）、上文锚点（上一段原文末尾 360 字与定位/章节）、待译段列表（ID、定位、类型、词数、句数、flags、命中术语、原文；多句段按 `[1] [2] …` 给出源句切分，表格段用代码块保留行结构）。输出路径为绝对路径 `work/translations/part_XXX.jsonl`。
- 批次边界尽量贴合章节/类型变化由段的自然顺序决定；同一段不拆批，保证“段落全、不错位”。

### 1.5 合并（merge_batches.py）

- 期望 ID 来自 `batch_index.json` 的批次 ID 并集（无索引时取全部可译段）。
- 读取优先级：每批的 `output_candidates` → `part_XXX*.jsonl` / `batch_XXX*.jsonl`；随后按文件名排序读取所有 `fix_*.jsonl`、`revised*.jsonl`、`override*.jsonl` 作为覆盖层（同 ID 覆盖旧记录，`revised=true`，`merge_report.overridden_records` 记录旧/新文件与文本是否变化）。
- 容错：BOM、``` 代码围栏、整文件 JSON 数组、单行前后杂字符；非法行、缺 id/译文行进入 `invalid_lines`；`translation` 也可来自 `target/text/zh` 别名字段；`sentences` 数组保留并进入 `translations.jsonl`，若 `translation` 为空但 `sentences` 非空则按序拼接。
- 报告：`missing_ids`、`missing_by_batch`、`empty_translation_ids`、`unknown_ids`、`overridden_records`、`files_used`。

## 2. 机器核验规则与指标（verify.py）

对每个 `translatable=true` 且有译文的段 `(src, tr)` 执行以下检查；另对全文做重复译文检查。

| 检查 | 代码 | 级别 | 规则 |
|---|---|---|---|
| 缺译/空译 | `missing_translation` | critical | 可译段在 `translations.jsonl` 中缺失或译文为空白 |
| 句级对齐 | `sentence_alignment_mismatch` | high | 多句段（源 `sentences` 数 ≥2，非 equation/table/figure_label）提供了 `sentences` 数组但长度≠源句数 |
| 漏句 | `sentence_missing` | critical | `sentences` 与源句数一致但存在空句（报告空句序号与源句） |
| 整句未译 | `sentence_untranslated` | high | 中文目标下某句译文 CJK ≤2 且英文词 ≥5，或英文功能词占比 ≥20% 且 ≥6 词 |
| 句数组缺失 | `sentence_alignment_missing` | medium | 多句段未提供 `sentences`，且中文切句数 < 源句数−1（复核提示，不阻塞） |
| 译法依据缺失 | `notes_missing` | low | 可译且有译文但 `notes` 为空（复核提示；`result.json` 仍自动附基础依据） |
| 术语 | `term_missing` / `term_forbidden` / `term_mixed_variant` | high | 来自 `glossary.py check` 的 `missing` / `forbidden` / `mixed_forbidden`（`no_translation` 并入 `term_missing`） |
| 数字 | `number_missing` | high | 遮蔽公式、URL/邮箱/DOI、数值引用 `[12]`、交叉引用后，抽取 `\d+([.,]\d+)*(e±n)?%?`（千分位逗号归一化，`12 %`→`12%`），比较多重集；译文缺少原文任一 token |
| 数字 | `number_extra` | low | 译文多出原文没有的数值 token（如把英文数词改阿拉伯数字，需人工确认） |
| 文献引用 | `citation_missing` | high | 数值方括号 `[12]`/`[1–3]`（展开为编号集合）与圆/全角括号内年份 `(Author et al., 2020)`（token `citey:2020`）的多重集比较，缺少任一 |
| 交叉引用 | `crossref_missing` | medium | `Fig./Figure/图 n`、`Table/Tab./表 n`、`Eq./Equation/式 (n)`、`Section/§/第 n 节`、`Appendix/附录 X` 归一化为 `fig:/tab:/eq:/sec:/app:` 后比较集合/多重集 |
| 行内公式 | `formula_missing_or_altered` | critical | 抽取 `$$…$$`、`\[…\]`、`\(…\)`、`\begin{env}…\end{env}`、`$…$` 内容，经 `normalize_math_span` 归一化（`\left/\right/\displaystyle` 去除、`\dfrac→\frac`、间距命令去除、空白去除、`−→-`、单 token 上下标花括号 `x_{i}≡x_i`）后多重集比较；缺少或语义改写即报，等价写法不误报 |
| 否定 | `negation_unmarked` | medium | 原文命中否定线索且译文不含任何否定线索词 |
| 推测/限定 | `hedging_unmarked` | medium | 原文命中推测线索且译文不含推测线索词 |
| 因果 | `causal_unmarked` | medium | 原文命中因果线索且译文不含因果线索词 |
| 转折/让步 | `contrast_unmarked` | low | 原文命中转折线索且译文不含转折线索词 |
| 强化 | `strengthening_unmarked` | low | 原文命中强化线索且译文不含强化线索词 |
| 范围限定 | `restriction_unmarked` | low | 原文命中限定线索且译文不含限定线索词 |
| 疑似未翻译 | `likely_untranslated` | high | 目标为中文时：遮蔽括号引用/公式/URL/缩写后，英文功能词数 ≥4 且占英文词 ≥12%；**或**译文（去公式后）CJK 字符数为 0 且含 ≥3 字母的非全大写英文实词（长度≥6） |
| 长度比 | `length_ratio_low` | medium | 源英文词 ≥25 时，`CJK 字符数 / 源英文词数 < 0.72`（疑似漏译/压缩） |
| 长度比 | `length_ratio_high` | low | 同一比值 `> 3.30`（疑似添加解释） |
| 重复译文 | `duplicate_translation_text` | medium | 两个不同源段（译文 ≥40 字符）译文完全相同 |
| 未知/重复 ID | `unknown_segment_id` / `duplicate_translation_id` | low | 译文含源分段不存在的 ID / 同 ID 多次出现 |

线索词表见 `assets/cue_lexicon.json`（否定/推测/强化/因果/转折/限定六组，每组含英文线索正则与中文对应线索列表）；线索检查是**段级**启发式（同一段出现任意对应中文线索即视为保留），仅作人工复核提示，不阻塞 Gate。已知边界：同一段别处出现同字（如“局限”匹配限定线索）可能漏报；译文用词表外表达可能误报。语义等价最终仍由人工判断。

### 2.1 核心指标公式

- 覆盖率：`coverage_rate = (# 有非空译文的可译段) / (# 可译段)`；`translatable=false` 不进入分母。
- 术语一致率：见 §1.3；无锁定术语表或术语无命中时为 `null`（不视为失败）。
- 保留率（数字/引用/交叉引用/公式各一套）：`retention_rate = 1 - missing_tokens / source_tokens`；`source_tokens=0` 时记 1.0（未涉及）。注：数字 token 包含作者-年份引用中的年份，删掉引用会同时在引用与数字两项体现，属真实缺失。
- 线索保留率：`preserved_segments / segments_with_cue`（各关系组分别统计）。
- 句级对齐：`alignment_rate = aligned_segments / multi_sentence_segments`（`sentences` 长度=源句数且全非空），`array_rate = with_sentence_array / multi_sentence_segments`；`omitted_sentences` 计空句与整句未译；`notes_coverage.rate = notes_present / (notes_present+notes_missing)`。
- 长度比中位数：`median(CJK 字符数 / 源英文词数)`（仅英文转中文且源词 ≥25 的段）。
- 输出汇总：`qa_report.json` 含 `summary / language / metrics / gate / issues / glossary_check_violations`；`fix_queue.jsonl` 按段聚合，`priority = P0`（含 critical/high）、`P1`（medium）、`P2`（low），每条含 `risk/issue_codes/hints/messages`，禁用术语类带 `auto_patch_preview`（遮蔽后禁用变体→锁定译名的确定替换预览，须人工核对）；`work/qa/uncertainties.jsonl`（交付为 `uncertainties.json`）汇集译者声明的 `uncertainty` 与译文中的 `〔…〕` 行内标记（`origin=translator_declared|inline_marker`）。`verify.py --disable-checks terms,sentence,…` 可关闭指定检查族用于消融实验（仅测试用）。

### 2.2 验收门槛（Gate）

```
gate.pass = (coverage_rate == 1.0) AND (critical + high 问题数 == 0)
```

medium/low 不阻塞，但应在预算允许时处理或在 `result.json.uncertainty` / `notes` 说明。`status=success` 的必要条件：Gate PASS；否则 `build_result.py` 自动降级为 `partial`（`--force-status` 仅用于人工明确接管时，不建议使用）。

## 3. 可复算性与审计追踪

- 每个段有 `source_sha1`；每个译文记录 `translation_sha1`；`manifest.json` 与 `result.json.files` 给出产出文件字节数与 SHA-256。
- `result.json.evidence` 自动包含：抽取统计（页数/后端/低文字页/移除页眉页脚数）、标题与摘要定位、跨页接续记录、QA 指标汇总、命中最多的术语证据（术语、译名、出现次数、合规段数、一致率、定位样例）、逐段 `translation_basis`（最多 60 段：locator、source_sha1、notes、原文/译文摘录、`sentence_alignment` 与 `sentence_pairs`）、公式段保留样例。
- `result.json.change_log` 记录：分段/术语锁定/批次合并/修订覆盖（逐条）/核验结果/人工追加（来自 `work/change_log.jsonl`，可选）/最终打包。**修改过哪些段、从哪个文件改到哪个文件**均可追溯。
- `result.json.uncertainty` 含：译者声明与行内标记（`origin=translator_declared|inline_marker`）、缺失段自动条目（`qa_auto`）、低文字页、未解决的 Gate 阻碍项（逐条）；每条带 `segment_id/locator/type/detail/source_excerpt/translation_excerpt/needs_human`。
- `result.json.unreported_or_unavailable` 记录：低文字页、保留原文的参考文献/公式/表格/范围外段落的数量与处理约定、分割警告。
- `result.json.human_takeover` 给出人工接管位置（`fix_queue.jsonl`、`qa_summary.md`、`raw_pages.json` 对应页以及存疑条目）。

## 4. 复现与验证命令

```bash
# 在示例上复现（Windows 用 python，Linux 用 python3）
# 1) 准备
python scripts/prepare.py --case examples/demo_case.json --source examples/demo_input.txt --work work_demo
# 2) 锁定示例术语表
python scripts/glossary.py lock --csv work_demo/glossary.csv --out work_demo/glossary.locked.json
# 3) 规划（1 批）
python scripts/plan_batches.py --work work_demo --target-lang zh --max-words 800
# 4) 按 work_demo/batches/batch_001.md 翻译 -> work_demo/translations/part_001.jsonl
# 5) 一键核验渲染打包
python scripts/finalize.py --case examples/demo_case.json --work work_demo --out work_demo/output
# 6) 单独复核
python scripts/result_check.py --case examples/demo_case.json --result work_demo/output/result.json
```

## 5. 设计取舍与已知限制

- **确定性优先**：分段、术语匹配、数字/引用/公式/线索检查都是纯规则，任何人可在同一输入上得到同一数字；模型只负责翻译这一不可规则化的部分。
- **宁可提示不可漏报**：数字/引用/公式/术语/缺译为阻塞项（高精确率）；语义类（否定/限定/长度比/重复）为复核提示，降低对模型的误伤。
- **版式损失**：PDF 抽取层的表格合并单元格、跨页表头重复、小号大写（small caps）、行内公式排版可能失真；分段器只对可确定的情形做自动修复（连字符、页眉页脚、双栏顺序、图标签隔离），其余写入 `limitations` 或交由译者用 `〔原文不清: …〕` 标注。
- **不可替代人工**：Gate PASS 表示“规则层无阻断项”，不表示译文达到出版级；领域歧义、修辞与细微语气仍需人工终审。
