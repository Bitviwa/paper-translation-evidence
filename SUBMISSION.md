# SUBMISSION：阅读03｜文献翻译（paper-translation-evidence v1.0.0）

作品目录：本目录即提交根目录，入口为 `SKILL.md`（合法 YAML frontmatter：`name: paper-translation-evidence`，`description` 覆盖触发词与能力边界）。
评测安装路径约定：`/skills/weekly-skill`；运行输入 `/input/case.json` + `/input/task.md` + 论文材料；产出 `/app/output/result.json` 及双语对照稿、术语报告、QA 报告与 manifest。
**本提交只包含 Skill、脚本、规则、文档与明确标注为“示例”的最小调用示例；不包含任何预制正式答案或正式测试输出。** 所有产出均为文本文件（无二进制文档、无账号凭证/API Key）。

---

## 好任务：为什么值得做

科研文献翻译的真实难点不是“把句子翻通顺”，而是四件在真实论文里反复出错的事：

1. **术语稳**：同一术语在标题、摘要、正文、图注、表头和结论里经常被译成多个同义词（如 `representation` 同时出现“表示/表征/表示形式”），读者与审稿人无法确认是否是同一概念。只在提示里写“注意术语统一”并不能保证执行。
2. **段落全**：真实论文是双栏、跨页、带图注/表注/公式的 PDF。直接丢给模型常见后果是：跨页段落被截断或重复、双栏文本交错、图里的矢量标签（`[CLS]`、`T ’`）被当作正文/标题翻译、长文后段漏译，且没有任何“覆盖了哪些段”的凭证。
3. **关系准**：摘要里的 `80.5%（7.7% 绝对提升）`、`[12]`、`Fig. 2`、`Eq. (3)`、`$E=mc^2$`、`may / only / without / although / because` 一旦被改写、漏掉或“升级”为确定结论，译文看起来更顺，科学含义却错了。这些错误靠人眼逐项核对很费时，而且不可复算。
4. **可核验**：译得准不准、哪里没把握、术语为什么这样定，必须能回到原文具体页码/段落并说明依据；不能把“不确定”写成事实，也不能只交一句“已完成”。

本题要求做一个 Agent 可调用的 Skill，在平台 3 个固定案例上接受“基础 Agent vs 加载 Skill Agent”的对照评测——本质上是在问：**能否把“术语锁定、段落完整、关系准确、可核验”从口号变成可执行、可复算的工程约束。** 本作品就是对此的回答。

---

## 好作品：方案怎么用、关键流程与输入输出

### 一句话定位

**术语锁定 × 段落对齐 × 可核验证据链**：确定性脚本负责所有可规则化的工作（抽取、分段、术语匹配、数字/引用/公式比对、覆盖率与渲染打包），模型只负责不可规则化的翻译；每一段译文有稳定段号与原文定位，每一个关键结论有定位证据，每一个不确定处被显式标注。

### 关键流程（完整命令与分支见 `SKILL.md`）

```
prepare.py（一键）      扫描 case.json/task.md → 定位论文 → 列感知抽取 → 结构分段 → 术语候选
   ↓
glossary.py lock        人工/Agent 定稿术语表 → 校验并冻结版本（g1-<hash8>）
   ↓
scope.py（可选）        任务只要求某节/某段时裁剪范围（范围外保留原文、不计覆盖率）
   ↓
plan_batches.py         预算感知分批（默认 650 词/批、≤28 批），每批自包含：
                        规则 + 锁定术语（本批命中+核心）+ 上文锚点 + 段号/定位/原文
   ↓
[Agent 逐批翻译]        写 work/translations/part_XXX.jsonl（id/translation/notes/uncertainty）
   ↓
finalize.py（一键）      merge → glossary check → verify → render（md/tsv/html）→ result.json
                        → result_check（对照 output_contract）→ manifest
   ↓
fix 闭环                按 qa/fix_queue.jsonl 只改问题段（fix_001.jsonl，同 ID 覆盖）
                        → 重跑 finalize 直到 Gate PASS 或预算耗尽（诚实降级 partial）
```

### 四个核心机制

