# paper-translation-evidence：可核验的科研文献翻译 Skill

> 面向 Agent（同时可被人类直接使用）的文献翻译工作流：**术语锁定 × 段落对齐 × 机器可核验**。
> 输入一篇论文（PDF/DOCX/HTML/TXT/MD/TeX，可含多份材料）或已有译文，输出段号可回指原文的双语对照稿、术语使用报告、核验修复队列与结构化 `result.json`。

- 版本：v1.1.0（`SKILL.md` / `scripts/` / `references/` 同版本；变更见 `CHANGELOG.md`）
- 运行依赖：Python 3.9+ 标准库（无第三方必需依赖）；PDF 抽取自动尝试 `pdfplumber → PyMuPDF(fitz) → pypdf → pdftotext`，均不可用时转入 OCR 回退
- 主入口：`SKILL.md`（Agent 加载）；评测约定安装路径 `/skills/weekly-skill`

## 快速开始（评测环境）

```bash
SKILL=/skills/weekly-skill

# 1) 一键准备：读 case.json/task.md、定位论文、抽取、分段、术语候选
python3 $SKILL/scripts/prepare.py --case /input/case.json --task /input/task.md --work /app/work

# 2) 建立术语表（参考 /app/work/glossary_candidates.csv 与题面约束）后锁定
python3 $SKILL/scripts/glossary.py lock --csv /app/work/glossary.csv --out /app/work/glossary.locked.json

# 3) 规划批次（每个批次包自包含：规则 + 锁定术语 + 前文锚点 + 待译段落）
python3 $SKILL/scripts/plan_batches.py --work /app/work --target-lang zh --max-words 650 --max-batches 28

# 4) 逐批翻译：按 /app/work/batches/batch_XXX.md 写入 /app/work/translations/part_XXX.jsonl
#    多句段必须带 sentences 数组（长度=源句数、逐句对应）；notes 必填

# 5) 一键合并→核验→渲染→result.json→合同检查
python3 $SKILL/scripts/finalize.py --case /input/case.json --work /app/work --out /app/output
#    若 Gate FAIL：按 /app/work/qa/fix_queue.jsonl 把修订写入 /app/work/translations/fix_001.jsonl 后重跑
```

完整步骤、边界与异常处理见 `SKILL.md`；方法公式与阈值见 `references/PROTOCOL.md`；案例适配见 `references/CASE_ADAPTATION.md`。
本地最小示例（**示例，非正式案例**）见 `examples/demo_commands.md`，全部示例文件均标注“示例”。

## 它解决什么问题

科研论文翻译不只是“通顺”：
- **术语稳**：同一术语在标题、摘要、正文、图注、结论中必须同一译名——本 Skill 把术语表**锁定并版本化**，每批强制注入，译后用脚本逐段回填检查（含禁用变体、允许变体、大小写/复数规则），并给出术语一致率。
- **段落全**：PDF 双栏、跨页、跨栏、图内矢量标签、页眉页脚都会让常见翻译漏段/错位——本 Skill 做列感知抽取、页眉页脚剔除、跨页/跨栏接续合并、图标签隔离（`figure_label`）、稳定段号 `Sxxx` 与定位 `p.X · §节 · ¶n`，并以覆盖率（缺失即 critical）卡住 Gate。
- **关系准**：数字/单位、文献引用、交叉引用、行内公式用确定性规则比对；否定、推测、因果、转折、限定用双语线索词表做段级复核提示；术语/数字/引用/公式缺失为阻塞项。
- **可核验**：每段译文带定位、译法依据（notes）与显式存疑标注 `〔…〕`；`result.json` 自动生成证据链（抽取统计、章节定位、跨页接续记录、术语使用证据、QA 指标、译法依据）、不确定性清单、人工接管位置与变更日志；`manifest.json` 提供文件 SHA-256。
- **诚实交付**：只有覆盖率 100% 且无 critical/high 问题才可 `status=success`；否则自动 `partial/unable` 并在 `uncertainty`/`human_takeover` 列明未解决段号与原因。

## 目录结构

