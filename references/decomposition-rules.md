# 拆解判据

目标只有一个：一句话拆出若干条**各自可判断真假**的断言，且每条断言单独拿出来仍然成立、不丢条件。

三条硬约束：

1. 一条断言只含一个谓词。
2. 条件与限定跟着断言走，不能因为切分掉到另一条里。
3. 断言文本就是原文片段，不改写、不补主语、不合并。

## 第一步：切句

句边界只在"终止符 + 空白 + 大写/括号/数字"同时成立时确认。以下情况不切：

| 情况 | 例 | 处理 |
|---|---|---|
| 常见缩写 | `et al.`、`Fig.`、`vs.`、`approx.`、`No.` | 不切 |
| 小数 | `1.5 mg`、`0.25%` | 不切 |
| 人名的单字母缩写链 | `J. K. Smith` | 不切 |
| 蛋白/化合物名后跟大写句首 | `Annexin V. In contrast, exosomes …` | **切**（单字母不是姓名链，后面跟的是新句子） |
| 省略号 | `…` | 跳过 |

最后一条是真实踩过的坑：把 `Annexin V.` 当成姓名缩写，会把后面整句并进来，一条断言 700 字符、跨两个句子。

## 第二步：切分句

切点必须同时满足两个条件：**右侧有新谓词**，且**右侧能独立成断言**。

| 切点 | 成立条件 | 例 |
|---|---|---|
| 分号 | 总切 | `… tolerated; however, the dose …` |
| `, and` / `, but` / `, whereas` | 右侧以大写、数字、括号，或以 `the/a/an/this/it/they/such` 开头 | `… in blood, and they accumulate in liver` |
| 关系从句 `, which` / `, who` / `, that` | 总切，主体继承 | `… ceramides, which facilitate pre-exosome formation` |
| 并列谓语 `X increases A and reduces B` | 右侧以第三人称单数或过去式谓词开头且 ≥3 实词 | `… require lipids and promote budding` |
| 并列被动 `… and are derived from …` | 右侧是 `be + 过去分词` 且 ≥4 实词 | `exosomes range from 30 to 200 nm and are derived from MVBs` |
| `, thereby / resulting in / leading to / enabling` | 右侧有谓词 | `… , resulting in higher uptake` |
| 从属连词开头 `Although X, Y` | **整句作为一条**，`Although X,` 进 `conditions` | `Although high EV dosages are tolerable, utilizing such dosages is not suggested` |

不切的兜底：右侧没有谓词（纯名词短语、同位语）、右侧以副词开头、右侧是 `be + 分词` 但没有新主体时保持附着。

## 第三步：剥框架

主体不含前置的框架成分。这些成分进 `discourse_markers`，原文仍留在 `quote` 里：

- 连接语：`However,` `Moreover,` `Therefore,` `In contrast,` `Resultingly,` `Subsequently,`
- 介词框架：`In this study,` `Under hypoxic conditions,` `At 37 °C,` `Compared to X,` `Considering Y,` `Due to Z,`

不做这一步的后果很具体：`Considering this pruned dataset's size, Epa et al. reduced the feature space` 会把主体识别成 `Considering this pruned dataset's size and potenti`，相当于把状语当成了主语。

框架剥离只影响主体解析，不影响证据区间：`quote` 仍从分句起点开始，所以不会出现以小写词开头的片段。

## 第四步：定位谓词

按受控词表匹配；词表覆盖约 200 个高频学术谓词（含 3sg / 过去式 / 分词变形）。匹配时的排除规则：

| 排除 | 原因 | 反例 |
|---|---|---|
| 前一个词是限定词 | `this review focuses` 里的 `review` 是名词 | `This review focuses on …` |
| 后一个词是 `of` | `control of`、`use of` 是名词 | `precision control of drug release` |
| 是分句最后一个词 | 谓词需要补足语 | `… is in great need` |
| 前面是 `to` | 不定式是补足语，不是主谓 | `… able to deliver siRNA` |
| `-ing` 且前面不是 be | 动名词/分词不是主谓 | `… by targeting CD63` |