- **术语表真正被执行，而不是写在提示里**：`glossary.csv` 经 `lock` 校验（空译名/重复冲突/禁用变体冲突直接报错）并生成带规则哈希的版本；每批任务包强制注入本批命中术语；译后 `glossary.py check` 对**全篇每一段**做边界感知匹配（支持大小写、复数、允许/禁用变体），输出逐段违规、逐术语合规率与总一致率（`compliant / pairs`）。漏用、禁用译名、与批准译名混用都会进入修复队列（high 级阻塞项）。
- **长文分段不丢段、不错位、不重复**：PDF 抽取按列归属（通栏 `F` / 左 `L` / 右 `R`）与横向带排序；丢弃旋转文字（避免侧边印章插入正文）；去除跨页重复页眉页脚；标题独立成块并更新章节；图注上方短块识别为 `figure_label` 并保留原文（不再污染章节与译文）；跨页/跨栏未完结段自动合并为同一段并记录 `跨页接续/跨栏/分块接续`；最终按文档顺序分配稳定段号 `S001…` 与定位 `p.X · §节 · ¶n`。覆盖率以“有非空译文的可译段 / 可译段”计算，缺一段即 critical。
- **关系准的确定性核验**：数字（含百分比/范围/千分位）、文献引用（`[12]`、`[1–3]` 展开、括号内作者-年份）、交叉引用（`Fig./Figure/表/图`、`Table/表`、`Eq./式`、`Section/§/第…节`、`Appendix/附录` 归一化比较）、行内公式（`$…$`、`\(...\)`、`\[...\]`、`\begin{…}…\end{…}` 内容去空白比对）为多重集/集合比较，缺失或改写为 high/critical；否定、推测/限定、因果、转折/让步、强化、范围限定六组双语线索词做段级复核提示；另有疑似未翻译（英文功能词占比）、长度比过短/过长、相邻重复译文检查；置信/存疑统一用 `〔译名待核: …〕`/`〔原文不清: …〕` 标注并进入 `uncertainty`。
- **结果可核验、可审计、诚实**：`result.json` 自动生成 `evidence`（抽取统计、标题/摘要定位、跨页接续记录、QA 指标、高频术语使用证据、译者 notes 依据、公式保留样例）、`uncertainty`（译者声明 + 行内标记 + 缺失段 + 低文字页 + 未解决 blocker）、`unreported_or_unavailable`（保留原文的参考文献/公式/署名/范围外段等约定）、`human_takeover`、`change_log`（含逐条修订覆盖记录）与 `files`（字节数+SHA-256）；`status=success` 需满足覆盖率 100% 且无 critical/high，否则自动降级 `partial/unable`；`result_check.py` 按 `case.json` 的 `output_contract` 核验字段齐全，案例特有字段经 `work/result_extra.json` 注入。`bilingual.md/tsv/html` 供人读与打印，HTML 自包含可离线筛选/搜索。

### 输入输出

- **输入**：`/input/case.json`、`/input/task.md`、论文材料（PDF/TXT/MD/JSON 页文本）；审校模式可再传入已有译文（带 `[Sxxx]` 的 Markdown、JSONL、TSV/CSV 或按段文本）。
- **中间产物**（`/app/work`）：`raw_pages.json`、`segments.jsonl`、`source_numbered.md`、`segmentation_report.json`、`glossary_candidates.csv`、`glossary.csv`、`glossary.locked.json`、`batches/batch_XXX.md`、`translations/part_XXX.jsonl` + `fix_XXX.jsonl`、`qa/{qa_report.json,qa_summary.md,fix_queue.jsonl,uncertainties.jsonl}`、可选 `scope.json`、`result_extra.json`、`change_log.jsonl`。
- **最终产物**（`/app/output`）：`result.json`、`bilingual.md`、`bilingual.tsv`、`bilingual.html`、`glossary_final.csv`、`qa_summary.md`、`qa_report.json`、`uncertainties.jsonl`、`source_segments.jsonl`、`manifest.json`。
- **依赖**：Python 3.9+ 标准库；PDF 抽取自动尝试 `pdfplumber → PyMuPDF → pypdf → pdftotext`，均不可用时按异常表转入 OCR 回退（使用环境 `ocr-tool`/tesseract/渲染页识别后写回文本）。
- **适用条件**：整篇/章节/段落翻译、术语约束翻译、译文核验与修订、其他语言对（`--source-lang/--target-lang`）。不适用：无文字层且无法 OCR、加密/损坏文件、要求脱离原文的改写/摘要——这些会走 `unable/partial` 并说明原因，不编造内容。

