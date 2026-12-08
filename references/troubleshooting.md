# 异常与降级

原则：先判断能不能给出可复核的结果；不能，就如实说明并给出人工接管位置。任何情况下都不补造断言、不伪造页码、不把"没读出来"写成"论文没说"。

## 输入层

| 现象 | 退出码/表现 | 处置 |
|---|---|---|
| `/input` 里没有 `case.json`，也没有材料 | 3，`status_reasons: ["no_input_material"]` | 确认案例是否只给了正文；用 `--text` 或 `--pdf` 显式指定后重跑 |
| `case.json` 里的路径存在但文件缺失 | 走"找不到材料"分支 | 不要按路径字符串硬读；提示用户补齐文件 |
| PDF 加密需要密码 | 3，`reasons: ["encrypted_pdf_requires_password"]` | 说明需要解密副本或密码，停止拆解 |
| 全部页面无文字层（扫描件） | 3，`reasons: ["no_text_layer_all_pages"]` | 说明需要 OCR；若环境有 OCR 工具，先 OCR 再跑，不要凭图像猜内容 |
| 部分页无文字层 | 2，`reasons: ["pages_needing_ocr:4,5"]` | 交付已解析部分，`uncertainties` 列出受影响页，明确"这几页的断言缺失" |
| 文字层有私有区/替换字符 | 2，块号进 `uncertainties` | 保留原样，不猜符号；提示对照页面图像 |
| 材料是图片（jpg/png） | 4 或不支持 | 直接说明本 Skill 只处理 PDF 与文本，需先转换 |

## 抽取层

| 现象 | 表现 | 处置 |
|---|---|---|
| 断言数为 0 | 3，`reasons: ["no_claim_extracted"]` | 看 `fragments` 的原因：`no_finite_predicate` 多说明材料是列表/表格为主，`meta_statement` 多说明是综述前言；可改用 `--text` 传纯正文 |
| 断言数远少于页数（<5 条） | 2，`reasons: ["very_few_claims"]` | 检查是否传了 `--max-pages`；检查 `reading_order.columns_per_page`，双栏论文被判成 1 栏说明版面识别失败 |
| 一条断言跨两句 | `assertion.text` 里出现两个句号 | 报告为已知问题，人工在 `decomposition-rules.md` 的缩写表里补词；不要手工改 `result.json` |
| 主体明显错位（状语被当主语） | NP001/NP005 会标出 | 记一条 `uncertainties`，说明该条主体不可靠；需要时用 `discourse_markers` 与 `quote` 人工判定 |
| 关系全是 `related_to` | NP013 占比高 | 说明谓词未命中词表；引用时按"未验证关系"处理，或扩词表后重跑 |

## 证据层

| 现象 | 表现 | 处置 |
|---|---|---|
| 断言找不到支撑片段 | 不会发生：片段就是断言本身 | 若主体靠继承，则 `support: indirect` 且 `antecedent` 非空——这是"片段不自足"，不是"没证据" |
| 断言与证据冲突 | NP007 列出两处数值与互指 `peers` | 两条都保留，标冲突，交人工裁定；不静默择一 |
| 证据跨图表 | `cross_refs` 非空，`support: indirect` | 若能定位到图注，`caption_block` 已给出；正文没写的数值不要从图里"读"出来 |
| 表格里的数值 | 不进断言 | 表格只作为引用目标；需要表格数值时，正文引用处会带 `Table N` 标签，断言仍是正文那句 |

## 校验层

| 校验结果 | 含义 | 处置 |
|---|---|---|
| `V001` 缺顶层字段 | 契约字段被覆盖或脚本版本不一致 | 重跑 `build_nanopubs.py`，不要手工补 JSON |
| `V002` 文本 hash 不一致 | `source.txt` 被改过 | 以 `result.json` 的 `source_text.sha256` 为准重跑；不要改 `source.txt` |
| `V003` quote 不一致 | 文本被规范化后与记录不同 | 说明该条不可逐字复核，剔除或重跑；这是硬失败 |
| `V007` 关系不在词表 | 词表与代码不同步 | 同步 `assets/relation-vocab.json` 与 `np_core.RELATION_OF_LEMMA` |
| `V010` review_queue 不一致 | P1 标记与队列脱节 | 重跑脚本生成，不手改 |
| `V011` jsonl 与 json 条数不一致 | 写入中断 | 重跑；写盘是整文件覆盖，不会残留半行 |

## 环境层

| 报错 | 原因 | 处置 |
|---|---|---|
| `ModuleNotFoundError: pymupdf` | 缺依赖 | `pip install pymupdf`，重跑同一命令 |
| `paper_layout 不可用` | `scripts/paper_layout.py` 缺失或改名 | 恢复该文件；它是版面内核，不能省 |
| `MemoryError`（上百页 PDF） | 一次解析全部页 | 用 `--max-pages` 分批，合并时注意 `case_id` 与本批次页范围 |
| 输出目录不可写 | 权限 | 换 `--out` 到可写目录，交付时说明产物位置 |

## 不能做的事

- 不因为"断言太少不好看"而把 `fragments` 强行包装成断言。
- 不因为"规则标红"而删掉断言；要么修正证据，要么保留标记。
- 不在 `result.json` 里写"已核对""已验证"之类自述，核对结论由 `validation.json` 给出。
- 不推测论文未报告的内容；未报告写 `not_reported`，冲突写两条并标 `conflict`。
