# SUBMISSION：阅读03｜文献翻译（paper-translation-evidence v1.1.0）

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
plan_batches.py         预算感知分批（默认 650 词/批；--request-budget 64 → 最多约 26 批），每批自包含：
                        规则 + 锁定术语（本批命中+核心）+ 上文锚点 + 段号/定位/原文/源句切分
   ↓
[Agent 逐批翻译]        写 work/translations/part_XXX.jsonl
                        （id / translation / sentences(多句段必填) / notes(必填) / uncertainty）
   ↓
finalize.py（一键）      merge → glossary check → verify → render（md/tsv/html）→ result.json
                        → result_check（对照 output_contract）→ manifest
   ↓
fix 闭环                按 qa/fix_queue.jsonl 只改问题段（fix_001.jsonl，同 ID 覆盖；禁用术语带 auto_patch_preview）
                        → 重跑 finalize 直到 Gate PASS 或预算耗尽（诚实降级 partial）
```

### 四个核心机制

- **术语表真正被执行，而不是写在提示里**：`glossary.csv` 经 `lock` 校验（空译名/重复冲突/禁用变体冲突直接报错）并生成带规则哈希的版本；每批任务包强制注入本批命中术语；译后 `glossary.py check` 对**全篇每一段**做边界感知匹配（支持大小写、复数、允许/禁用变体），输出逐段违规、逐术语合规率与总一致率（`compliant / pairs`）。漏用、禁用译名、与批准译名混用都会进入修复队列（high 级阻塞项）。
- **句级对齐、漏句必拦**：分段阶段为中英段落切句（`sentences/sentence_count`）；任务包对多句段给出 `[1][2]…` 源句；译文必须输出等长 `sentences` 数组；空句→`sentence_missing`(critical)、数量不符→`sentence_alignment_mismatch`(high)、整句留英文→`sentence_untranslated`(high)，全部阻断 Gate；双语稿 `bilingual.md` 生成句级对照表、`bilingual.tsv` 增加句对齐列、HTML 译文按 `[n]` 标句、`result.json.evidence` 附 `sentence_pairs`。
- **长文分段不丢段、不错位、不重复**：PDF 抽取按列归属（通栏 `F` / 左 `L` / 右 `R`）与横向带排序；丢弃旋转文字（避免侧边印章插入正文）；去除跨页重复页眉页脚；标题独立成块并更新章节；图注上方短块识别为 `figure_label` 并保留原文（不再污染章节与译文）；跨页/跨栏未完结段自动合并为同一段并记录 `跨页接续/跨栏/分块接续`；最终按文档顺序分配稳定段号 `S001…` 与定位 `p.X · §节 · ¶n`。覆盖率以“有非空译文的可译段 / 可译段”计算，缺一段即 critical。
- **关系准的确定性核验**：数字（含百分比/范围/千分位）、文献引用（`[12]`、`[1–3]` 展开、括号内作者-年份）、交叉引用（`Fig./Figure/表/图`、`Table/表`、`Eq./式`、`Section/§/第…节`、`Appendix/附录` 归一化比较）、行内公式（`$…$`、`\(...\)`、`\[...\]`、`\begin{…}…\end{…}` 经 `normalize_math_span` 等价归一化：`x_{i}≡x_i`、`\left/\right`、`\dfrac`、空白等语义等价写法不误报；真缺失/改写 critical）为多重集/集合比较，缺失或改写为 high/critical；否定、推测/限定、因果、转折/让步、强化、范围限定六组双语线索词做段级复核提示；另有疑似未翻译（英文功能词占比）、长度比过短/过长、相邻重复译文检查；置信/存疑统一用 `〔译名待核: …〕`/`〔原文不清: …〕` 标注并进入 `uncertainty`。
- **结果可核验、可审计、诚实**：`result.json` 自动生成 `evidence`（抽取统计、标题/摘要定位、跨页接续记录、QA 指标、高频术语使用证据、逐段 `translation_basis` 含句级对齐与译法依据、公式保留样例）、`uncertainty`（译者声明 + 行内标记 + 缺失段 + 低文字页 + 未解决 blocker）、`unreported_or_unavailable`（保留原文的参考文献/公式/署名/范围外段等约定）、`human_takeover`、`change_log`（含逐条修订覆盖记录）与 `files`（字节数+SHA-256）；`status=success` 需满足覆盖率 100% 且无 critical/high，否则自动降级 `partial/unable`；`result_check.py` 按 `case.json` 的 `output_contract` 核验字段齐全，案例特有字段经 `work/result_extra.json` 注入。`bilingual.md/tsv/html` 供人读与打印，HTML 自包含可离线筛选/搜索。

### 输入输出

- **输入**：`/input/case.json`、`/input/task.md`、论文材料（PDF/DOCX/HTML/TXT/MD/TeX/JSON 页文本）；`case.json` 显式引用的次要材料（附录/补充表）自动顺延追加，子目录递归发现；`case.json` 内嵌术语表自动种子到 `work/glossary.csv`；审校模式可再传入已有译文（带 `[Sxxx]` 的 Markdown、JSONL、TSV/CSV 或按段文本）。
- **中间产物**（`/app/work`）：`raw_pages.json`、`segments.jsonl`、`source_numbered.md`、`segmentation_report.json`、`glossary_candidates.csv`、`glossary.csv`、`glossary.locked.json`、`batches/batch_XXX.md`、`translations/part_XXX.jsonl` + `fix_XXX.jsonl`、`qa/{qa_report.json,qa_summary.md,fix_queue.jsonl,uncertainties.jsonl}`、可选 `scope.json`、`result_extra.json`、`change_log.jsonl`。
- **最终产物**（`/app/output`）：`result.json`、`bilingual.md`、`bilingual.tsv`（含句级对齐列）、`bilingual.html`、`glossary_final.csv`、`qa_summary.md`、`qa_report.json`、`uncertainties.json`、`source_segments.json`、`manifest.json`。
- **依赖**：Python 3.9+ 标准库（DOCX 用 zip+XML、HTML 用 html.parser）；PDF 抽取自动尝试 `pdfplumber → PyMuPDF → pypdf → pdftotext`，均不可用时按异常表转入 OCR 回退（使用环境 `ocr-tool`/tesseract/渲染页识别后写回文本）。
- **适用条件**：整篇/章节/段落翻译、术语约束翻译、译文核验与修订、其他语言对（`--source-lang/--target-lang`）。不适用：无文字层且无法 OCR、加密/损坏文件、要求脱离原文的改写/摘要——这些会走 `unable/partial` 并说明原因，不编造内容。

### 文档与复用（生态贡献）

- `SKILL.md`：触发条件、边界、逐命令流程、**12 类异常处理表**（扫描件/无文字层、损坏文件、双栏错位、图标签、公式图、残缺混杂、范围裁剪、已有译文、术语冲突、非中英语言对、预算耗尽、超短输入）、output_contract 适配、审校模式、复用与新语言支持。
- `references/`：`PROTOCOL.md`（分段/术语/核验规则、公式、阈值、审计字段）、`TRANSLATION_RULES.md`（术语/数字/引用/公式/表格/否定限定/句级对齐/存疑/JSONL 的完整译者规范）、`OUTPUT_CONTRACT.md`（`result.json` 字段与状态机）、`CASE_ADAPTATION.md`（全文/复杂 PDF/审校三种案例形态与预算降级）、`SCORING_ALIGNMENT.md`（评分映射与自测记录）、`BENCHMARKS.md`（错误注入/消融/两案例对照/规模实测）。
- `tests/`：`benchmark.py`（14 类错误注入 + 9 个检查族消融，独立临时目录运行）、`benchmark_report.md/.json`（实测：14/14 召回、0 误报、语义等价公式 0 误报）。
- `assets/`：`glossary_seed.csv`（24 条通用学术词种子，可选、须按领域删改）、`cue_lexicon.json`（六组线索词表，可扩展其他目标语言）。
- `LICENSE`（MIT）、`CHANGELOG.md`（v1.0.0 → v1.1.0 变更记录）。
- `templates/`：术语表模板、单段译文 JSONL 示例、`result_extra.json` 示例、人工变更日志示例。
- 复用：换学科不改脚本，只换术语表；`verify.py` 可独立作为任意译文的质量门（`--disable-checks` 用于消融）；`scope.py`、`import_translation.py` 支持只译部分章节与修订已有译文；`tests/benchmark.py` 可作回归测试。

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
| **句级对齐（多句段）** | **0/6**（无 `sentences`） | **6/6 对齐** | **+6/6** |
| **段级译法依据 notes** | **0/9** | **9/9** | **+9/9** |
| 数字/引用保留率 | 100% / 100% | 100% / 100% | 持平 |
| Gate | **FAIL**（7 blockers + 10 review flags） | **PASS**（0 / 0） | 交付门槛由不达标变达标 |
| 规则检查+渲染+打包耗时 | — | 约 **1.3 秒**（本机 Python 3.13，9 段，不含翻译） | 可忽略的固定开销 |

诚实说明：节选较短且为摘要/引言，基线在数字/引用上没有出错；差异集中在术语一致性。更长、术语更密、含公式/图表交叉引用的真实论文是下文反例测试覆盖的场景。以上数字可用 `examples/demo_comparison.md` 的命令逐项复算。

### 2) 同口径第二案例：Attention 摘要 + 3.1 节（274 词，3 段，含标题、公式、引用）

- 公开论文 arXiv:1706.03762 节选（自测案例，非正式案例）；17 条锁定术语（`sequence transduction→序列转导`、`state-of-the-art→最先进的`、`constituency parsing→成分句法分析` 等）。
- 基线 vs 本 Skill 流程（同一术语表与同一检查器复算）：

| 指标 | 基线直译 | 本 Skill 流程 | 变化 |
|---|---|---|---|
| 术语一致率 | 15/20 = **75.0%**（5 处禁用译名） | 20/20 = **100%** | **+25.0pp** |
| 术语阻塞项（high） | 5 | 0 | −5 |
| 句级对齐 | 0/2（无 `sentences`） | **2/2** | +2/2 |
| notes 覆盖 | 0/3 | **3/3** | +3/3 |
| 数字/引用/公式保留率 | 100%/100%/100% | 100%/100%/100% | 持平（`N = 6`、`d = 512`、`3.5`、`28.4`、`41.8`、`[11]`、`[1]`、`LayerNorm(x + Sublayer(x))` 均保留） |
| Gate | **FAIL**（5 blockers） | **PASS**（0/0） | — |

该案例还验证一个真实误报修复：锁定译名“可并行化”包含禁用词“并行化”、锁定译名“成分句法分析”包含“句法分析”、锁定译名“嵌入层”包含“嵌入”、锁定译名“多头自注意力机制”包含“多头自注意力”——v1.0 会把它们判为 `mixed_forbidden`，v1.1 在匹配禁用变体前先遮蔽锁定译名与允许变体，误报归零（术语一致率由 80% 恢复为 100%）。

### 3) 错误注入基准与消融（`tests/benchmark.py`，可复算）

- 语料：示例 9 段 + 2 个合成段（覆盖 `$x_i$`、`Fig. 2`/`Table 1`/`Eq. (3)`/`[12]`、否定/让步/推测、3 句对齐）。
- 干净语料 Gate **PASS、0 issues、0 误报**；语义等价公式 `$x_i$`→`$x_{i}$` **0 误报**（v1.0 会 critical 误杀）。
- 14 类单错误注入（术语禁用/缺失、数字缺失/改写、引用缺失、公式缺失、交叉引用改写、空句、句数组数量不符、整句留英文、否定丢失、推测丢失、notes 缺失、整段未译）：**14/14 检出 = 100%**。
- 消融（`verify.py --disable-checks`）：逐个关闭 terms / numbers / citations / crossrefs / formulas / sentence / notes / cues / untranslated 九个检查族，对应注入召回全部由 **100% → 0%**（量化每个机制不可替代）。
- 逐项结果与代码见 `tests/benchmark_report.md`、`references/BENCHMARKS.md`。

### 4) 规模、结构与异常样本实测（公开论文，仅本地验证、不提交其译文）

- **BERT（16 页双栏 PDF，arXiv:1810.04805v2）**：`extract_pdf.py` 64,381 字符、无低文字页；`segment.py` 390 段（可译 231 段 / 8,709 词；`figure_label` 94、`reference` 55、`heading` 19、`caption` 13、`table` 10、`equation` 1；跨页/跨栏接续 48 处）；图内矢量标签不污染正文与章节。
- **Attention（15 页双栏 PDF，arXiv:1706.03762v5）**：39,440 字符；171 段（可译 112 段 / 4,948 词；`heading` 23 无数字碎片伪标题、`caption` 7、`table` 6、`equation` 5、`footnote` 1；剔除重复页眉页脚 14；接续 39 处）；`Table 2 summarizes…` 不再误判题注，`512 512`/`128 128` 等数字碎片不再成 heading，会议脚注不再混入摘要。
- **兼容与异常**：无标题节选首段不再误判为 metadata（自测两案例均为无标题节选）；DOCX/HTML 可抽取；嵌套子目录材料可发现；`case.json` 引用的 `materials/appendix.docx` 自动追加；`case.json` 内嵌术语表自动种子；`bilingual.md` 回读 9/9 逐字一致；`fix_001.jsonl` 覆盖进 `change_log`；JSONL 容错（BOM/代码围栏/数组/别名字段）通过。
- **审校闭环效率**：把基线稿当草稿导入，1.3 秒内产出 `qa_report`/`fix_queue`：9 个问题段（P0 5、P1 4），4 个禁用术语段自动给出 `auto_patch_preview`（`表征→表示`），其余 3 个 `token` 留英文段给出定点提示；只需写变更段重跑 finalize。

### 5) 评分维度自查与诚实声明

- 对照表见 `references/SCORING_ALIGNMENT.md`（实际效果 40 / 使用增益 25 / 创新增益 15 / 可靠体验 10 / 生态贡献 10 逐项映射到产物与复算方式）；基准与消融见 `references/BENCHMARKS.md`。
- 平台 3 个固定案例及其白板/得分由评测方提供；本提交不含、也无法预先读取其正式答案。示例与自测只证明流程可运行、指标可复算、示例上有真实改善，**不代表平台正式成绩**；正式表现以平台运行与评审为准。
- **GitHub 公开链接**：已提供公开仓库 **https://github.com/Bitviwa/paper-translation-evidence**（`GITHUB_URL.txt` 位于提交根目录，第一行为仓库链接，第二行为 `SKILL.md`）；仓库包含本提交全部文本文件（v1.1 已同步更新），已用未登录访问核验可打开并看到作品。
- 已知限制：PDF 抽取对无框线表格（booktabs）、合并单元格表格、跨页表头、small caps、图内公式仍可能丢失部分行列结构（网格表格已按矩阵重建，其余按 `table` 文本块保留数值与约序）；线索词/长度比/重复检测为启发式复核提示（可能漏报/误报）；段落/句切分对特殊标点（公式内句点、缩写）存在边界；Gate PASS 表示规则层无阻断项，不等同于出版级人工终审。以上均写入 `references/PROTOCOL.md` 与每次运行的 `result.json.limitations`。