```
SKILL.md                     Agent 主入口（YAML frontmatter + 流程 + 异常表）
README.md                    本文件（人类使用/复用/维护）
SUBMISSION.md                题目提交说明（好任务/好作品/好效果）
references/
  PROTOCOL.md                算法、数据结构、指标公式、阈值、审计追踪
  TRANSLATION_RULES.md       译者规则（术语/数字/引用/公式/否定限定/存疑/JSONL）
  OUTPUT_CONTRACT.md         result.json / evidence / uncertainty / 状态机 / output_contract 适配
  CASE_ADAPTATION.md         不同案例形态（全文/复杂 PDF/审校）与预算降级
    SCORING_ALIGNMENT.md       评分维度对照 + 自测记录 + 诚实声明
  BENCHMARKS.md              错误注入基准/消融/两案例同口径对照/规模实测
assets/
  glossary_seed.csv          可选通用学术词表种子（复制后按领域删改，勿整表盲用）
  cue_lexicon.json           否定/推测/强化/因果/转折/限定线索词表
scripts/
  prepare.py                 准备（扫描案例+抽取+分段+术语候选）         [一键]
  extract_pdf.py             PDF/文本抽取（多后端、列感知、旋转过滤）
  segment.py                 分段与类型判定、接续合并、段号定位
  glossary.py                mine / lock / hits / check
  scope.py                   范围裁剪（可逆，范围外保留原文）
  plan_batches.py            分批与自包含任务包
  merge_batches.py           JSONL 容错合并、修订覆盖、缺失报告
  import_translation.py      审校模式导入已有译文
  verify.py                  机器核验（覆盖率/句级对齐/术语/数字/引用/交叉引用/公式/线索/未翻译/notes/长度比）
  render.py                  双语 md/tsv/html + 术语使用统计
  build_result.py            result.json 组装（状态/证据/不确定性/变更日志/文件清单）
  result_check.py            结果与 output_contract 校验
  finalize.py                合并→核验→渲染→result→检查→manifest       [一键]
  pipeline_lib.py            公共工具（含中英切句、公式等价归一化）
tests/
  benchmark.py               错误注入基准 + 消融（14 类错误 14/14 召回，0 误报）
  benchmark_report.md/.json  实测报告
templates/
  glossary_template.csv      术语表模板（含 # 示例行说明）
  translation_record_example.txt  单段译文 JSONL 示例
  result_extra.example.json  output_contract 额外字段示例
  change_log.example.txt   人工变更日志示例
examples/                    最小调用示例（真实公开论文节选，全部为“示例”）
```

## 输入要求

- 论文材料：PDF（推荐有文字层）、DOCX、HTML、`.txt/.md/.tex` 或 `{"pages":[{"page":1,"text":"…"}]}` 形式的 `raw_pages.json`；`case.json` 引用的次要材料（附录/补充表）会自动追加；子目录材料递归发现。
- 任务信息：`/input/case.json`（任意结构，脚本会扫描文件路径与常见 output_contract 键）与 `/input/task.md`；也可直接对 Agent 说“翻译这篇论文/这段区间/核验这份译文”。
- `case.json` 内嵌术语表（`glossary: [{source_term, translation}]` 或 `{term, target}`）会被 `prepare.py` 自动提取为 `work/glossary.csv` 种子。
- 已有译文（可选，审校模式）：带 `[Sxxx]` 标记的 Markdown（本 Skill 生成的 `bilingual.md` 可无损回读）、JSONL/JSON（`id`+`translation`）、TSV/CSV（`id` 与 `translation` 列）或纯段落文本（顺序对齐，需人工核对）。

## 术语表格式

UTF-8 CSV（支持逗号/制表符/分号分隔；表头别名见 `scripts/glossary.py`）：

| 列 | 必填 | 说明 |
|---|---|---|
| `source_term` | 是 | 原文术语（大小写敏感按 `case_sensitive`，默认含大写则区分大小写） |
| `translation` | 是 | 唯一锁定译名（译文中必须逐字出现；专名/缩写允许与原文相同） |
| `allowed_variants` | 否 | 可接受的变体（分号分隔），不算缺失 |
| `forbidden_variants` | 否 | 禁用译名（分号分隔；出现即 high 级问题） |
| `case_sensitive` | 否 | `true/false`；留空自动（含大写→true） |
| `match_plural` | 否 | `true/false`；留空自动（全小写单词→true） |
| `notes` | 否 | 说明（会显示在批次任务包与 `glossary_final.csv`） |
| `evidence` | 否 | 首次出现定位/依据（如 `p.1 Abstract`） |

`source_term` 以 `#` 开头的行会被忽略（可作注释/示例行）。锁定后生成 `glossary.locked.json`（版本 `g1-<hash8>`，含全部规则字段）与 `glossary.locked.csv`。修改术语表后必须重新 `lock` 并重跑 `finalize.py`。

## 约定

