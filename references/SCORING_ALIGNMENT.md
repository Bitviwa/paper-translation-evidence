# 评分维度对照与自测记录（SCORING_ALIGNMENT）

本文件把题目评分维度映射到本提交的具体产物与可复算证据，并如实记录本地自测方法与结果（**自测不是平台正式成绩；示例节选不是平台固定案例**）。

## 1. 维度 → 产物/证据映射

| 维度（分值） | 评分点 | 对应产物 / 机制 | 复核方式 |
|---|---|---|---|
| 实际效果（40） | 任务完成度 15 | 全流程：`prepare → glossary → plan → 译文 → finalize`；固定案例按 task.md 输出双语/结果；`result.json.outputs` 列出全部产物 | 在 `/app/output` 检查 `bilingual.md/html/tsv`、`result.json`；对比 `coverage.rate` |
| | 结果正确性 15 | 锁定术语强制逐字使用（`glossary.py lock/check`）；数字/引用/交叉引用/公式多重集比对；否定/限定/因果线索复核；译者规则明确禁止改写/强化/摘要 | `qa_report.json` 各 retention 指标；`fix_queue.jsonl` 逐段修复依据；`evidence.translation_basis` 译法依据 |
| | 结果完整性 5 | 段类型矩阵覆盖标题/摘要/正文/小节标题/图注/表注/表格文本/公式/参考文献/署名；`coverage.rate=1` 才可 `success`；`unreported_or_unavailable` 列明按约定保留原文的类别与数量 | `segmentation_report.json.counts_by_type`、`result.json.counts` |
| | 结果可核验性 5 | 稳定段号 `Sxxx` + 定位 `p.X · §节 · ¶n`；`source_sha1`/`translation_sha1`；`manifest.json` SHA-256；`evidence` 自动带 locator/quote/术语定位 | 抽查 `bilingual.tsv` 定位列与 `result.json.evidence`；重跑脚本复算指标 |
| 使用增益（25） | 质量增益 15 | 同篇同术语口径下，基础直译 vs 本 Skill 流程的对照（见 §2）：术语一致率 80.6%→100%，blockers 7→0；术语/引用/公式/否定限定均有确定性检查 | `examples/demo_comparison.md` 与复算命令 |
| | 效率增益 5 | 一条命令 prepare（抽取+分段+候选）；一条命令 finalize（合并+3 类检查+渲染+result+合同校验，本机 0.41 秒/9 段示例）；批次包自包含（术语+前文锚点+规则），无需每批重读全文；`fix_001.jsonl` 只重译问题段 | 计时可复现；批次包大小 ~10KB/650 词；`merge_batches.py` 可每 3–4 批增量查缺 |
| | 增益可验证性 5 | 所有指标由 `verify.py/glossary.py` 从输入文件复算，无人工打分；基线/流程同一术语表同一检查器；对照文件给出逐项数值与命令 | `examples/demo_comparison.md`、`work_baseline/` 复算步骤 |
| 创新增益（15） | 新增能力 5 | ① 术语表锁定版本化 + 全篇逐段回填检查（禁用变体/允许变体/大小写/复数）；② 图注上方矢量图标签自动隔离为 `figure_label`，避免图内文字污染译文；③ 列感知 PDF 抽取 + 跨页/跨栏段落自动接续（带 flags 记录）；④ 章节/段落范围裁剪与覆盖率联动；⑤ 修订覆盖层 `fix_XXX.jsonl` 自动进 `change_log` | `scripts/` 对应实现；`segmentation_report.cross_page_or_column_merges/figure_labels_marked`；`result.json.change_log` |
| | 方法改进 5 | “先锁定后翻译、再机器核验、再定点回修”的闭环；每批任务包注入本批命中术语 + 前文锚点；核验按严重级区分阻塞项与复核提示；合同字段通过 `result_extra.json` 解耦适配不同案例 | `references/PROTOCOL.md`、`references/CASE_ADAPTATION.md`、`qa_summary.md` |
| | 创新证据 5 | 基线 vs Skill 对照（术语一致率/阻塞项）；反例单元测试：术语违规、数字缺失、引用缺失、公式改写、漏译、整段未译、推测语气丢失、重复文本均被检出（见 §3）；16 页 BERT 论文实测分段/规划（不提交正式译文，仅作能力测试） | §2/§3 与方法文档；可本地复现 |
| 可靠体验（10） | 调用与易用性 3 | `SKILL.md` 含合法 YAML frontmatter、触发词、边界、逐命令流程；`examples/demo_commands.md` 可完整跑通；`README.md` 面向人类；`prepare/finalize` 一键化 | 从 `SKILL.md` 第 4 节照做可复现示例 |
| | 运行稳定性 4 | 纯标准库 + 编码/换行统一（UTF-8/LF）；抽取四后端回退；JSONL 容错（BOM/代码围栏/数组/别名）；重复运行幂等（确定性分段、锁定版本哈希、覆盖层顺序确定）；缺译/空译不崩溃而是报告 | 反例测试与多轮 finalize；`merge_report.json` |
| | 异常处理 3 | `SKILL.md §5` 12 类异常表：无文字层/OCR、损坏文件、双栏错位、图标签、公式图、残缺混杂、范围裁剪、已有译文、术语冲突、非中英语言对、预算耗尽、超短输入；状态四值 + `unable/partial` 诚实降级 + `human_takeover` 定位 | 异常分支实现：`extract_pdf.py` 退出码 2、`prepare_status.json`、`scope.py`、`import_translation.py`、`build_result.py` 状态机 |
| 生态贡献（10） | 文档完整性 3 | `SKILL.md` + `README.md` + `references/` 四份（规则/契约/协议/适配）+ `SUBMISSION.md`；写清依赖、输入要求、术语表格式、段号/对齐约定、未译标注规则、限制与维护 | 文件清单见 `README.md` |
| | 资源可复用性 4 | 14 个脚本（含公共库）可在新学科文献直接复用（只换术语表）；`assets/glossary_seed.csv` 种子、`cue_lexicon.json` 词表、`templates/` 模板；`verify.py` 可独立作为任意译文质量门；换语言对参数化；`SCORING_ALIGNMENT.md` 可作验收集 | 复制 `submission/` 到 `/skills/weekly-skill` 即可在任意 `/input` 运行；`examples/demo_commands.md` |
| | 分享推广价值 3 | 最小调用示例（标注“示例”）、基线对照、反例测试、HTML 对照页（可离线打开/打印/筛选）；方法不依赖特定模型或私有 API；`README.md` 提供分享与二次开发说明 | `examples/`、`bilingual.html` |
| GitHub 公开链接（+5） | 链接有效 | 已提供公开仓库 **https://github.com/Bitviwa/paper-translation-evidence**（提交根目录 `GITHUB_URL.txt` 第一行写仓库链接、第二行写 `SKILL.md`）；仓库含全部提交文件，已用未登录访问核验可打开并看到作品 | 直接访问仓库首页与 `SKILL.md` / `SUBMISSION.md` |

