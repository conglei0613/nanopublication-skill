---
name: nanopublication-skill
description: "把科研论文正文拆成逐条可判真假的断言，每条绑定逐字可复核的最小证据片段与页码、块号、字符偏移，并输出可被下游程序直接解析的 JSON/JSONL 与人工核对表，按规则标出断言过宽、证据不足、数值冲突、关系夸大、主体混淆与来源缺失。适用于「把这篇论文拆成断言」「给每条结论找证据出处」「生成 nanopublication」「核对断言是否忠实原文」「导出带证据的科研知识结构」等请求；输入为 PDF 或正文文本，默认读 /input/case.json 与 /input/task.md，输出 result.json、source.txt、nanopubs.jsonl、assertions.md。"
version: 1.0.0
agent_created: true
---

# 论文断言拆解与证据绑定

把一篇论文的正文拆成一条条**可独立判断真假**的断言，每条断言绑定一段**逐字可复核**的最小证据，并给出页码、块号、字符偏移、来源元数据与质量判定。

输出是给程序读的：`result.json` 是权威结果，`nanopubs.jsonl` 一行一条断言，`assertions.md` 给人核对。

## 这个 Skill 解决什么

把整段摘要塞进一个 `assertion` 字段，机器读不了，人也无法逐条核。真正要落地的是一组字段：断言、主体与关系、证据片段、证据位置、来源元数据、置信度依据、标识符。本 Skill 用确定性脚本完成这套落地，模型只在需要时做受约束的精修。

两个数字是硬保证，不靠模型自觉：

- 每条断言的 `evidence.quote` 与 `source.txt[char_start:char_end]` **逐字相等**，`validate_result.py` 逐条比对。
- 每条断言的页码、块号、章节、`locator_uri` 都指向原文，第三方可按记录回到原文。

## 何时用 / 何时不用

用：

- 要把论文结论拆成断言、给每条结论找证据出处
- 要生成 nanopublication、带证据的科研知识单元
- 要核对某条断言是否忠实原文、证据是否够
- 要把论文结论导出成下游程序可直接解析的结构

不用：

- 只问"这篇讲了什么"、不需要逐条证据 → 直接读，不必拆
- 输入是图片或扫描件且没有 OCR 引擎 → 只能标注 `cannot_determine`，不得编造断言
- 要求推断论文没写的结论 → 本 Skill 只做材料内可证的内容，超出范围要拒答并说明

## 环境

- Python 3.9+（本机验证 3.13）
- PyMuPDF ≥ 1.24（本机验证 2.2）：`pip install pymupdf`
- 无网络、无模型调用、无外部服务

先自检，缺依赖会直接报错而不是静默降级：

```bash
python scripts/build_nanopubs.py --help >/dev/null && echo ready
python -c "import pymupdf; print('pymupdf', pymupdf.__doc__.split()[1])"
```

## 一次完整运行

平台约定输入 `/input/case.json`、`/input/task.md`，输出 `/app/output`。三个脚本默认就取这些路径：

```bash
# 1) 抽取：解析 → 拆断言 → 绑证据 → 质控 → 导出
python scripts/build_nanopubs.py

# 2) 自校验：逐字比对 quote、检查偏移、ID、词表、review_queue
python scripts/validate_result.py /app/output

# 3) 对照（可选，用于说明增益）：同一篇论文的段落级基线 vs 本管线
python scripts/np_eval.py --pdf /input/paper.pdf --out /app/work/eval
```

显式指定输入时：

```bash
python scripts/build_nanopubs.py --pdf paper.pdf --out out/ --max-pages 6
python scripts/build_nanopubs.py --pdf paper.pdf --out out/ --question "转染效率是多少？"
python scripts/build_nanopubs.py --text "$(cat body.txt)" --out out/
```

退出码：`0` success ／ `2` partial ／ `3` cannot_determine ／ `4` 输入错误。**非 0 不是失败，是状态**，按"状态处置"处理，不要重试同一命令。

