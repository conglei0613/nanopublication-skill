# 调用与案例适配

## 输入从哪来

平台把材料放在 `/input`：`case.json` 说明案例（含材料路径、任务、输出契约），`task.md` 说明要做什么。脚本按下面的顺序找材料，找到就用，全找不到才报 `cannot_determine`：

1. `--pdf` 显式指定
2. `case.json` 里以 `.pdf` 结尾且文件真实存在的字符串
3. `case.json` 里以 `.txt/.md` 结尾且存在的文件
4. `--text` 传入的正文
5. `case.json` 里长度 >400 的正文型字段（`text/content/material/body/full_text`）

"文件存在"是判据：案例里写了路径但文件缺失时，脚本不会把路径当成内容读。

## 三条命令的用法

```bash
# 抽取（默认读 /input，写 /app/output）
python scripts/build_nanopubs.py

# 指定材料与输出目录
python scripts/build_nanopubs.py --pdf /input/paper.pdf --out /app/output

# 带问题（可重复；也可写在 task.md 里，脚本会自动抓问号结尾的行）
python scripts/build_nanopubs.py --question "LNPs 的转染效率是多少？"

# 只先确认版式判断正确，再正式跑
python scripts/build_nanopubs.py --max-pages 4 --out /app/work/peek
```

```bash
# 自校验（会写 validation.json，通过返回 0，有问题返回 1）
python scripts/validate_result.py /app/output

# 对照（同一篇论文，段落级基线 vs 本管线，写 comparison.json/.md）
python scripts/np_eval.py --pdf /input/paper.pdf --out /app/work/eval
```

参数表：

| 参数 | 默认 | 说明 |
|---|---|---|
| `--case` | `/input/case.json` | 案例文件 |
| `--task` | `/input/task.md` | 任务说明 |
| `--pdf` | 自动发现 | 直接指定 PDF |
| `--text` | 无 | 直接传正文 |
| `--out` | `/app/output`（存在 `/app` 时） | 输出目录 |
| `--max-pages` | 全部 | 只解析前 N 页 |
| `--max-claims` | 不限 | 断言上限，用于超长文档控量 |
| `--question` | 无 | 追加问题，可重复 |
| `--case-id` | 自动 | 覆盖 `case_id` |

## 和案例输出契约对齐

案例可能带 `output_contract`、`required_fields`、`output_fields` 之类的键。脚本按字段名映射，映射表在 `build_nanopubs.py` 的 `CONTRACT_MAP`：

| 案例字段名（小写、去符号后包含） | 映射到 |
|---|---|
| `nanopublications` / `assertions` / `claims` / `evidence` | `nanopublications` |
| `sources` / `source` / `provenance` | `source` |
| `status` / `run_status` | `run_status` |
| `summary` / `statistics` | `statistics` |
| `quality` / `quality_report` | `quality_report` |
| `uncertainty` / `uncertainties` | `uncertainties` |
| `answers` / `questions` | `answers` |
| `case_id` | `case_id` |

映射不上时置 `null` 并记一条 `contract_gaps`，**不编内容填空**。契约字段与原生字段同时存在，互不覆盖。

## 输出怎么读

按顺序看，不要在对话里整份打印：

```bash
python - <<'EOF'
import json
d = json.load(open('/app/output/result.json'))
print('状态:', d['run_status'], d['status_reasons'])
print('统计:', d['statistics'])
print('按规则:', d['quality_report']['issues_by_rule'])
print('待复核:', d['quality_report']['review_queue'][:10])
print('不确定项:', [u['issue'] for u in d['uncertainties']][:5])
EOF
```

要某一条的细节，用 `assertion_id` 取（见 `references/evidence-binding.md` 末尾的片段）。

## 预算

20 页综述实测：解析 8 秒、抽取 4 秒、校验 1 秒，合计 14 秒；模型调用 0 次。整轮任务按"跑脚本 → 看统计 → 抽查 3–5 条 → 定向修正 → 再校验"推进，模型请求通常不超过 5 次。

`result.json` 体积约每题 3KB × 断言数。20 页约 1MB，**不要读进上下文**；用上面的定向查询，或读 `claims.csv` 的前 20 行。

## 复用与二次开发

- 换关系词表：改 `assets/relation-vocab.json` 与 `np_core.RELATION_OF_LEMMA`，两处必须一致，否则 `validate_result.py` 报 V007。
- 加规则：在 `np_core.RULES` 加一条，在 `qc_claim` 里实现，同步 `assets/quality-rules.json`。
- 换版面解析器：`paper_layout.py` 只需提供 `blocks`（含 `id/page/bbox/type/text/section_id`）与 `flow`（`para/heading/caption` 序列），其余环节不依赖 PDF。
- 接下游：`nanopubs.jsonl` 一行一条，字段与 `result.json` 中同名对象一致，可直接入库或喂检索。

## 语言

论文是英文时，断言保留英文原文：一改就不再逐字可复核。中文问答需要时，另给中文摘要，不替换 `assertion.text`。

问题语言与论文语言不一致时，检索会因词面不重叠返回 `cannot_determine`。这不是失败，是诚实返回：把问题改写成论文语言再问一次即可。
