# 字段字典

`result.json` 的每个字段在这里给出定义、取值和一条真实样例（来自 *Towards artificial intelligence-enabled extracellular vesicle precision drug delivery*, Adv Drug Deliv Rev 2023, doi:10.1016/j.addr.2023.114974）。样例未做美化，与脚本实际输出一致。

## 顶层

| 字段 | 类型 | 定义 | 缺失时 |
|---|---|---|---|
| `schema_version` | string | 输出契约版本，当前 `1.0` | 不缺失 |
| `case_id` | string | 案例标识：案例文件里的 id → `--case-id` → 输入文件名 | `null` |
| `run_status` | enum | `success` / `partial` / `cannot_determine` | 不缺失 |
| `status_reasons` | string[] | 状态原因码，如 `pages_needing_ocr:4,5` | `[]` |
| `source` | object | 论文级来源元数据 | 不缺失 |
| `source_text` | object | 规范文本索引：文件名、sha256、字符数、单元区间表 | 不缺失 |
| `nanopublications` | object[] | 断言数组，阅读顺序 | `[]` |
| `answers` | object[] | 对案例问题的抽取式回答 | `[]` |
| `statistics` | object | 计数：单元、字符、断言、直接/间接证据、P1 数 | 不缺失 |
| `quality_report` | object | 规则表、按规则计数、`review_queue` | 不缺失 |
| `uncertainties` | object[] | 不确定项，`{scope, issue, action}` | `[]` |
| `fragments` | object[] | 没有拆成断言的片段（最多 50 条） | `[]` |
| `change_log` | object[] | 每步做了什么、得到多少 | `[]` |
| `contract_gaps` | object[] | 案例契约里映射不上的字段 | 不出现 |

## source（论文级）

```json
{"paper": "Towards artiﬁcial intelligence-enabled extracellular vesicle precision drug delivery",
 "authors": ["Zachary F. Greenberg", "Kiley S. Graim", "Mei He"],
 "year": 2023, "venue": "Advanced Drug Delivery Reviews",
 "doi": "10.1016/j.addr.2023.114974",
 "version": "file-sha256:1b848c81…/parser:column-band-v1/core:nanopub-core-v1",
 "source_sha256": "1b848c81a79c03094afe2f08da0ba15b17a8c08a…",
 "source_file": "1-s2.0-S0169409X23002892-main.pdf",
 "n_pages": 20, "language": "en",
 "retrieved_at": "2026-12-08T07:49:02Z",
 "retrieval_method": "local file parse (PyMuPDF layout model), no network fetch"}
```

- `year` / `venue` 取自页眉的刊名-卷-年-文章号，不取自正文；取不到写 `null` 并在 `uncertainties` 里记一条。
- `version` 是"文件 hash + 版面模型 + 核版本"三段拼接：原文换版本，同一句话的 `nanopub_id` 随之改变。
- `retrieval_method` 写明是本地解析还是外部检索，避免把推断写成来源。

## source_text（定位基准）

所有 `char_start/char_end` 都指向 `source.txt`，不是 PDF 字节偏移。

```json
{"file": "source.txt", "sha256": "9f2c…", "chars": 147100,
 "units": [{"unit_id": "u4", "kind": "para", "page": 1,
            "block_ids": ["p1b26"], "start": 1203, "end": 2408}]}
```

`units` 是段落级索引：一个单元可能由多个块拼接（跨栏、跨页断段已接回），`block_ids` 保留全部来源块。校验时先确认 `s` 落在某个单元内，再比对该单元的 `block_ids` 是否包含 `locator.block_id`。

## nanopublications[]（断言级）

### assertion

| 字段 | 定义 | 规则 |
|---|---|---|
| `text` | 断言文本 | 与 `evidence.quote` 完全相同；不改写、不翻译、不补主语 |
| `subject.label` | 主体 | 原文表层形式，去掉前置连接词与框架短语 |
| `subject.head` | 主体中心词 | 用于去重与数值冲突合并；空串表示主体靠先行词继承 |
| `subject.type` | 主体类型 | `biological_entity` / `material` / `process` / `measure` / `concept` |
| `relation.id` | 受控关系 | 必在 `assets/relation-vocab.json` 中；`related_to` 表示未验证 |
| `relation.surface` | 原文谓词 | 保留 `earned`、`caught`、`is` 之类原形，便于人工核对 |
| `relation.verified` | 是否命中词表 | `false` 时同时触发 NP013 |
| `relation.family` | 关系族 | `change` / `causal` / `associative` / `methodological` / `reporting` / `taxonomic` / `descriptive` |
| `relation.polarity` | 极性 | `positive` / `negative`（否定词、`fail to`、`absence of`） |
| `object.label` | 宾语 | 谓词之后的成分，去掉结尾引用标记 |
| `agent` | 被动句的施动者 | `"X was reduced by Y"` 里 Y 放这里，主体仍是 X |
| `conditions` | 成立条件 | `in vitro`、`at pH 7.4`、`Although …,` 等 |
| `quantities` | 数值 | `{raw, unit, value}`；范围写成 `{raw: "30 to 200 nm", range: ["30","200"]}` |
| `certainty.level` | 断言强度 | `asserted` / `suggested`（suggest、indicate）/ `hypothesized`（may、might、could） |
| `certainty.cues` | 强度线索 | 触发上述判定的原文词 |
| `claim_type` | 断言类别 | `causal` / `associative` / `comparative` / `methodological` / `definitional` / `empirical_quantitative` / `descriptive` |
| `discourse_markers` | 被剥离的连接语 | `however`、`in contrast`、`resultingly`；原文仍在 `quote` 里 |
| `citations` | 被剥离的引用标记 | `[41-46]`、`(Smith et al., 2020)` |