## 2. 对照自测（示例节选，非正式案例）

- 输入：`examples/demo_input.txt`（BERT 摘要 + 第 1 节前 4 段；公开论文 arXiv:1810.04805 节选，约 598 词；9 个可译段）。
- 术语口径：`examples/demo_glossary.csv`（15 条，版本 `g1-21850d40`），两种条件使用**同一术语表**评分。
- 条件 A（单次直译基线）：一次成稿的流畅学术中文，不注入锁定术语表、不做机器核验与回修。
- 条件 B（本 Skill 流程）：锁表 → 批次包 → 译文 → `finalize` 机器核验（`coverage/glossary/numbers/citations/crossrefs/formulas/cues/length`）→ Gate 校验。
- 复算命令（在 `work_baseline/` 与 `work_demo/` 上）：
  `python scripts/glossary.py check --segments … --glossary … --translations … --out …` 与 `python scripts/verify.py --segments … --translations … --glossary … --out-dir …`。

| 指标 | 基线直译 | 本 Skill 流程 | 变化 |
|---|---|---|---|
| 段落覆盖 | 9/9 (100%) | 9/9 (100%) | 持平（示例较短且基线完整翻译） |
| 术语一致率（段-术语对） | 29/36 = **80.6%** | 36/36 = **100%** | **+19.4 个百分点** |
| 术语相关阻塞项（critical/high） | 7（禁用译名 4、术语未译 3：`representation→表征`、`token` 保留英文） | 0 | −7 |
| 数字/引用/交叉引用/公式保留率 | 100% / 100% / — / — | 100% / 100% / — / — | 持平（短节选未含公式/图表交叉引用；见 §3 反例测试） |
| 机器核验 Gate | FAIL | **PASS** | 需一轮术语回填才能交付 |
| 机器总耗时（合并+检查+渲染+result+校验，不含翻译） | — | 约 0.41 秒（本机 Python 3.13） | 规则检查可忽略不计 |

