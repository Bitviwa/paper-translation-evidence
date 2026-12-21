# 评分维度对照与自测记录（SCORING_ALIGNMENT）

本文件把题目评分维度映射到本提交的具体产物与可复算证据，并如实记录本地自测方法与结果（**自测不是平台正式成绩；示例节选不是平台固定案例**）。

## 1. 维度 → 产物/证据映射

| 维度（分值） | 评分点 | 对应产物 / 机制 | 复核方式 |
|---|---|---|---|
| 实际效果（40） | 任务完成度 15 | 全流程：`prepare → glossary → plan → 译文 → finalize`；固定案例按 task.md 输出双语/结果；`result.json.outputs` 列出全部产物 | 在 `/app/output` 检查 `bilingual.md/html/tsv`、`result.json`；对比 `coverage.rate` |
| | 结果正确性 15 | 锁定术语强制逐字使用（`glossary.py lock/check`，禁用变体遮蔽后匹配避免子串误报）；数字/引用/交叉引用/公式多重集比对（公式等价归一化）；句级对齐空句/数量不符/整句未译拦截；否定/限定/因果线索复核；译者规则明确禁止改写/强化/摘要 | `qa_report.json` 各 retention 与 `sentence_alignment`/`notes_coverage`；`fix_queue.jsonl` 逐段修复依据与 `auto_patch_preview`；`evidence.translation_basis` 逐段译法依据+句对 |
| | 结果完整性 5 | 段类型矩阵覆盖标题/摘要/正文/小节标题/图注/表注/表格文本（网格表格矩阵重建）/公式/脚注/参考文献/署名；逐句覆盖（多句段必须等长 `sentences`，空句 critical）；`coverage.rate=1` 且 Gate PASS 才可 `success`；`unreported_or_unavailable` 列明保留原文类别 | `segmentation_report.json.counts_by_type`、`result.json.counts`、`qa_report.metrics.sentence_alignment` |
| | 结果可核验性 5 | 稳定段号 `Sxxx` + 定位 `p.X · §节 · ¶n` + 句级对齐；`source_sha1`/`translation_sha1`；`manifest.json` SHA-256；`evidence` 逐段带 locator/quote/notes/`sentence_pairs`（notes 缺失仍有基础依据） | 抽查 `bilingual.tsv`/`bilingual.md` 句对照与 `result.json.evidence`；重跑脚本复算指标 |
| 使用增益（25） | 质量增益 15 | 两篇论文节选同术语口径对照（见 §2）：BERT 节选术语 80.6%→100%、blockers 7→0、句对齐 0/6→6/6、notes 0/9→9/9；Attention 节选 75.0%→100%、blockers 5→0；错误注入 14/14 召回、等价公式 0 误报 | `examples/demo_comparison.md`、`references/BENCHMARKS.md`、`tests/benchmark.py` |
| | 效率增益 5 | 一条命令 prepare（递归材料/多材料+抽取+分段+句切分+候选）；一条命令 finalize（合并+术语/译文核验+渲染+result+合同校验，本机 1.3 秒/9 段示例）；批次包自包含（术语+前文锚点+规则+源句切分），无需每批重读全文；`fix_001.jsonl` 只重译问题段，禁用术语带替换预览 | 计时可复现；`plan_batches` 预算估算 `estimated_requests`；`merge_batches.py` 可增量查缺 |
| | 增益可验证性 5 | 所有指标由 `verify.py/glossary.py` 从输入文件复算，无人工打分；基线/流程同一术语表同一检查器；`tests/benchmark.py` 一键复算错误召回与消融；对照文件给出逐项数值与命令 | `examples/demo_comparison.md`、`references/BENCHMARKS.md`、`tests/benchmark_report.md` |
| 创新增益（15） | 新增能力 5 | ① 句级双语对齐与漏句门禁（`sentences` 等长校验 + 空句 critical + 整句留英文 high + 句对渲染/证据）；② 术语表锁定版本化 + 全篇回填（遮蔽后禁用匹配修复子串误报）+ `auto_patch_preview`；③ 公式语义等价归一化（`x_{i}≡x_i` 等不再误杀）；④ 网格表格矩阵重建与表格块保留、图标签隔离、跨页/跨栏接续；⑤ `output_contract` 8 形态解析、DOCX/HTML/多材料、内嵌术语表种子、无标题节选处理；⑥ 修订覆盖层进 `change_log` | `scripts/` 实现；`tests/benchmark_report.md`；`result.json.change_log`；`references/BENCHMARKS.md` |
| | 方法改进 5 | “先锁定后翻译、再机器核验、再定点回修”的闭环；每批任务包注入本批命中术语 + 前文锚点 + 源句切分；核验按严重级区分阻塞项与复核提示；`--disable-checks` 支持消融量化各机制；合同字段通过 `result_extra.json` 解耦 | `references/PROTOCOL.md`、`references/CASE_ADAPTATION.md`、`qa_summary.md` |
| | 创新证据 5 | 两个案例同口径对照；**14/14 错误注入召回、0 误报、9 检查族消融全部 100%→0%**；BERT/Attention 两篇 15–16 页双栏论文分段结构实测（见 §3/§4 与 `references/BENCHMARKS.md`） | `tests/benchmark.py` 一键复算；§2–§4 |
| 可靠体验（10） | 调用与易用性 3 | `SKILL.md` 顶部新增“最短路径”摘要、合法 YAML frontmatter、触发词、边界、逐命令流程；`examples/demo_commands.md` 可完整跑通；`README.md` 面向人类；`prepare/finalize` 一键化 | 从 `SKILL.md` 最短路径照做可复现示例 |
| | 运行稳定性 4 | 纯标准库 + 编码/换行统一；抽取四后端回退 + DOCX/HTML/多材料；JSONL 容错（BOM/围栏/数组/别名/`sentences`）；`--request-budget` 自动限制批数；重复运行幂等；缺译/空译不崩溃而是报告 | `tests/benchmark.py`、多轮 finalize、`merge_report.json` |
| | 异常处理 3 | `SKILL.md §5` 异常表（含新增“无标题节选/摘要直入”）：无文字层/OCR、损坏文件、双栏错位、图标签、公式图、残缺混杂、范围裁剪、已有译文、术语冲突、非中英语言对、预算耗尽、超短输入、无标题节选；状态四值 + `unable/partial` 诚实降级 + `human_takeover` | 异常分支实现：`extract_pdf.py` 退出码 2、`prepare_status.json`、`scope.py`、`import_translation.py`、`build_result.py` 状态机；本地实测无标题节选/DOCX/嵌套材料 |
| 生态贡献（10） | 文档完整性 3 | `SKILL.md` + `README.md` + `references/` 五份（规则/契约/协议/适配/基准）+ `SUBMISSION.md` + `CHANGELOG.md` + `LICENSE`；写清依赖、输入要求、术语表格式、段号/句级对齐约定、未译标注规则、限制与维护 | 文件清单见 `README.md` |
| | 资源可复用性 4 | 14 个脚本（含公共库）可在新学科文献直接复用（只换术语表）；`assets/` 种子与线索词表、`templates/` 模板、`tests/benchmark.py` 回归基准；`verify.py` 可独立作为任意译文质量门；换语言对参数化；`SCORING_ALIGNMENT.md` 可作验收集 | 复制 `submission/` 到 `/skills/weekly-skill` 即可在任意 `/input` 运行；`examples/demo_commands.md` |
| | 分享推广价值 3 | 最小调用示例（标注“示例”，含句级对齐示例译文）、两案例基线对照、错误注入/消融基准、可复算报告、HTML 句级对照页（离线/打印/筛选）；方法不依赖特定模型或私有 API；`LICENSE`（MIT）与 `CHANGELOG.md` | `examples/`、`bilingual.html`、`tests/`、`references/BENCHMARKS.md` |
| GitHub 公开链接（+5） | 链接有效 | 已提供公开仓库 **https://github.com/Bitviwa/paper-translation-evidence**（提交根目录 `GITHUB_URL.txt` 第一行写仓库链接、第二行写 `SKILL.md`）；仓库含全部提交文件，已用未登录访问核验可打开并看到作品 | 直接访问仓库首页与 `SKILL.md` / `SUBMISSION.md` |