### 文档与复用（生态贡献）

- `SKILL.md`：触发条件、边界、逐命令流程、**12 类异常处理表**（扫描件/无文字层、损坏文件、双栏错位、图标签、公式图、残缺混杂、范围裁剪、已有译文、术语冲突、非中英语言对、预算耗尽、超短输入）、output_contract 适配、审校模式、复用与新语言支持。
- `references/`：`PROTOCOL.md`（分段/术语/核验规则、公式、阈值、审计字段）、`TRANSLATION_RULES.md`（术语/数字/引用/公式/表格/否定限定/存疑/JSONL 的完整译者规范）、`OUTPUT_CONTRACT.md`（`result.json` 字段与状态机）、`CASE_ADAPTATION.md`（全文/复杂 PDF/审校三种案例形态与预算降级）、`SCORING_ALIGNMENT.md`（评分映射与自测记录）。
- `assets/`：`glossary_seed.csv`（24 条通用学术词种子，可选、须按领域删改）、`cue_lexicon.json`（六组线索词表，可扩展其他目标语言）。
- `templates/`：术语表模板、单段译文 JSONL 示例、`result_extra.json` 示例、人工变更日志示例。
- 复用：换学科不改脚本，只换术语表；`verify.py` 可独立作为任意译文的质量门；`scope.py`、`import_translation.py` 支持只译部分章节与修订已有译文。

---

## 好效果：有无对比、实测数据与可复算证据

### 1) 同篇同术语口径对照（示例节选：598 词、9 个可译段）

- 材料：`examples/demo_input.txt`（公开论文 BERT 摘要 + 第 1 节前 4 段节选，注明出处；**示例，非平台正式案例**）。
- 术语口径：`examples/demo_glossary.csv`（15 条，锁定版本 `g1-21850d40`），两种条件使用**同一术语表**、同一检查器复算。
- 条件 A（基线）：`examples/demo_baseline_translation.txt`——一次成稿的流畅学术中文，不注入锁定术语表、不做机器核验与回修。
- 条件 B（本 Skill）：锁表 → 批次包 → 示例译文 → `finalize.py`（结果见 `examples/demo_output_*`）。

| 指标 | A 基线直译 | B 本 Skill | 变化 |
|---|---|---|---|
| 段落覆盖 | 9/9（100%） | 9/9（100%） | 持平（节选短且基线完整翻译） |
| **术语一致率（段-术语对）** | **29/36 = 80.6%** | **36/36 = 100%** | **+19.4 个百分点** |
| **术语阻塞项（critical/high）** | **7**（禁用译名 4：把 `representation` 译成“表征”；术语未译 3：`token` 留英文） | **0** | **−7** |
| 数字/引用保留率 | 100% / 100% | 100% / 100% | 持平 |
| Gate | **FAIL**（需回填 7 处术语才能交付） | **PASS**（0 blocker / 0 review flag） | 交付门槛由不达标变达标 |
| 规则检查+渲染+打包耗时 | — | 约 **0.41 秒**（本机 Python 3.13，9 段，不含翻译） | 可忽略的固定开销 |

诚实说明：节选较短且为摘要/引言，基线在数字/引用上没有出错；差异集中在术语一致性。更长、术语更密、含公式/图表交叉引用的真实论文是下文反例测试覆盖的场景。以上数字可用 `examples/demo_comparison.md` 的命令逐项复算。

### 2) 反例单元测试：核验器真的能抓住错（合成样例）

