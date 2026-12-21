# 双语对照译文｜BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding

> **示例输出（非正式评测结果）**：由 `paper-translation-evidence v1.1.0` 在 `examples/demo_input.txt`（公开论文 BERT 节选，598 词，9 段）上实际运行生成，仅用于演示接口与完整流程，不是平台正式案例答案。

| 项目 | 内容 |
|---|---|
| 案例 ID | `demo-bert-excerpt` |
| 源文件 | `demo_input.txt`（抽取后端：text，1 页） |
| 语言 | en → zh-CN |
| 段落 | 共 9 段：可译 9 段，已译 9 段（100%）；保留原文 0 段（公式/参考文献/署名/出版信息） |
| 术语锁定 | 版本 `g1-21850d40`，15 条；命中段-术语对一致率 100.0% |
| 机器核验 | Gate PASS；blockers 0，复核提示 0 |
| 生成工具 | paper-translation-evidence v1.1.0 |

> 约定：每段以稳定段号 `[Sxxx]` 与定位（页码 · 章节 · 段序）标识；译文中的 `〔…〕` 为显式存疑标注，对应 `uncertainties.json` 与 `result.json`。公式、参考文献、作者署名与出版信息按约定原样保留。

---

### [S001] p.1 · title · title

**原文（en）**

> BERT: Pre-training of Deep Bidirectional Transformers for Language Understanding

**译文（zh-CN）**

> BERT：用于语言理解的深度双向 Transformer 预训练

<sub>**译法依据/备注：标题按学术惯例译为名词短语；BERT、Transformer 保留原文，Pre-training→预训练，bidirectional→双向。**</sub>

### [S002] p.1 · heading · §Abstract · heading

**原文（en）**

> Abstract

**译文（zh-CN）**

> 摘要

<sub>**译法依据/备注：结构标题 Abstract 译为摘要。**</sub>

### [S003] p.1 · §Abstract · ¶1 · abstract

**原文（en）**

> We introduce a new language representation model called BERT, which stands for Bidirectional Encoder Representations from Transformers. Unlike recent language representation models (Peters et al., 2018a; Radford et al., 2018), BERT is designed to pre-train deep bidirectional representations from unlabeled text by jointly conditioning on both left and right context in all layers. As a result, the pre-trained BERT model can be fine-tuned with just one additional output layer to create state-of-the-art models for a wide range of tasks, such as question answering and language inference, without substantial task-specific architecture modifications.

**译文（zh-CN）**

> 我们提出了一种新的语言表示模型 BERT，其名称代表来自 Transformer 的双向编码器表示（Bidirectional Encoder Representations from Transformers）。与近期的语言表示模型（Peters et al., 2018a; Radford et al., 2018）不同，BERT 旨在通过以所有层中的左侧和右侧上下文为联合条件，从无标注文本中预训练深度双向表示。因此，预训练的 BERT 模型只需增加一个额外的输出层即可进行微调，从而为问答和语言推断等广泛任务创建最先进的模型，而无需对特定任务的架构进行实质性修改。

**句级对齐（3 句）**

| # | 原文句 | 译文句 |
|---|---|---|
| 1 | We introduce a new language representation model called BERT, which stands for Bidirectional Encoder Representations from Transformers. | 我们提出了一种新的语言表示模型 BERT，其名称代表来自 Transformer 的双向编码器表示（Bidirectional Encoder Representations from Transformers）。 |
| 2 | Unlike recent language representation models (Peters et al., 2018a; Radford et al., 2018), BERT is designed to pre-train deep bidirectional representations from unlabeled text by jointly conditioning on both left and right context in all layers. | 与近期的语言表示模型（Peters et al., 2018a; Radford et al., 2018）不同，BERT 旨在通过以所有层中的左侧和右侧上下文为联合条件，从无标注文本中预训练深度双向表示。 |
| 3 | As a result, the pre-trained BERT model can be fine-tuned with just one additional output layer to create state-of-the-art models for a wide range of tasks, such as question answering and language inference, without substantial task-specific architecture modifications. | 因此，预训练的 BERT 模型只需增加一个额外的输出层即可进行微调，从而为问答和语言推断等广泛任务创建最先进的模型，而无需对特定任务的架构进行实质性修改。 |

<sub>**译法依据/备注：依据锁定表：representation→表示，bidirectional→双向，fine-tuned→微调的（允许变体）。保留 Unlike 的对比关系（与……不同）与 without 的否定（无需）；两条文献引用原样保留。**</sub>

### [S004] p.1 · §Abstract · ¶2 · abstract

**原文（en）**