真实样例：

```json
{"text": "EVs have caught substantial attention in drug delivery due to their regulation of intercellular communication and molecular transportation.",
 "subject": {"label": "EVs", "head": "evs", "type": "concept"},
 "relation": {"id": "related_to", "surface": "caught", "verified": true, "family": "descriptive", "polarity": "positive"},
 "object": {"label": "substantial attention in drug delivery due to their regulation of …", "head": "transportation", "type": "material"},
 "agent": null, "passive_voice": false, "conditions": [], "quantities": [],
 "certainty": {"level": "asserted", "cues": []},
 "claim_type": "descriptive", "citations": [], "verb_verified": true}
```

### evidence

| 字段 | 定义 |
|---|---|
| `kind` | `text`（正文）、`caption`（图注/表注）、`table` |
| `quote` | 证据片段，与 `source.txt[char_start:char_end]` 逐字相等 |
| `locator.page` | 0 基页码，与人读的页码差 1 |
| `locator.block_id` | 版面块 id，`p{页}b{块}`，指向 `blocks[]` |
| `locator.block_ids` | 该单元拼接的全部块；跨栏断段时多于一个 |
| `locator.bbox` | 块级包围盒（pt）。**块级范围，不是句级**：句级精度看 `char_start/char_end` |
| `locator.section` | 章节标题，如 `1. Introduction` |
| `locator.char_start` / `char_end` | 在 `source.txt` 中的半开区间 |
| `support` | `direct`（片段本身就支撑）/ `indirect`（靠先行词或图表） |
| `sufficiency.score` | 主体、宾语、数值是否都在片段内，0–1 |
| `antecedent` | 主体继承自哪条断言：`{assertion_id, subject, quote, locator}` |
| `cross_refs` | 断言提到的图表：`[{label: "Fig. 2", kind, caption_block, caption_text}]` |

### provenance

每条形如：

```json
{"paper": "…", "authors": ["Zachary F. Greenberg", "…"], "year": 2023,
 "venue": "Advanced Drug Delivery Reviews", "doi": "10.1016/j.addr.2023.114974",
 "version": "file-sha256:1b848c81…/parser:column-band-v1/core:nanopub-core-v1",
 "source_sha256": "1b848c81…", "page": 1, "section": "1. Introduction",
 "retrieved_at": "2026-12-08T07:49:02Z",
 "locator_uri": "paper://1b848c81a79c0309#page=1&block=p1b26&chars=1713-1852"}
```

`locator_uri` 是给下游的稳定定位串：论文 hash + 页 + 块 + 字符区间。同一篇论文换解析器重跑，hash 不变，页块字符区间可用于二次定位。

### quality 与标识符

```json
{"nanopub_id": "np-3f6a1c09d2b47e58", "assertion_id": "a-0005",
 "quality": {"issues": [{"rule_id": "NP003", "name": "subject_generic", "severity": "P2",
                          "message": "主体为泛指名词…", "detail": "主体 'EVs' 为泛指",
                          "evidence": {"subject": "EVs"}, "action": "回原文复核该条断言后决定修正或降级"}],
             "needs_review": false}}
```

- `assertion_id` 是阅读顺序编号，重跑稳定；不要跨版本当主键。
- `nanopub_id` 是内容寻址 id：`sha256(源 hash|主体|关系|宾语|极性|证据前缀|页码)[:16]`，用于去重与跨版本对齐。
- `needs_review = true` 当且仅当存在 P1 问题，且该 id 一定出现在 `quality_report.review_queue`。

## answers[]

```json
{"question": "What is the role of AI in EV drug delivery?", "status": "answered",
 "answer": "…（最多两条断言原文，用；连接）", "assertion_ids": ["a-0029","a-0003"],
 "evidence": [{"assertion_id": "a-0029", "quote": "…", "locator": {…}}],
 "confidence": 0.8}
```

`status` 只有两种：`answered` 与 `cannot_determine`。相似度低于 0.25 时返回 `cannot_determine` 并说明，不允许用相近段落编答案。