在示例译文上人为注入错误并用合成句测试公式/引用等：`精调` 替换锁定译名 → 术语违规；删 `80.5%`、改 `93.2→93.1` → `number_missing` + `number_extra`；删作者-年份引用、`[1–3]`、`(Smith et al., 2020)` → `citation_missing`（及对应年份 `number_missing`）；去掉 `$E = mc^2$` 定界符 → `formula_missing_or_altered`（critical）；整段不译 → `missing_translation`（critical，Gate FAIL）；去掉 `not`/`may` → `negation_unmarked` / `hedging_unmarked`；整段保留英文 → `likely_untranslated`（high）。另发现并如实记录一个启发式边界：段级限定线索检查可能被同段别处同字词（“局限”）误命中而漏报——已在 `SCORING_ALIGNMENT.md §3` 与 `PROTOCOL.md` 声明，人工复核入口保留在 `fix_queue.jsonl`（详见 `references/SCORING_ALIGNMENT.md §3`）。

### 3) 规模与稳定性实测（公开 16 页双栏论文，仅本地验证、不提交其译文）

- `extract_pdf.py`（pdfplumber，列感知）：16 页、64,391 字符、无低文字页；丢弃旋转的 arXiv 侧边印章；修复双栏行交错与跨栏碎片误分。
- `segment.py`：420 段 = 可译 250 段（约 8,758 词）+ `figure_label` 107 + `reference` 60 + `caption` 13 + `table` 17 + `equation` 1 + `heading` 25 等；跨页/跨栏接续 36 处（带 flags 与页码范围）；图 1/图 2 的 40+ 个矢量标签碎片被统一隔离为 `figure_label`，图注跨块续行正确合并，`2.2`/`2.3`/`3 BERT`/`3.2` 等章节标题正确识别。
- `plan_batches.py --max-words 650 --max-batches 28`：14 批（567–650 词/批，任务包 10–11KB/批），远低于 28 批上限与 64 次请求预算；预算紧张时 `--max-words 800 --max-batches 20` 自动均匀压缩。
- 其他实测：`bilingual.md` 回读（`import_translation.py`）9/9 段译文逐字一致；`fix_001.jsonl` 覆盖后 `change_log` 正确记录“旧文件→新文件 + 内容变更”；JSONL 容错（BOM/代码围栏/数组/别名字段）与 `result_extra.json` 合同字段注入均通过。

### 4) 为什么“更全、更省时”是可信的

- **更准**：不是靠模型“更认真”，而是把术语、数字、引用、交叉引用、公式、缺译变成可复算的阻塞项，错误必进 `fix_queue`，不修则 Gate FAIL、状态自动降级。
- **更全**：抽取/分段/图标签隔离/跨页接续全部由确定性脚本处理，覆盖率逐 ID 计算，缺失即 critical；`segmentation_report.json` 让“漏了哪页/哪段”可查。
- **更省时**：`prepare`/`finalize` 两条一键命令替代手工拆段、查词、对齐排版与逐项校对（示例全流程规则部分 0.41 秒，9000 词论文约 14 个自包含批次包，无需每批回读全文）；`fix_XXX.jsonl` 只重译被标记的段；固定开销与论文长度近似线性，且可离线/无网复跑。

### 5) 评分维度自查与诚实声明

- 对照表见 `references/SCORING_ALIGNMENT.md`（实际效果 40 / 使用增益 25 / 创新增益 15 / 可靠体验 10 / 生态贡献 10 逐项映射到产物与复算方式）。
- 平台 3 个固定案例及其白板/得分由评测方提供；本提交不含、也无法预先读取其正式答案。示例与自测只证明流程可运行、指标可复算、示例上有真实改善，**不代表平台正式成绩**；正式表现以平台运行与评审为准。
- **GitHub 公开链接**：已提供公开仓库 **https://github.com/Bitviwa/paper-translation-evidence**（`GITHUB_URL.txt` 位于提交根目录，第一行为仓库链接，第二行为 `SKILL.md`）；仓库包含本提交全部 41 个文本文件，已用未登录访问核验可打开并看到作品。
- 已知限制：PDF 抽取对合并单元格表格、跨页表头、small caps、图内公式仍可能丢失结构；线索词/长度比/重复检测为启发式复核提示（可能漏报/误报）；Gate PASS 表示规则层无阻断项，不等同于出版级人工终审。以上均写入 `references/PROTOCOL.md §5` 与每次运行的 `result.json.limitations`。