> BERT is conceptually simple and empirically powerful. It obtains new state-of-the-art results on eleven natural language processing tasks, including pushing the GLUE score to 80.5% (7.7% point absolute improvement), MultiNLI accuracy to 86.7% (4.6% absolute improvement), SQuAD v1.1 question answering Test F1 to 93.2 (1.5 point absolute improvement) and SQuAD v2.0 Test F1 to 83.1 (5.1 point absolute improvement).

**译文（zh-CN）**

> BERT 在概念上简单，在经验上强大。它在十一项自然语言处理任务上取得了新的最先进结果，包括将 GLUE 分数提升至 80.5%（绝对提升 7.7%），将 MultiNLI 准确率提升至 86.7%（绝对提升 4.6%），将 SQuAD v1.1 问答测试 F1 提升至 93.2（绝对提升 1.5），并将 SQuAD v2.0 测试 F1 提升至 83.1（绝对提升 5.1）。

**句级对齐（2 句）**

| # | 原文句 | 译文句 |
|---|---|---|
| 1 | BERT is conceptually simple and empirically powerful. | BERT 在概念上简单，在经验上强大。 |
| 2 | It obtains new state-of-the-art results on eleven natural language processing tasks, including pushing the GLUE score to 80.5% (7.7% point absolute improvement), MultiNLI accuracy to 86.7% (4.6% absolute improvement), SQuAD v1.1 question answering Test F1 to 93.2 (1.5 point absolute improvement) and SQuAD v2.0 Test F1 to 83.1 (5.1 point absolute improvement). | 它在十一项自然语言处理任务上取得了新的最先进结果，包括将 GLUE 分数提升至 80.5%（绝对提升 7.7%），将 MultiNLI 准确率提升至 86.7%（绝对提升 4.6%），将 SQuAD v1.1 问答测试 F1 提升至 93.2（绝对提升 1.5），并将 SQuAD v2.0 测试 F1 提升至 83.1（绝对提升 5.1）。 |

<sub>**译法依据/备注：全部数值、百分比及版本号 v1.1/v2.0 原样保留；GLUE 为基准名保留原文。**</sub>

### [S005] p.1 · heading · §Introduction · heading

**原文（en）**

> 1 Introduction

**译文（zh-CN）**

> 1 引言

<sub>**译法依据/备注：保留章节编号 1。**</sub>

### [S006] p.1 · §Introduction · ¶1 · paragraph

**原文（en）**

> Language model pre-training has been shown to be effective for improving many natural language processing tasks (Dai and Le, 2015; Peters et al., 2018a; Radford et al., 2018; Howard and Ruder, 2018). These include sentence-level tasks such as natural language inference (Bowman et al., 2015; Williams et al., 2018) and paraphrasing (Dolan and Brockett, 2005), which aim to predict the relationships between sentences by analyzing them holistically, as well as token-level tasks such as named entity recognition and question answering, where models are required to produce fine-grained output at the token level (Tjong Kim Sang and De Meulder, 2003; Rajpurkar et al., 2016).

**译文（zh-CN）**

> 语言模型预训练已被证明能有效改善许多自然语言处理任务（Dai and Le, 2015; Peters et al., 2018a; Radford et al., 2018; Howard and Ruder, 2018）。这些任务包括句子级任务，如自然语言推断（Bowman et al., 2015; Williams et al., 2018）和释义（Dolan and Brockett, 2005），其旨在通过整体分析句子来预测句子之间的关系；也包括词元级任务，如命名实体识别和问答，其中模型需要在词元级别生成细粒度输出（Tjong Kim Sang and De Meulder, 2003; Rajpurkar et al., 2016）。

**句级对齐（2 句）**

| # | 原文句 | 译文句 |
|---|---|---|
| 1 | Language model pre-training has been shown to be effective for improving many natural language processing tasks (Dai and Le, 2015; Peters et al., 2018a; Radford et al., 2018; Howard and Ruder, 2018). | 语言模型预训练已被证明能有效改善许多自然语言处理任务（Dai and Le, 2015; Peters et al., 2018a; Radford et al., 2018; Howard and Ruder, 2018）。 |
| 2 | These include sentence-level tasks such as natural language inference (Bowman et al., 2015; Williams et al., 2018) and paraphrasing (Dolan and Brockett, 2005), which aim to predict the relationships between sentences by analyzing them holistically, as well as token-level tasks such as named entity recognition and question answering, where models are required to produce fine-grained output at the token level (Tjong Kim Sang and De Meulder, 2003; Rajpurkar et al., 2016). | 这些任务包括句子级任务，如自然语言推断（Bowman et al., 2015; Williams et al., 2018）和释义（Dolan and Brockett, 2005），其旨在通过整体分析句子来预测句子之间的关系；也包括词元级任务，如命名实体识别和问答，其中模型需要在词元级别生成细粒度输出（Tjong Kim Sang and De Meulder, 2003; Rajpurkar et al., 2016）。 |

