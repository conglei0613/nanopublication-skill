# 论文断言拆解与证据绑定（Nanopublication）

## GitHub 公开链接

| 项 | 链接 |
|---|---|
| 作品仓库（公开，无需登录） | <https://github.com/conglei0613/nanopublication-skill> |
| 作品入口 `SKILL.md` | <https://github.com/conglei0613/nanopublication-skill/blob/main/SKILL.md> |
| 脚本目录 | <https://github.com/conglei0613/nanopublication-skill/tree/main/scripts> |
| 最小调用示例 | <https://github.com/conglei0613/nanopublication-skill/tree/main/assets/examples> |

仓库根目录即本 Skill 目录，默认分支 `main`；`GITHUB_URL.txt` 第一行是仓库地址，第二行是作品入口的相对路径。

## 好任务

纳米出版要解决的真问题不是"把论文摘要化"，而是**结论与证据脱钩**：一段话里塞了三四个判断，读者无法逐条判断真假，程序更无法逐条核验。一旦断言、证据、来源三者分离，检索系统只能拿到一段没有出处的文字，谁也不敢引用。

因此本题最小的真问题是一个：**能不能把论文里的一段结论，拆成若干条各自可判真假的断言，每条都带着一段逐字可复核的原文，并且能顺着记录回到那一页那一块？**

这个问题值得做，因为它的失败代价很具体：断言过宽会误导他人，证据不足会让人无法复核，来源缺失会让结论无法回溯。三者任何一个不达标，"可核验的科研知识单元"就退化成"看起来结构化的摘要"。

## 好作品

一个可被 Agent 加载的 Skill：输入一篇论文（PDF 或正文），输出一组断言，每条断言自带证据、位置、来源与质量判定。

核心是一条**确定性管线**：版面还原 → 规范文本 → 切句切分句 → 谓词定位 → 三元组 → 证据绑定 → 质控 → 导出。同一份输入重复运行结果完全一致，不依赖模型发挥。

### 怎么用

```bash
python scripts/build_nanopubs.py                        # 读 /input/case.json + /input/task.md，写 /app/output
python scripts/validate_result.py /app/output           # 逐条比对 quote 与偏移，写 validation.json
python scripts/np_eval.py --pdf paper.pdf --out out/    # 基线对照，写 comparison.md
```

### 输入与输出

| 输入 | 说明 |
|---|---|
| `case.json` | 案例：材料路径、任务、`output_contract`、问题；字段名不固定，脚本按语义发现 |
| `task.md` | 任务说明；以问号结尾的行会被当作待答问题 |
| PDF / 正文文本 | 实际材料。路径写了但文件不存在时不会被当内容读 |

| 输出 | 内容 |
|---|---|
| `result.json` | 权威结果：来源、断言数组、统计、质控、不确定项、变更记录 |
| `source.txt` | 规范文本，所有字符偏移指向它 |
| `nanopubs.jsonl` | 一行一条断言，可直接入库 |
| `claims.csv` / `assertions.md` | 人工抽查用 |
| `validation.json` | 自校验通过率 |

### 每条断言的七层字段

断言（原文片段）／主体与受控关系／条件与数值／置信度与线索／证据片段与页码块号字符偏移／来源元数据（论文、作者、年份、DOI、版本 hash、`locator_uri`）／内容寻址标识符 `nanopub_id`。

### 关键方法

1. **切点要过双关**：右侧既要有新谓词，又要能独立成断言，否则不切。
2. **框架剥离只影响解析，不影响证据**：`However,`、`In this study,` 剥离后用于主语识别，但 `quote` 仍从分句起点开始——避免出现以小写词开头的片段。
3. **条件与断言同生共死**：`Although X, Y` 不拆成两条，X 进 `conditions`。
4. **主体继承显式化**：`which` 从句、并列谓语的主体继承上一条断言时，`evidence.antecedent` 记录继承来源与原句，`support` 降为 `indirect`。
5. **回退要有代价**：谓词不在词表时用形态回退，但必须置 `verb_verified: false` 并触发 NP013，不假装关系类型可信。
6. **不拆的东西要留痕**：无谓词、自述性、三元组残缺的句子进 `fragments`，保留原文与位置，让读者知道"这几句没拆"而不是"这几句不存在"。