- **句级对齐**：`segments.jsonl` 为每段保存 `sentences/sentence_count/source_lang`；任务包给出源句编号 `[1][2]…`；译文对多句段必须输出同长度 `sentences` 数组（`translation` 为按序拼接）。`verify.py` 对空句（critical）、数量不符（high）、整句留英文（high）阻断 Gate；`bilingual.md/tsv/html` 与 `result.json` 证据均带句级对齐。
- **段号**：`S001…`（三位补零，>999 四位），按文档最终顺序分配；修订/回填不改段号。
- **定位**：`p.3` 或 `p.3-4`（跨页/跨栏接续） · `§章节` · `¶段序`；图注 `caption n`、表 `table n`、公式 `equation n`、参考文献 `References · [n]`。
- **保留原文（`translatable=false`）**：独立公式段（含编号）、参考文献条目、作者署名、出版/版式信息、图内矢量标签（`figure_label`）、任务范围外段（`out_of_scope`）。
- **未译/存疑标注**：译不准用 `〔译名待核: …〕`，OCR/原文残缺用 `〔原文不清: …〕`；同步记录到 `uncertainty` 数组（`type=term|formula|ambiguous|ocr|other`）。
- **状态**：`success`（覆盖 100% 且无 critical/high）｜`partial`（有译文但不完整/有未解决阻断）｜`unable`（无可用文本/无译文）｜`refused`（明确不应执行并说明理由）。
- **output_contract 额外字段**：写入 `work/result_extra.json` 顶层键，`finalize.py` 自动合并并校验。

## 复用到别的学科/语言

1. 复制整个 `submission/` 到 `/skills/weekly-skill`（或任意目录，用实际路径替换命令中的 `$SKILL`）。
2. 不需要改脚本：为新学科写一份 `glossary.csv`（可先复制 `assets/glossary_seed.csv` 做起点，再按领域增删），按 `SKILL.md §4` 执行。
3. 其他语言对：`--source-lang de --target-lang zh`（`prepare.py` 会自动猜 en→zh，任务指定其他语言时显式传入；`verify.py` 的语言无关检查仍生效，中文专属检查自动跳过）。
4. 仅作为质量门：`verify.py --segments … --translations … --glossary … --out-dir …` 可用于任何已有译文（包括其他工具产出），输出 `qa_report.json` / `fix_queue.jsonl`。
5. 换模型/换 Harness：Skill 不依赖特定模型 API；任何能读写文件并执行 Python 的 Agent 均可按 `SKILL.md` 运行。

## 异常与限制（摘要）

- 无文字层/扫描件：`prepare.py` 输出 `needs_ocr=true`；用环境 OCR 工具把页文本写回 `raw_pages.json`（或另存文本后 `--source`）再继续；全部不可读则诚实交付 `unable`。
- 复杂版式：双栏/跨页接续/图标签已自动处理；合并单元格表格、跨页表头、small caps、公式图仍可能丢失结构，会记录在 `limitations` 与 `uncertainty`。
- 机器核验是规则层：术语/数字/引用/交叉引用/公式/缺译为确定性阻塞项；否定/限定/因果/语气/长度比为段级启发式复核提示，可能漏报或误报，不能替代人工终审（Gate PASS ≠ 出版级质量保证）。
- 预算：`plan_batches.py --request-budget 64` 按“2 请求/批 + 10 开销”自动限制批数（默认最多约 26 批）；默认 650 词/批时 9000 词论文约 14 批；预算耗尽仍失败时保持 `partial` 并列出未解决段号。
- 核验基准：`python3 tests/benchmark.py` 可复算 14 类错误注入召回（14/14）与 9 个检查族消融（关闭任一族召回降为 0）。

## 维护与贡献

- 改规则先改 `scripts/` 并用 `examples/demo_commands.md` 回归、再跑 `python3 tests/benchmark.py`；更新 `references/PROTOCOL.md` 的公式/阈值与版本号。
- 新增领域术语：单独保存领域词表 CSV，不要改通用脚本；可将优质领域术语回填到 `assets/` 作为新种子。
- 已知可扩展点：`pypdf` 后端无版面块时的段落启发式；非中文目标语言的线索词表（在 `assets/cue_lexicon.json` 增加对应 target 线索即可）；表格结构保持（按单元格抽取的后端扩展）。
- 版本策略：语义化版本 `MAJOR.MINOR.PATCH`；`SKILL.md`、`result.json.skill.version` 与 `manifest.json.generated_by` 保持一致。

## 来源与声明

- 脚本、规则与文档为本提交原创，仅使用 Python 标准库。
- `examples/demo_input.txt` 为公开论文 *BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding*（Devlin et al., arXiv:1810.04805）摘要与引言前四段的节选，仅用于演示接口与流程（注明出处，非平台正式案例）；示例术语表与示例输出均由本 Skill 在节选上实际运行生成，**均为示例，不是正式评测答案**。
- 本提交不包含账号凭证、API Key 或平台隐藏测试数据。