词表未命中时的回退：`-ed` 结尾且（前面 3 词内有 be/have，或后面接介词），才当作被动/过去式谓词，并置 `verb_verified: false`、触发 NP013。`-s` 结尾不做回退——复数名词与三单动词无法用形态区分，回退会把 `Vesicles`、`systems`、`carriers` 当成谓词，产出整段废断言。

## 第五步：定主体与宾语

- 主体 = 谓词（或被动句的 be 动词）之前的全部内容，去掉结尾副词与情态动词（`we will` → `we`）。
- 宾语 = 谓词之后，去掉结尾引用标记（`[41-46]`、`(Smith et al., 2020)`）与结尾标点。
- 被动句 `X was reduced by Y`：主体 X，`by Y` 进 `agent`，宾语置空。
- 宾语以 `by` 开头（`… driven by superior biocompatibility`）：`by` 之后进 `agent`，宾语置空。
- 主体为空时**继承同一单元上一条断言的主体**，并在 `evidence.antecedent` 里记下继承来源、原句和定位。这类断言 `support` 记为 `indirect`，因为单看片段无法确定主体。
- 关系从句的主体（`which/who/that`）一律按继承处理。

主体为空的另一种情形是片段残缺（`… is in great need`），这类直接进 `fragments`，不硬凑成三元组。

## 第六步：条件与数值

条件来自三处，全部合并去重：

- 分句内的固定短语：`in vitro`、`in vivo`、`ex vivo`、`in situ`
- 介词引导的限定：`at pH 7.4`、`under hypoxia`、`in patients with …`、`at 37 °C`、`for 24 h`
- 从属框架：`Although …`、`If …`、`When …`

数值只收带单位的量：`%`、`mg`、`mL`、`nm`、`µm`、`h`、`min`、`°C`、`K`、`mM`、`µM`、`nM`、`kDa`、`fold`。范围（`30 to 200 nm`、`10–20%`）保留 `range` 字段。没有单位的裸数字（`Fig. 3`、`23 studies`）不收，避免把图表编号当测量值。

## 第七步：强度与类别

`certainty` 由原文线索决定，不由领域知识决定：

| 线索 | 级别 |
|---|---|
| `may` `might` `could` `possibly` `potentially` `presumably` | `hypothesized` |
| `suggest` `indicate` `appear` `likely` `tend to` | `suggested` |
| 其余（含 `demonstrate` `show` `confirm`） | `asserted` |

`claim_type` 由关系族 + 数值 + 比较词决定：`causal`（关系在因果族）、`associative`（相关族）、`comparative`（`higher/lower/than/compared to`）、`methodological`、`definitional`（`is a`、`comprise`）、`empirical_quantitative`（带数值）、`descriptive`（其余）。

## 第八步：不拆的东西

| 类型 | 判定 | 去向 |
|---|---|---|
| 综述自述 | 主体是 `we/our/this review/the authors`，且关系是 `reports/concludes/provides/comprises/uses` | `fragments`，`reason: meta_statement` |
| 被动自述 | `will be discussed`、`is summarized` 且关系是报告类 | 同上 |
| 无谓词 | 纯名词短语、图表编号行、页眉页脚、`Article history`、`Keywords` | `fragments`，`reason: no_finite_predicate` |
| 无宾语 | 三元组不完整且不是报告类谓词 | `fragments`，`reason: empty_complement` |

`fragments` 会原样保留文本、页码、块号、字符区间。**丢弃不等于消失**：核对表末尾会列出这些片段，让读者知道"这几句没拆成断言"而不是"这几句不存在"。

## 已知失效模式

- 专有名词内含谓词：`Endosomal Sorting Complex Required for Transport (ESCRT)` 会把 `Required` 当谓词。表现为主体过长，NP001/NP005 会标出来。
- 三个以上并列谓语：只切出第一条，剩余部分挂在上一条宾语里，由 NP001 提示人工再拆。
- 跨句因果：`X increased. This suggests Y.` 两条断言独立成立，因果关系不自动建立；需要人工或下游合并。
- 中文论文：分词与主语识别按英文规则设计，`的/了` 等虚词不参与句法判断，效果弱于英文。