### 适用条件与边界

- 适用：有文字层的科研 PDF、期刊论文、综述、预印本正文；英文效果最好，中文可用但主语识别较弱
- 不适用：扫描件（无 OCR 时只能标注）、加密 PDF、要求推断论文未报告内容的任务
- 表格数值不拆成断言，只通过正文引用关联；图内文字不进正文

## 好效果

### 实测对象

*Towards artificial intelligence-enabled extracellular vesicle precision drug delivery*, Advanced Drug Delivery Reviews, 2023, doi:10.1016/j.addr.2023.114974，20 页双栏综述。

### 与段落级基线对照（同一篇论文、同一台机器）

| 指标 | 段落级基线 | 本 Skill |
|---|---|---|
| 断言条数 | 234 | 309 |
| 平均每条词数 | 89.6 | 23.9 |
| 超过 40 词的断言数 | 147 | 24 |
| 字符级偏移覆盖率 | 0.0 | **1.0** |
| 证据逐字命中率 | 0.0 | **1.0** |
| 关系类型化比例 | 0.0 | 0.951 |
| 捕获数值的断言数 | 0 | 13 |
| 捕获条件的断言数 | 0 | 26 |
| 质控记录条数 | 0 | 126 |
| 证据平均字符数 | 624.2 | 171.6 |

基线定义：每个正文段落整体作为一个"断言"，只有页码，没有偏移、没有关系类型、没有质控——也就是"把整段话塞进一个字段"的形态。**基线由同一脚本实现，用于说明字段与保证的差异，不是对某个 Agent 的实测分数。**

### 可核验的部分

- 运行 `validate_result.py` 对 309 条断言逐条比对：`quote_verbatim_rate = 1.0`、`locator_rate = 1.0`、0 失败项。
- 20 页全文一次跑完 13.7 秒，0 次模型调用；整轮任务通常 3–5 次模型请求。
- 质控 126 条记录全部可复现：判定条件写在 `references/evidence-binding.md`，代码在 `np_core.qc_claim`。

### 诚实标注的部分

- 仍有 36 个片段因找不到谓词未拆成断言，12 条自述性句子被过滤，全部在 `fragments` 里保留原文与位置。
- 81 条断言带 P1 标记（多为 NP001 断言过载），在 `review_queue` 中排队等人工确认，没有为了指标好看而删除。
- 关系类型 95.1% 命中受控词表，其余退化为 `related_to` 并标 NP013。

## 材料清单

```
SKILL.md                      主文件：流程、字段、规则、状态、自查
scripts/build_nanopubs.py     入口：案例发现 → 管线 → 导出
scripts/np_core.py            内核：拆解、证据绑定、质控、标识符
scripts/paper_layout.py       版面内核：页码/块号/bbox/章节（无网络）
scripts/validate_result.py    自校验：逐字、偏移、ID、词表、队列一致性
scripts/np_eval.py            对照：段落级基线 vs 本管线
assets/result.schema.json     输出字段的机器可读约束
assets/relation-vocab.json    88 个受控关系
assets/quality-rules.json     13 条质控规则
references/field-dictionary.md  字段字典（含真实样例）
references/decomposition-rules.md  拆解判据与失效模式
references/evidence-binding.md  证据最小充分性与质控判据
references/usage.md           调用、契约适配、预算、复用
references/troubleshooting.md 异常与降级
assets/examples/case.json     最小案例
assets/examples/paper.txt     最小案例材料
assets/examples/expected-output.json 示意输出（已标注为示例）
```