<sub>**译法依据/备注：token→词元（复数匹配），language model→语言模型；全部作者-年份引用原样保留，未改动年份与作者顺序。**</sub>

### [S007] p.1 · §Introduction · ¶2 · paragraph

**原文（en）**

> There are two existing strategies for applying pre-trained language representations to downstream tasks: feature-based and fine-tuning. The feature-based approach, such as ELMo (Peters et al., 2018a), uses task-specific architectures that include the pre-trained representations as additional features. The fine-tuning approach, such as the Generative Pre-trained Transformer (OpenAI GPT) (Radford et al., 2018), introduces minimal task-specific parameters, and is trained on the downstream tasks by simply fine-tuning all pre-trained parameters. The two approaches share the same objective function during pre-training, where they use unidirectional language models to learn general language representations.

**译文（zh-CN）**

> 将预训练语言表示应用于下游任务有两种现有策略：基于特征的策略和微调。基于特征的方法（如 ELMo（Peters et al., 2018a））使用任务特定架构，将预训练表示作为附加特征。微调方法（如生成式预训练 Transformer（OpenAI GPT）（Radford et al., 2018））引入极少的任务特定参数，并仅通过微调所有预训练参数即可在下游任务上训练。两种方法在预训练期间共享相同的目标函数，其中它们使用单向语言模型来学习通用语言表示。

**句级对齐（4 句）**

| # | 原文句 | 译文句 |
|---|---|---|
| 1 | There are two existing strategies for applying pre-trained language representations to downstream tasks: feature-based and fine-tuning. | 将预训练语言表示应用于下游任务有两种现有策略：基于特征的策略和微调。 |
| 2 | The feature-based approach, such as ELMo (Peters et al., 2018a), uses task-specific architectures that include the pre-trained representations as additional features. | 基于特征的方法（如 ELMo（Peters et al., 2018a））使用任务特定架构，将预训练表示作为附加特征。 |
| 3 | The fine-tuning approach, such as the Generative Pre-trained Transformer (OpenAI GPT) (Radford et al., 2018), introduces minimal task-specific parameters, and is trained on the downstream tasks by simply fine-tuning all pre-trained parameters. | 微调方法（如生成式预训练 Transformer（OpenAI GPT）（Radford et al., 2018））引入极少的任务特定参数，并仅通过微调所有预训练参数即可在下游任务上训练。 |
| 4 | The two approaches share the same objective function during pre-training, where they use unidirectional language models to learn general language representations. | 两种方法在预训练期间共享相同的目标函数，其中它们使用单向语言模型来学习通用语言表示。 |

<sub>**译法依据/备注：feature-based→基于特征的，downstream→下游，fine-tuning→微调，representation→表示；仅→保留 only 限定；嵌套引用保留原年份。**</sub>

### [S008] p.1 · §Introduction · ¶3 · paragraph

**原文（en）**

> We argue that current techniques restrict the power of the pre-trained representations, especially for the fine-tuning approaches. The major limitation is that standard language models are unidirectional, and this limits the choice of architectures that can be used during pre-training. For example, in OpenAI GPT, the authors use a left-to-right architecture, where every token can only attend to previous tokens in the self-attention layers of the Transformer (Vaswani et al., 2017). Such restrictions are sub-optimal for sentence-level tasks, and could be very harmful when applying fine-tuning based approaches to token-level tasks such as question answering, where it is crucial to incorporate context from both directions.

**译文（zh-CN）**

> 我们认为，当前技术限制了预训练表示的能力，尤其是对微调方法而言。主要局限在于标准语言模型是单向的，这限制了预训练期间可使用的架构选择。例如，在 OpenAI GPT 中，作者使用从左到右的架构，其中每个词元只能关注 Transformer 自注意力层中之前的词元（Vaswani et al., 2017）。此类限制对句子级任务而言是次优的，并且在对问答等词元级任务应用基于微调的方法时可能非常有害，因为在这类任务中，整合来自两个方向的上下文至关重要。

**句级对齐（4 句）**