`--max-pages` 只用于先确认版式判断正确；正式运行不加，否则断言只覆盖前几页。

## 输出物

| 文件 | 内容 | 谁读 |
|---|---|---|
| `result.json` | 权威结果：来源、断言数组、统计、质控、不确定项、变更记录 | 程序 / 评分 |
| `source.txt` | 规范文本，所有 `char_start/char_end` 都指向它 | 复核者 |
| `nanopubs.jsonl` | 一行一条断言，便于流式入库 | 下游管线 |
| `claims.csv` | 断言/关系/位置/问题一览，可直接进表格 | 人工抽查 |
| `assertions.md` | 核对表：断言 + 位置 + 证据类型 + 质量问题 | 人工复核 |
| `validation.json` | 自校验结果与通过率 | 评审 |
| `comparison.md` | 基线对照（仅在跑了 `np_eval.py` 时产生） | 评审 |

`result.json` 有一条断言时约 3KB，20 页论文约 1MB。**不要整份打印到对话里**，用下面的定向查询：

```bash
python - <<'EOF'
import json; d=json.load(open('/app/output/result.json'))
print(d['run_status'], d['statistics'])
print([ (c['assertion_id'], c['assertion']['relation']['id']) for c in d['nanopublications'][:10] ])
EOF
```

## 每条断言的七层字段

| 层 | 字段 | 说明 |
|---|---|---|
| 断言 | `assertion.text` | 原文片段，逐字，不重写 |
| 主体与关系 | `assertion.subject/relation/object` | 主语、受控关系 id、宾语；被动语态已归位 |
| 条件 | `assertion.conditions` | `in vitro`、`at pH 7.4`、`Although …,` 等限定 |
| 数值 | `assertion.quantities` | `{raw, unit, value}`，`raw` 必须出现在 `quote` 内 |
| 置信度依据 | `assertion.certainty` | `asserted/suggested/hypothesized` + 触发线索 |
| 证据 | `evidence.quote/locator/support/sufficiency` | 页码、块号、bbox、字符偏移、直接/间接 |
| 来源 | `provenance.*` + `nanopub_id` | 论文、作者、年份、DOI、版本 hash、`locator_uri` |

`nanopub_id` 由 `源文件 hash + 主体 + 关系 + 宾语 + 极性 + 证据前缀 + 页码` 算出：同一句话重复出现只留一条，换版本则 id 变化，可直接用于去重与合并。

字段的机器可读约束在 `assets/result.schema.json`，逐字段定义与真实样例在 `references/field-dictionary.md`。

## 最小示例

`assets/examples/` 里有一组可直接跑的输入，用来自查链路是否通：

```bash
python scripts/build_nanopubs.py --case assets/examples/case.json --out out/example
python scripts/validate_result.py out/example
```

`assets/examples/paper.txt` 是 9 句的材料，跑出 8 条断言；`assets/examples/expected-output.json` 是同一份材料跑出的结果，只保留 3 条断言用于展示字段结构，**标注为例示，不是正式案例结果**。

## 质量规则与处置

`np_core.RULES` 与 `assets/quality-rules.json` 一致，共 13 条。P1 阻断（必须回原文确认），P2 提示（可保留但要标注），P3 记录。

| 规则 | 级别 | 判定 |
|---|---|---|
| NP001 断言过载 | P1 | 宾语里还有第二个谓词 |
| NP002 主体未决 | P1 | 代词主语且无先行词 |
| NP003 主体泛指 | P2 | `this/studies/results` 之类 |
| NP004 断言过宽 | P2 | 因果断言无条件限定且含绝对量词 |
| NP005 证据不足 | P1 | 缺主体/宾语/数值，`sufficiency.score < 1` |
| NP006 数值无据 | P2 | 数值不在证据片段内 |
| NP007 数值冲突 | P2 | 同主体同量纲在不同位置取值不同 |
| NP008 关系夸大 | P1 | 证据是相关性表述，关系被判为因果 |
| NP009 来源缺失 | P2 | DOI/年份/期刊缺失 |
| NP010 仅引用支撑 | P2 | 证据很短且只挂引用 |
| NP011 图表证据 | P3 | 断言引用 Fig./Table，证据在图表 |
| NP012 重复断言 | P3 | 已按四元组合并 |
| NP013 谓词未验证 | P2 | 谓词不在受控词表，关系退化为 `related_to` |