说明：示例节选较短且均为摘要/引言，基线在数字与引用上未出错；差异集中在术语一致性。换到更长、含公式/图表交叉引用/否定限定的真实论文时，基线类错误由 §3 的核验机制捕获。`examples/demo_comparison.md` 记录同一数据与命令。

## 3. 反例单元测试（合成样例）

以 9 段示例译文为底稿人为注入错误，再以合成段落测试公式/引用/交叉引用/否定/限定：

| 注入/测试 | 期望检出 | 实测结果 |
|---|---|---|
| S003 将 `微调` 改为 `精调`、删除一条作者-年份引用 | 术语违规 + 引用缺失 | 检出 `fine-tuned` 术语未命中（`term_missing`）；引用删除导致 `citation_missing` 与对应年份 `number_missing` |
| S004 删除 `80.5%`、把 `93.2` 改为 `93.1` | 数字缺失 + 多出数字 | 检出 `number_missing: 80.5%, 93.2` 与 `number_extra: 93.1` |
| S006 将 `词元` 改为禁用译名 `标记`、整段引用删除 | 术语禁用 + 引用/年份缺失 | 检出 `token` 术语违规、`citation_missing`（2015/2018a/2018）、年份 `number_missing` |
| S008 删除 `可能`、删弱 `只能`、删 `因为` | 语气/限定/因果复核提示 | 检出 `hedging_unmarked`（may）；限定因同段别处出现“局限”被段级线索命中而**未报**（已知局限：段级启发式）；因果线索该段原文无 because 故不适用 |
| S009 整段不译 | 覆盖缺失（critical） | 检出 `missing_translation`，Gate FAIL |
| 合成句：`Fig. 2`、`Table 1`、`Eq. (3)`、`[12]`、`[1–3]`、`$E = mc^2$`、`not`、`may`、`(Smith et al., 2020)` | 引用/公式/否定/推测/未翻译 | 译文去掉公式定界符、`[1–3]`、`(Smith et al., 2020)`、`not`/`may` 后：检出 `formula_missing_or_altered`（critical）、`citation_missing`（cite:1/2/3、citey:2020）、`number_missing`（2020）、`negation_unmarked`、`hedging_unmarked`、`likely_untranslated`；`number_extra`（公式定界符丢失后 `mc^2` 的 2 被当普通数字） |
| 合成整段未翻译（保留英文长句） | 疑似未翻译（high） | 检出 `likely_untranslated`（功能词 10/21，48%） |

反例说明核验器对“硬错误”（术语、数字、引用、公式、漏译）为阻塞级，对语义/语气类为复核提示级；段级线索词启发式有漏报/误报可能，文档与 `result.json.limitations` 已声明，并保留人工复核入口。

## 4. 规模与稳定性实测（非正式译文）

- 16 页双栏公开论文（BERT，arXiv:1810.04805v2，仅本地测试，不提交其中译文）：`extract_pdf.py` 抽取 64,391 字符、无低文字页；`segment.py` 得 420 段（可译 250 段、约 8,758 词；`figure_label` 107、`reference` 60、`caption` 13、`table` 17、`equation` 1、`heading` 25、跨页/跨栏接续 36 处）；`plan_batches.py --max-words 650 --max-batches 28` 规划 14 批（567–650 词/批，任务包 10–11KB/批），远低于 28 批上限与 64 次请求预算。
- 同一论文上的图区清理：图 1/图 2 的矢量标签由 40+ 个碎片统一标为 `figure_label` 并排除出翻译与章节追踪；图注跨块续行合并为完整图注；`2.3`/`3 BERT`/`3.2` 等章节标题正确识别。
- 纯文本/Markdown 输入路径、JSONL 容错、修订覆盖（`fix_001.jsonl` → `change_log` 记录旧/新文件与内容变更）、`bilingual.md` 回读（9/9 段译文逐字一致）均已实测通过。

## 5. 诚实声明

- 平台 3 个固定案例及其白板由评测方提供；本提交不含、也无法预先读取其正式答案或正式得分。
- 本地自测仅证明流程可运行、证据可复算、示例对照有改善；正式案例上的表现需以平台运行与评审为准。
- 已知限制见 `references/PROTOCOL.md §5` 与每次运行的 `result.json.limitations`。