| # | 原文句 | 译文句 |
|---|---|---|
| 1 | We argue that current techniques restrict the power of the pre-trained representations, especially for the fine-tuning approaches. | 我们认为，当前技术限制了预训练表示的能力，尤其是对微调方法而言。 |
| 2 | The major limitation is that standard language models are unidirectional, and this limits the choice of architectures that can be used during pre-training. | 主要局限在于标准语言模型是单向的，这限制了预训练期间可使用的架构选择。 |
| 3 | For example, in OpenAI GPT, the authors use a left-to-right architecture, where every token can only attend to previous tokens in the self-attention layers of the Transformer (Vaswani et al., 2017). | 例如，在 OpenAI GPT 中，作者使用从左到右的架构，其中每个词元只能关注 Transformer 自注意力层中之前的词元（Vaswani et al., 2017）。 |
| 4 | Such restrictions are sub-optimal for sentence-level tasks, and could be very harmful when applying fine-tuning based approaches to token-level tasks such as question answering, where it is crucial to incorporate context from both directions. | 此类限制对句子级任务而言是次优的，并且在对问答等词元级任务应用基于微调的方法时可能非常有害，因为在这类任务中，整合来自两个方向的上下文至关重要。 |

<sub>**译法依据/备注：保留 only 限定（只能）与 could 的推测语气（可能）；token→词元，Transformer 保留原文；引用 (Vaswani et al., 2017) 原样保留。**</sub>

### [S009] p.1 · §Introduction · ¶4 · paragraph

**原文（en）**

> In this paper, we improve the fine-tuning based approaches by proposing BERT: Bidirectional Encoder Representations from Transformers. BERT alleviates the previously mentioned unidirectionality constraint by using a "masked language model" (MLM) pre-training objective, inspired by the Cloze task (Taylor, 1953). The masked language model randomly masks some of the tokens from the input, and the objective is to predict the original vocabulary id of the masked word based only on its context. Unlike left-to-right language model pre-training, the MLM objective enables the representation to fuse the left and the right context, which allows us to pre-train a deep bidirectional Transformer. In addition to the masked language model, we also use a "next sentence prediction" task that jointly pre-trains text-pair representations. The contributions of our paper are as follows:

**译文（zh-CN）**

> 在本文中，我们通过提出 BERT：来自 Transformer 的双向编码器表示（Bidirectional Encoder Representations from Transformers），改进了基于微调的方法。BERT 通过使用受完形填空任务（Taylor, 1953）启发的“掩码语言模型”（MLM）预训练目标，缓解了前述的单向性约束。掩码语言模型随机掩码输入中的部分词元，其目标是仅根据上下文预测被掩码词的原始词表 id。与从左到右的语言模型预训练不同，MLM 目标使表示能够融合左侧和右侧上下文，从而允许我们预训练深度双向 Transformer。除掩码语言模型外，我们还使用“下一句预测”任务来联合预训练文本对表示。本文的贡献如下：

**句级对齐（6 句）**

| # | 原文句 | 译文句 |
|---|---|---|
| 1 | In this paper, we improve the fine-tuning based approaches by proposing BERT: Bidirectional Encoder Representations from Transformers. | 在本文中，我们通过提出 BERT：来自 Transformer 的双向编码器表示（Bidirectional Encoder Representations from Transformers），改进了基于微调的方法。 |
| 2 | BERT alleviates the previously mentioned unidirectionality constraint by using a "masked language model" (MLM) pre-training objective, inspired by the Cloze task (Taylor, 1953). | BERT 通过使用受完形填空任务（Taylor, 1953）启发的“掩码语言模型”（MLM）预训练目标，缓解了前述的单向性约束。 |
| 3 | The masked language model randomly masks some of the tokens from the input, and the objective is to predict the original vocabulary id of the masked word based only on its context. | 掩码语言模型随机掩码输入中的部分词元，其目标是仅根据上下文预测被掩码词的原始词表 id。 |
| 4 | Unlike left-to-right language model pre-training, the MLM objective enables the representation to fuse the left and the right context, which allows us to pre-train a deep bidirectional Transformer. | 与从左到右的语言模型预训练不同，MLM 目标使表示能够融合左侧和右侧上下文，从而允许我们预训练深度双向 Transformer。 |
| 5 | In addition to the masked language model, we also use a "next sentence prediction" task that jointly pre-trains text-pair representations. | 除掩码语言模型外，我们还使用“下一句预测”任务来联合预训练文本对表示。 |
| 6 | The contributions of our paper are as follows: | 本文的贡献如下： |

<sub>**译法依据/备注：masked language model→掩码语言模型，next sentence prediction→下一句预测，MLM 保留；保留 only（仅根据上下文）与 Unlike 对比；Cloze task 采用“完形填空任务”，Taylor 1953 引用保留。**</sub>

