#!/usr/bin/env python3
"""Build a nanopublication result from one scientific case.

Reads a case (PDF or text plus task description), decomposes the paper into
atomic claims, binds each claim to a verbatim evidence span, applies quality
rules, and writes a machine-readable result plus a human review sheet.

Usage
-----
python build_nanopubs.py --case /input/case.json --task /input/task.md --out /app/output
python build_nanopubs.py --pdf paper.pdf --out out/          # no case file
python build_nanopubs.py --pdf paper.pdf --out out/ --question "LNPs 的转染效率如何？"

Exit codes: 0 success, 2 partial, 3 cannot determine, 4 bad input.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import np_core as core  # noqa: E402

TEXT_SUFFIXES = (".pdf", ".txt", ".md", ".markdown", ".json")
VENUE_HINTS = ("journal", "proceedings", "reviews", "letters", "communications",
               "nature", "science", "cell", "acs ", "wiley", "elsevier", "springer")


# --------------------------------------------------------------------------- #
# input discovery
# --------------------------------------------------------------------------- #

def _walk(obj, path=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from _walk(v, f"{path}.{k}" if path else k)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _walk(v, f"{path}[{i}]")
    else:
        yield path, obj


def load_case(case_path: str) -> dict:
    if not case_path or not os.path.exists(case_path):
        return {}
    with open(case_path, encoding="utf-8", errors="replace") as fh:
        raw = fh.read()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {"_raw": raw}
    if not isinstance(data, dict):
        return {"_data": data}
    return data


def discover_inputs(case: dict, case_dir: str) -> dict:
    """Find the material, the questions and the output contract in any casing."""
    found = {"pdf": None, "texts": [], "inline_text": None, "questions": [],
             "contract": None, "case_id": None}
    for key, val in _walk(case):
        low = key.lower()
        leaf = low.split(".")[-1].split("[")[0]
        if leaf in ("case_id", "caseid", "id") and isinstance(val, str) and not found["case_id"]:
            found["case_id"] = val
        if leaf in ("output_contract", "outputcontract", "contract", "required_fields",
                    "output_fields"):
            found["contract"] = val
        if leaf in ("question", "questions", "query", "queries", "tasks") and isinstance(val, str):
            found["questions"].append(val)
        if isinstance(val, str) and len(val) < 400:
            if val.lower().endswith(".pdf"):
                cand = val if os.path.isabs(val) else os.path.join(case_dir, val)
                if os.path.exists(cand):
                    found["pdf"] = found["pdf"] or cand
            elif val.lower().endswith((".txt", ".md")) and os.path.exists(
                    val if os.path.isabs(val) else os.path.join(case_dir, val)):
                cand = val if os.path.isabs(val) else os.path.join(case_dir, val)
                if cand not in found["texts"]:
                    found["texts"].append(cand)
        if isinstance(val, str) and len(val) > 400 and leaf in (
                "text", "content", "material", "abstract", "body", "full_text", "paper_text"):
            found["inline_text"] = found["inline_text"] or val
    return found


def questions_from_task(task_text: str) -> list[str]:
    out = []
    for line in (task_text or "").splitlines():
        s = line.strip()
        if not s or len(s) < 6:
            continue
        if s.endswith("?") or s.endswith("？"):
            out.append(re.sub(r"^[-*\d.\s）)]+", "", s))
    return out


# --------------------------------------------------------------------------- #
# block construction
# --------------------------------------------------------------------------- #

def blocks_from_text(text: str) -> dict:
    """Synthesise the same block/flow shape the layout parser produces."""
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    blocks, flow = [], []
    section = None
    for i, para in enumerate(paras):
        bid = f"p1b{i}"
        if para.startswith("#") or (len(para) < 90 and not para.rstrip().endswith((".", "。", ";"))):
            title = para.lstrip("# ").strip()
            blocks.append({"id": bid, "page": 1, "order": i, "type": "heading",
                           "text": title, "bbox": None, "section_id": None})
            section = title
            flow.append({"kind": "heading", "text": title, "block_ids": [bid], "page": 1,
                         "level": 2})
            continue
        blocks.append({"id": bid, "page": 1, "order": i, "type": "paragraph",
                       "text": para, "bbox": None, "section_id": None})
        flow.append({"kind": "para", "text": para, "block_ids": [bid], "page": 1,
                     "_section": section})
    return {"blocks": blocks, "flow": flow, "sections": [],
            "document": {"path": "inline", "sha256": hashlib.sha256(text.encode()).hexdigest()[:16],
                         "n_pages": 1, "title": paras[0][:200] if paras else None,
                         "doi": None, "meta": []},
            "parse_status": {"status": "success", "reasons": [], "pages_needs_ocr": [],
                             "glyph_loss_blocks": [], "text_chars": len(text)},
            "uncertainties": [], "tables": [], "figures": []}


def parse_pdf_bundle(path: str, max_pages: int | None = None) -> dict:
    try:
        import paper_layout
    except ImportError as exc:
        raise SystemExit(f"paper_layout 不可用，无法解析 PDF：{exc}")
    return paper_layout.parse_pdf(path, max_pages=max_pages, want_tables=True, figure_dir=None)


# --------------------------------------------------------------------------- #
# provenance
# --------------------------------------------------------------------------- #

YEAR_RE = re.compile(r"\b(19|20)\d{2}\b")
DOI_RE = re.compile(r"\b10\.\d{4,9}/[-._;()/:A-Za-z0-9]+\b")
EMAIL_RE = re.compile(r"\S+@\S+")


HEADER_RE = re.compile(
    r"([A-Z][A-Za-z&\.,\-\s]{4,70}?)\s+(\d{1,4})\s*\((\d{4})\)\s*([A-Za-z0-9]+)")


def _running_header(parsed: dict) -> tuple[str | None, int | None, str | None]:
    """Journal, year and volume live in the page header, not in the meta blocks."""
    texts = [f.get("text", "") for f in parsed.get("page_furniture", [])]
    texts += [b.get("text", "") for b in parsed.get("blocks", [])[:6]]
    for t in texts:
        m = HEADER_RE.search(t or "")
        if m:
            return m.group(1).strip(" .,"), int(m.group(3)), m.group(2)
    return None, None, None


def _clean_authors(raw: str) -> list[str]:
    out = []
    for part in re.split(r",|\band\b|;", raw):
        name = re.sub(r"[⇑*†‡§\u2020\u2021]+", "", part)
        name = re.sub(r"\s+[a-z](?:\s*,)?$", "", name.strip())
        name = name.strip(" ,.\u00a0")
        if len(name) > 3 and re.search(r"[A-Za-z]{2}", name) and "@" not in name:
            out.append(name)
    return out[:12]


def build_provenance(parsed: dict, src_path: str, parsed_input: dict) -> dict:
    doc = parsed.get("document", {})
    meta = doc.get("meta") or []
    journal, header_year, volume = _running_header(parsed)
    head = " ".join(meta[:6])
    text_head = " ".join(b.get("text", "") for b in parsed.get("blocks", [])[:4])
    blob = f"{head} {text_head}"
    doi = doc.get("doi") or (DOI_RE.search(blob).group(0) if DOI_RE.search(blob) else None)
    years = YEAR_RE.findall(blob)
    year = header_year
    if year is None and years:
        year = int(max(int(y) for y in years))
    venue = journal
    if not venue:
        for m in meta:
            low = m.lower()
            if any(h in low for h in VENUE_HINTS) or re.search(r"\(\d{4}\)", m):
                venue = m.strip()[:160]
                break
    authors: list[str] = []
    for m in meta[:4]:
        if re.search(r"\d", m) or (venue and m.strip() == venue[:160]) or len(m) > 200:
            continue
        if re.search(r"[A-Z][a-z]+", m):
            authors = _clean_authors(m)
            if authors:
                break
    src_sha = doc.get("sha256") or hashlib.sha256(
        (parsed_input.get("_raw") or "").encode()).hexdigest()[:16]
    return {
        "paper": doc.get("title"),
        "authors": authors,
        "year": year,
        "venue": venue,
        "doi": doi,
        "version": f"file-sha256:{src_sha}/parser:{parsed.get('parser', 'column-band-v1')}"
                   f"/core:{core.CORE_ID}",
        "source_sha256": src_sha,
        "source_file": os.path.basename(src_path or "inline"),
        "n_pages": doc.get("n_pages"),
        "language": doc.get("language_guess"),
        "retrieved_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "retrieval_method": "local file parse (PyMuPDF layout model), no network fetch",
    }


# --------------------------------------------------------------------------- #
# output
# --------------------------------------------------------------------------- #

CONTRACT_MAP = {
    "nanopublications": "nanopublications",
    "assertions": "nanopublications",
    "claims": "nanopublications",
    "evidence": "nanopublications",
    "sources": "source",
    "source": "source",
    "provenance": "source",
    "case_id": "case_id",
    "status": "run_status",
    "run_status": "run_status",
    "summary": "statistics",
    "statistics": "statistics",
    "quality": "quality_report",
    "quality_report": "quality_report",
    "uncertainty": "uncertainties",
    "uncertainties": "uncertainties",
    "answers": "answers",
    "questions": "answers",
    "output_contract": "output_contract",
}


def apply_contract(result: dict, contract) -> tuple[dict, list[dict]]:
    gaps = []
    if not contract:
        return result, gaps
    if isinstance(contract, dict):
        fields = list(contract.keys())
    elif isinstance(contract, list):
        fields = [f if isinstance(f, str) else str(f) for f in contract]
    else:
        return result, gaps
    for f in fields:
        if f in result:
            continue
        target = CONTRACT_MAP.get(re.sub(r"[^a-z_]", "", f.lower()))
        if target and target in result:
            result[f] = result[target]
        else:
            result[f] = None
            gaps.append({"field": f, "reason": "no deterministic mapping; left null"})
    return result, gaps


def write_outputs(out_dir: str, result: dict, claims: list[dict], fragments: list[dict],
                  source: dict | None = None) -> dict:
    os.makedirs(out_dir, exist_ok=True)
    paths = {}
    if source is not None:
        sp = os.path.join(out_dir, "source.txt")
        with open(sp, "w", encoding="utf-8") as fh:
            fh.write(source["text"])
        paths["source"] = sp
        result["source_text"] = {"file": "source.txt", "sha256": source["sha256"],
                                 "chars": len(source["text"]),
                                 "units": [{k: u[k] for k in ("unit_id", "kind", "page",
                                                              "block_ids", "start", "end")}
                                           for u in source["units"]]}
    rp = os.path.join(out_dir, "result.json")
    with open(rp, "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=1)
    paths["result"] = rp

    jp = os.path.join(out_dir, "nanopubs.jsonl")
    with open(jp, "w", encoding="utf-8") as fh:
        for c in claims:
            fh.write(json.dumps(c, ensure_ascii=False) + "\n")
    paths["jsonl"] = jp

    cp = os.path.join(out_dir, "claims.csv")
    with open(cp, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "claim", "subject", "relation", "object", "certainty",
                    "page", "block", "char_start", "char_end", "support", "issues"])
        for c in claims:
            a, e = c["assertion"], c["evidence"]
            w.writerow([c["nanopub_id"], a["text"], a["subject"]["label"],
                        a["relation"]["id"], a["object"]["label"], a["certainty"]["level"],
                        e["locator"]["page"], e["locator"]["block_id"],
                        e["locator"]["char_start"], e["locator"]["char_end"],
                        e["support"],
                        ";".join(i["rule_id"] for i in c["quality"]["issues"])])
    paths["csv"] = cp

    mp = os.path.join(out_dir, "assertions.md")
    with open(mp, "w", encoding="utf-8") as fh:
        fh.write(render_review_markdown(result, claims, fragments))
    paths["md"] = mp
    return paths


def render_review_markdown(result: dict, claims: list[dict], fragments: list[dict]) -> str:
    src = result["source"]
    st = result["statistics"]
    lines = [
        "# 断言与证据核对表", "",
        f"- 论文：{src.get('paper')}",
        f"- 作者：{', '.join(src.get('authors') or []) or '未识别'}",
        f"- 年份：{src.get('year')}　来源标识：{src.get('doi') or '无 DOI'}",
        f"- 版本：`{src.get('version')}`",
        f"- 运行状态：**{result['run_status']}**　断言 {st.get('claims', 0)} 条"
        f"（直接证据 {st.get('evidence_direct', 0)}／间接 {st.get('evidence_indirect', 0)}）",
        "", "## 断言清单", "",
        "| ID | 断言（原文片段） | 关系 | 位置 | 证据类型 | 质量问题 |",
        "|---|---|---|---|---|---|",
    ]
    for c in claims:
        a, e = c["assertion"], c["evidence"]
        issues = ",".join(i["rule_id"] for i in c["quality"]["issues"]) or "-"
        text = a["text"].replace("|", "\\|")
        if len(text) > 220:
            text = text[:217] + "..."
        lines.append(
            f"| {c['assertion_id']} | {text} | {a['relation']['id']} | "
            f"p{e['locator']['page']}·{e['locator']['block_id']} "
            f"@{e['locator']['char_start']}-{e['locator']['char_end']} | "
            f"{e['support']} | {issues} |")
    if result["uncertainties"]:
        lines += ["", "## 不确定项", ""]
        for u in result["uncertainties"]:
            lines.append(f"- {u.get('scope')}：{u.get('issue')} → {u.get('action')}")
    if fragments:
        lines += ["", "## 未能拆成断言的片段", "",
                  "以下片段没有可判定的谓词，保持原样列出，不计入断言数。", ""]
        for f in fragments[:15]:
            lines.append(f"- p{f['page']}·{f['block_id']}：{f['text'][:160]}")
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- #
# pipeline
# --------------------------------------------------------------------------- #

def run(args) -> int:
    input_root = "/input" if os.path.isdir("/input") else os.getcwd()
    case_path = args.case or os.path.join(input_root, "case.json")
    task_path = args.task or os.path.join(input_root, "task.md")
    case = load_case(case_path)
    case_dir = os.path.dirname(os.path.abspath(case_path)) if os.path.exists(case_path) else input_root
    disc = discover_inputs(case, case_dir)
    task_text = ""
    if os.path.exists(task_path):
        with open(task_path, encoding="utf-8", errors="replace") as fh:
            task_text = fh.read()
    elif isinstance(case.get("task"), str):
        task_text = case["task"]

    src_path = args.pdf or disc["pdf"]
    parsed_input = case
    if src_path:
        parsed = parse_pdf_bundle(src_path, args.max_pages)
        src_label = src_path
    elif disc["texts"]:
        with open(disc["texts"][0], encoding="utf-8", errors="replace") as fh:
            parsed = blocks_from_text(fh.read())
        src_label = disc["texts"][0]
    elif args.text:
        parsed = blocks_from_text(args.text)
        src_label = "inline-text"
    elif disc["inline_text"]:
        parsed = blocks_from_text(disc["inline_text"])
        src_label = "case-inline-text"
    else:
        result = {
            "schema_version": core.SCHEMA_VERSION, "case_id": disc["case_id"],
            "run_status": "cannot_determine",
            "status_reasons": ["no_input_material"],
            "message": "未在 case.json/task.md 中找到 PDF 或正文文本，无法拆分断言",
            "source": {}, "nanopublications": [],
            "statistics": {"units": 0, "chars": 0, "claims": 0, "evidence_direct": 0,
                           "evidence_indirect": 0},
            "quality_report": {}, "uncertainties": [
                {"scope": "input", "issue": "没有可用材料",
                 "action": "确认 case.json 指向的 PDF 是否存在，或用 --pdf 显式指定"}],
            "change_log": [{"step": "discover_input", "action": "no material found"}],
        }
        if os.path.isdir(args.out):
            write_outputs(args.out, result, [], [])
        print(json.dumps({"status": "cannot_determine", "reason": "no_input_material"}))
        return 3

    # ---- evidence layer ----
    if "flow" not in parsed or not parsed.get("flow"):
        parsed["flow"] = [{"kind": "para", "text": b["text"], "block_ids": [b["id"]],
                           "page": b.get("page", 1)}
                          for b in parsed.get("blocks", []) if b.get("type") == "paragraph"]
    source = core.build_source(parsed)
    prov = build_provenance(parsed, src_label, parsed_input)

    # ---- claims ----
    claims, fragments = core.extract_claims(source, max_claims=args.max_claims)
    if not claims:
        result = {
            "schema_version": core.SCHEMA_VERSION, "case_id": disc["case_id"],
            "run_status": "cannot_determine",
            "status_reasons": ["no_claim_extracted"],
            "source": prov, "nanopublications": [],
            "statistics": {"units": len(source["units"]), "chars": len(source["text"]),
                           "claims": 0, "evidence_direct": 0, "evidence_indirect": 0},
            "quality_report": {}, "uncertainties": parsed.get("uncertainties", []) + [
                {"scope": "document", "issue": "未从材料中提取到带谓词的断言",
                 "action": "检查文字层或改用 --text 传入正文"}],
            "change_log": [{"step": "extract_claims", "claims": 0}],
        }
        write_outputs(args.out, result, [], fragments)
        print(json.dumps({"status": "cannot_determine", "claims": 0}))
        return 3

    conflicts = core.qc_numeric_conflicts(claims)
    for c in claims:
        c["quality"]["issues"] = core.qc_claim(c, prov)
        if c["assertion_id"] in conflicts:
            c["quality"]["issues"].extend(conflicts[c["assertion_id"]])
    claims, merged = core.dedupe_claims(claims)

    for c in claims:
        c["nanopub_id"] = core.mint_id(prov, c)
        c["provenance"] = {
            "paper": prov.get("paper"), "authors": prov.get("authors"),
            "year": prov.get("year"), "venue": prov.get("venue"),
            "doi": prov.get("doi"), "version": prov.get("version"),
            "source_sha256": prov.get("source_sha256"),
            "page": c["evidence"]["locator"]["page"],
            "section": c["evidence"]["locator"]["section"],
            "retrieved_at": prov.get("retrieved_at"),
            "locator_uri": core.locator_uri(prov, c["evidence"]["locator"]),
        }
        c["quality"]["needs_review"] = any(
            i["severity"] == "P1" for i in c["quality"]["issues"])
        c.pop("_unit", None)
        c.pop("_seq", None)

    questions = list(dict.fromkeys(
        (args.question or []) + disc["questions"] + questions_from_task(task_text)))
    answers = core.answer_questions(claims, questions) if questions else []

    by_rule: dict[str, int] = {}
    for c in claims:
        for i in c["quality"]["issues"]:
            by_rule[i["rule_id"]] = by_rule.get(i["rule_id"], 0) + 1
    direct = sum(1 for c in claims if c["evidence"]["support"] == "direct")
    status = parsed.get("parse_status", {}).get("status", "success")
    reasons = list(parsed.get("parse_status", {}).get("reasons") or [])
    if status == "success" and len(claims) < 5:
        status = "partial"
        reasons.append("very_few_claims")
    if status == "cannot_determine":
        reasons.append("no_readable_text_layer")

    uncertainties = list(parsed.get("uncertainties", []))
    if fragments:
        uncertainties.append({
            "scope": "document",
            "issue": f"{len(fragments)} 个片段没有可判定的谓词，未拆成断言",
            "action": "已在 assertions.md 的“未能拆成断言的片段”中列出原文，供人工判断"})
    gaps_prov = [k for k in ("doi", "year", "venue") if not prov.get(k)]
    if gaps_prov:
        uncertainties.append({
            "scope": "provenance", "issue": f"来源字段未从 PDF 中识别：{gaps_prov}",
            "action": "断言仍可用页码与块号回溯；如需完整元数据请人工补录 DOI"})

    result = {
        "schema_version": core.SCHEMA_VERSION,
        "case_id": disc["case_id"] or args.case_id or os.path.splitext(
            os.path.basename(src_label))[0],
        "run_status": status,
        "status_reasons": reasons,
        "source": prov,
        "task": {"questions": questions, "task_file": os.path.basename(task_path)},
        "statistics": {
            "units": len(source["units"]),
            "chars": len(source["text"]),
            "claims": len(claims),
            "merged_duplicates": merged,
            "evidence_direct": direct,
            "evidence_indirect": len(claims) - direct,
            "flagged_p1": sum(1 for c in claims if c["quality"]["needs_review"]),
            "fragments": len(fragments),
            "answers": len(answers),
        },
        "nanopublications": claims,
        "answers": answers,
        "quality_report": {
            "rules": {k: {"name": v[0], "severity": v[1], "meaning": v[2]}
                      for k, v in core.RULES.items()},
            "issues_by_rule": by_rule,
            "review_queue": [c["assertion_id"] for c in claims
                             if c["quality"]["needs_review"]],
        },
        "uncertainties": uncertainties,
        "fragments": fragments[:50],
        "change_log": [
            {"step": "parse_layout", "action": "文字层版面还原", "result": status,
             "units": len(source["units"])},
            {"step": "build_source", "action": "生成可定位的规范文本", "chars": len(source["text"]),
             "sha256": source["sha256"][:16]},
            {"step": "extract_claims", "action": "句→分句→断言", "claims": len(claims),
             "fragments": len(fragments)},
            {"step": "bind_evidence", "action": "逐条绑定最小证据片段",
             "direct": direct, "indirect": len(claims) - direct},
            {"step": "quality_check", "action": "按规则判定", "issues": by_rule},
            {"step": "dedupe", "action": "按主体+关系+宾语去重", "merged": merged},
        ],
    }
    result, gaps = apply_contract(result, disc["contract"])
    if gaps:
        result["contract_gaps"] = gaps

    paths = write_outputs(args.out, result, claims, fragments, source)
    print(json.dumps({"status": status, "claims": len(claims), "pages": prov.get("n_pages"),
                      "outputs": {k: os.path.basename(v) for k, v in paths.items()}},
                     ensure_ascii=False))
    return 0 if status == "success" else 2


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="论文断言拆解与证据绑定")
    ap.add_argument("--case", help="case.json 路径，缺省 /input/case.json")
    ap.add_argument("--task", help="task.md 路径，缺省 /input/task.md")
    ap.add_argument("--pdf", help="直接指定 PDF，优先于 case 中的路径")
    ap.add_argument("--text", help="直接传入正文文本")
    ap.add_argument("--out", default="/app/output" if os.path.isdir("/app") else "out",
                    help="输出目录，缺省 /app/output")
    ap.add_argument("--max-pages", type=int, default=None, help="只解析前 N 页")
    ap.add_argument("--max-claims", type=int, default=None, help="断言数量上限")
    ap.add_argument("--question", action="append", help="需要作答的问题，可重复")
    ap.add_argument("--case-id", help="覆盖 case_id")
    return run(ap.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