## 2. 对照自测（两篇公开论文节选，非正式案例）

两种条件使用同一术语表、同一检查器（`glossary.py check` + `verify.py`）复算；基线为不注入锁定术语、无 `sentences`/`notes`、不做核验回修的一次成稿。

| 指标 | BERT 节选基线 | BERT 节选+Skill | Attention 节选基线 | Attention 节选+Skill |
|---|---|---|---|---|
| 规模 | 598 词 / 9 段 / 6 多句段 | 同左 | 274 词 / 3 段 / 2 多句段 | 同左 |
| 术语一致率（段-术语对） | 29/36 = **80.6%** | 36/36 = **100%** | 15/20 = **75.0%** | 20/20 = **100%** |
| 术语阻塞项（high） | 7（禁用 4、缺失 3） | **0** | 5（禁用 5） | **0** |
| 句级对齐（多句段） | 0/6 | **6/6** | 0/2 | **2/2** |
| notes 覆盖 | 0/9 | **9/9** | 0/3 | **3/3** |
| 数字/引用/公式保留率 | 100%/100%/— | 100%/100%/— | 100%/100%/100% | 100%/100%/100% |
| Gate | FAIL | **PASS** | FAIL | **PASS** |

复算：`examples/demo_comparison.md`（BERT，含基线文件）；Attention 节选自测脚本与数据保留在工作区 `experiments/`（非提交内容，仅用于核对报告数字）。详细记录见 `references/BENCHMARKS.md §2`。