处置原则：P1 逐条回原文确认，确认不了就降级为 `indirect` 或在 `uncertainties` 里写明；不要为了让规则变绿而删断言。

## 状态处置

| 状态 | 含义 | 必须做的动作 |
|---|---|---|
| `success` | 文字层完整、断言已绑定 | 正常交付，附 `validation.json` |
| `partial` | 部分页无文字层 / 断言过少 / 有数值冲突 | 先讲受限范围，再交付已解析部分，列出 `uncertainties` |
| `cannot_determine` | 加密、全扫描件、没有可拆的谓词、找不到材料 | 停止交付断言，说明原因与人工接管方式（补密码、接 OCR、给正文） |

`status_reasons` 与 `uncertainties` 原样转述给用户，不改写含义。区分"材料未报告"与"我们没读出来"——前者写 `not_reported`，后者写进 `uncertainties`。

## 与案例契约对齐

平台每个案例可能带自己的 `output_contract`。脚本会自动识别 `output_contract / required_fields` 等键，按名字映射到本结构；映射不上的字段置 `null` 并记入 `contract_gaps`，**不编造内容填空**。

`case_id` 优先取案例里的值，其次用 `--case-id`，最后用输入文件名。顶层始终保留 `schema_version / case_id / run_status / source / nanopublications / statistics / quality_report / uncertainties / change_log`。

## 预算与错误处理

一次 20 页论文的完整链路约 14 秒、1 次脚本执行、0 次模型调用。整个任务按"脚本跑完 → 抽查 3–5 条 → 定向修正 → 再校验"推进，模型请求控制在个位数。

- 脚本报 `ModuleNotFoundError: pymupdf` → 只缺依赖，装完重跑同一命令
- 报 `paper_layout 不可用` → `scripts/paper_layout.py` 被删或改名，恢复文件后重跑
- 输出 `claims: 0` → 材料没有可读谓词，按 `cannot_determine` 处理，改用 `--text` 传正文
- 用户要中文结论 → 断言保留英文原文（改了就不可逐字复核），另给中文摘要字段，不要替换原文

## 交付前自查

- [ ] `validate_result.py` 返回 `status: pass`，`quote_verbatim_rate` 与 `locator_rate` 均为 1.0
- [ ] `statistics.claims` 与 `nanopublications` 条数一致
- [ ] 抽查 3 条断言：`quote` 能在 PDF 对应页找到，原文一字不差
- [ ] 抽查 1 条 `support: indirect`：能说明间接在哪（antecedent 或图表）
- [ ] `uncertainties` 覆盖了无法判断的页、片段和来源缺口
- [ ] `review_queue` 与 P1 标记一一对应
- [ ] 没有把整份 `result.json` 打印进对话

## 已知边界

- 断言粒度到"从句级"，不做跨句推理；跨句因果链需要人工或二次加工
- 关系类型来自受控词表与谓词映射，`related_to` 表示未验证，不是"无关系"
- 表格只通过正文引用关联，不把表格单元格拆成断言
- 图区内的文字（刻度、面板字母）不进正文，图注可以成为证据
- 中文论文可用，但分词与主语识别按英文规则设计，效果弱于英文
- 扫描件、竖排、加密 PDF 不处理，如实标注

方法细节：拆解判据见 `references/decomposition-rules.md`，证据与质控判据见 `references/evidence-binding.md`，调用与契约适配见 `references/usage.md`，异常与降级见 `references/troubleshooting.md`。
