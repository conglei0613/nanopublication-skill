# 证据绑定与质量判定

一条断言没有证据，就只是一个句子。这一层的任务：给出**最小充分**的证据片段、可被第三方复算的位置，以及"这条断言目前不可信"的可复现理由。

## 三条不变量

`validate_result.py` 逐条检查，任一不成立即判 fail：

1. **逐字**：`source.txt[char_start:char_end] == evidence.quote`，不做任何规范化后再比。
2. **可定位**：`[char_start, char_end)` 落在 `source_text.units` 某个单元的区间内，且 `locator.block_id` 属于该单元的 `block_ids`。
3. **可回溯**：`provenance` 至少包含 `version`、`source_sha256`、`page`、`locator_uri`。

三者合起来的效果：拿到 `result.json` 和 `source.txt`，不需要 PDF 也能逐条核对；拿到 PDF 也能按页块回到原处。

## 什么算"最小充分"

最小 = 只留支撑这条断言所必需的部分；充分 = 主体、宾语、数值、条件都在片段里。

| 维度 | 判据 | 不满足时 |
|---|---|---|
| 主体在片段内 | `subject.head` 出现在片段实词集合里 | 若主体靠继承而来，记 `antecedent` 并把 `support` 降为 `indirect` |
| 宾语在片段内 | `object.head` 在片段内（宾语为空时不要求） | 降分 |
| 数值在片段内 | 每个 `quantities[].raw` 的首个数出现在片段内 | NP006 |
| 内容充足 | 片段实词 ≥ 4 个 | 分数上限 0.5 |
| 单谓词 | 片段只含一个主谓结构 | NP001 |

`sufficiency.score` 是这四五项里适用项的比例，`1.0` 表示满配。分数不是置信度，只是"片段是否自足"的机械度量。

## 直接证据与间接推论

| `support` | 含义 | 触发 |
|---|---|---|
| `direct` | 片段本身完整支撑，不依赖其他句子 | 默认 |
| `indirect` | 需要外部信息才成立 | 主体继承（`antecedent` 非空）；断言引用图表（`cross_refs` 非空） |

间接不是缺陷，是标注。把间接写成直接，才是这题最想避免的错误。

间接的两条链路都留了可核对入口：

- 主体继承：`evidence.antecedent = {assertion_id, subject, quote, locator}`，能顺着看到主体在原句里是什么。
- 图表引用：`evidence.cross_refs = [{label: "Fig. 2", kind: "figure", caption_block, caption_text}]`，`caption_block` 指回该图注的版面块。

## 十三条质量规则

判定全部是规则，不是模型打分。每条给 `rule_id`、`severity`、`detail`（可复现的具体依据）、`evidence`（触发时用到的值）、`action`。

| ID | 级别 | 判定条件（可复现） |
|---|---|---|
| NP001 | P1 | 宾语按 `and/but/whereas/while/yet/;` 切开后，某一段含限定动词且实词 ≥3 |
| NP002 | P1 | 主体中心词属于 `it/this/these/those/they/such/he/she`，且 `antecedent` 为空 |
| NP003 | P2 | 主体中心词属于 `results/studies/research/data/findings/work/evidence` 等泛指词，且无先行词 |
| NP004 | P2 | 关系族是 `causal` 或 `change`，`conditions` 为空，且原文含 `all/every/always/never/none/completely/entirely` |
| NP005 | P1 | `sufficiency.score < 1.0`，`detail` 列出缺失的具体项 |
| NP006 | P2 | 某条 `quantities[].raw` 的首个数值不在 `quote` 内 |
| NP007 | P2 | 同一 `subject.head` + 同一单位，在不同单元出现两个以上不同数值；两侧都被标出并互指 `peers` |
| NP008 | P1 | 片段含 `associated with/correlated with/related to/linked to`，而关系族被归为 `causal/change`；或片段含推测线索但 `certainty.level == asserted` |
| NP009 | P2 | `provenance` 缺 `doi/year/venue` 之一（不阻断，`detail` 列缺失字段） |
| NP010 | P2 | `citations` 非空且片段实词 ≤8 |
| NP011 | P3 | 片段含 `Fig./Table + 编号`，`cross_refs` 非空 |
| NP012 | P3 | `subject.head + relation.id + object.head + polarity` 四元组与已有断言重复，已合并 |
| NP013 | P2 | `verb_verified == false`，即谓词靠形态回退识别的 |

## 计数与列表的对应

- `quality_report.issues_by_rule`：每条规则命中多少次。
- `quality_report.review_queue`：所有 `needs_review == true` 的断言 id，按阅读顺序。
- 不变量：`needs_review` 为真 ⟺ 存在 P1 问题 ⟺ id 在 `review_queue` 里。`V010` 会检查这一条。

## 怎么用这些结论

1. 先看 `run_status` 和 `statistics`，判断能不能交付。
2. 再看 `issues_by_rule`，如果 NP005 或 NP008 占比高，说明这批断言的证据层需要人工过一遍。
3. 按 `review_queue` 逐条回原文确认。确认成立 → 保留；确认不成立 → 说明原因，不要为了让指标好看而删条目。
4. NP007（数值冲突）必须人工裁定，这部分脚本只负责把冲突摆出来，不替读者选。
5. NP013 的断言可以继续用，但关系类型不可靠，引用时按 `related_to` 处理。

## 复核一个断言的最小操作

```bash
python - <<'EOF'
import json
d = json.load(open('/app/output/result.json'))
c = next(x for x in d['nanopublications'] if x['assertion_id'] == 'a-0025')
txt = open('/app/output/source.txt', encoding='utf-8').read()
loc = c['evidence']['locator']
print('页面', loc['page'] + 1, '块', loc['block_id'], '字符', loc['char_start'], loc['char_end'])
print('逐字一致:', txt[loc['char_start']:loc['char_end']] == c['evidence']['quote'])
print('证据:', c['evidence']['quote'])
print('问题:', [(i['rule_id'], i['severity'], i['detail']) for i in c['quality']['issues']])
EOF
```

输出里的页码是 0 基，转成人读页码要 +1。