## 3. 错误注入基准与消融（`tests/benchmark.py`）

| 项目 | 实测 |
|---|---|
| 干净语料（9 段示例 + 2 合成段） | Gate PASS，0 issues，0 误报 |
| 语义等价公式 `$x_i$`→`$x_{i}$` | 0 误报（v1.0 曾 critical 误杀） |
| 14 类单错误注入 | **14/14 检出 = 100%**：term_forbidden、term_missing、number_missing、number_altered、citation_missing、formula_missing、crossref_altered、sentence_missing、sentence_alignment_mismatch、sentence_untranslated、negation_unmarked、hedging_unmarked、notes_missing、segment_untranslated |
| 消融（`--disable-checks` 逐族关闭） | terms / numbers / citations / crossrefs / formulas / sentence / notes / cues / untranslated 九个检查族，对应召回全部 **100% → 0%** |
| 级别 | 术语/数字/引用/公式/漏句/未译为 critical/high 阻塞；交叉引用、线索词、notes 缺失为 medium/low 复核提示（仍被检出并进修复队列） |

逐项表见 `tests/benchmark_report.md`；复跑约 15 秒：`python3 tests/benchmark.py --out-dir /tmp/pt_bench`。

另做人工反例验证（v1.0 已发现并记录）：段级线索检查可能被同段别处同字词误命中而漏报（已知启发式边界）；整句漏译在 v1.0 会通过 Gate（长度比 1.30 仍过阈值），v1.1 由 `sentence_missing`/`sentence_alignment_mismatch` 拦截。

## 4. 规模、结构与异常样本实测（非正式译文）

- BERT（16 页双栏 PDF）：64,381 字符；390 段（可译 231 段 / 8,709 词；figure_label 94、reference 55、heading 19、caption 13、table 10、equation 1；跨页/跨栏接续 48）。
- Attention（15 页双栏 PDF）：39,440 字符；171 段（可译 112 段 / 4,948 词；heading 23、caption 7、table 6、equation 5、footnote 1；剔除重复页眉页脚 14；接续 39）。
- 兼容性：无标题节选、DOCX、HTML、嵌套子目录材料、`case.json` 收录的次要材料追加、内嵌术语表种子、`bilingual.md` 回读 9/9、修订覆盖 `change_log`、JSONL 容错均已实测通过。

## 5. 诚实声明

- 平台 3 个固定案例及其白板由评测方提供；本提交不含、也无法预先读取其正式答案或正式得分。
- 本地自测仅证明流程可运行、证据可复算、示例对照有改善；正式案例上的表现需以平台运行与评审为准。
- 已知限制见 `references/PROTOCOL.md §5` 与每次运行的 `result.json.limitations`。
