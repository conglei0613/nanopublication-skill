#!/usr/bin/env python3
"""Compare a paragraph-level baseline with the skill pipeline on the same paper.

The baseline is implemented here, not measured on another agent: it moves each
paragraph into one "assertion" field with page-level location only, which is the
shape a reader gets without any decomposition rules. It exists to show which
fields and which guarantees the pipeline adds, not to score a competitor.

Usage: python np_eval.py --pdf paper.pdf --out out/ [--max-pages N]
Exit codes: 0 comparison written, 4 bad input.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import build_nanopubs as bp  # noqa: E402
import np_core as core  # noqa: E402


def baseline_claims(parsed: dict) -> list[dict]:
    """Paragraph-level transfer: one block per assertion, page-level location."""
    out = []
    for item in parsed.get("flow", []):
        if item.get("kind") != "para":
            continue
        text = core.canon(item.get("text", ""))
        if len(text) < 40:
            continue
        out.append({
            "assertion": {"text": text, "relation": {"id": "related_to"}},
            "evidence": {"quote": text, "locator": {"page": item.get("page")},
                         "char_start": None, "char_end": None},
        })
    return out


def metrics(name: str, claims: list[dict], kind: str, text: str, vocab: set[str]) -> dict:
    n = max(1, len(claims))
    words = [len(c["assertion"]["text"].split()) for c in claims]
    def span(c):
        ev = c["evidence"]
        s0 = ev.get("char_start")
        e0 = ev.get("char_end")
        if isinstance(s0, int):
            return s0, e0
        loc = ev.get("locator") or {}
        if isinstance(loc.get("char_start"), int):
            return loc["char_start"], loc["char_end"]
        return None

    spans = [span(c) for c in claims]
    offsets = sum(1 for sp in spans if sp)
    verbatim = sum(1 for sp, c in zip(spans, claims)
                   if sp and text[sp[0]:sp[1]] == c["evidence"]["quote"])
    typed = sum(1 for c in claims
                if c["assertion"].get("relation", {}).get("id") not in (None, "related_to"))
    numbered = sum(1 for c in claims if c["assertion"].get("quantities"))
    conditioned = sum(1 for c in claims if c["assertion"].get("conditions"))
    issues = sum(len(c.get("quality", {}).get("issues", [])) for c in claims)
    multi = 0
    for c in claims:
        verbs = core._candidate_verbs(c["assertion"]["text"])
        if len({v["lemma"] for v in verbs}) >= 2:
            multi += 1
    return {
        "condition": name,
        "assertions": len(claims),
        "mean_words_per_assertion": round(sum(words) / n, 1),
        "assertions_over_40_words": sum(1 for w in words if w > 40),
        "assertions_with_two_predicate_cues": multi,
        "char_offset_coverage": round(offsets / n, 3),
        "verbatim_quote_rate": round(verbatim / n, 3),
        "typed_relation_rate": round(typed / n, 3),
        "assertions_with_quantities": numbered,
        "assertions_with_conditions": conditioned,
        "quality_findings": issues,
        "evidence_chars_mean": round(
            sum(len(c["evidence"]["quote"]) for c in claims) / n, 1),
        "mode": kind,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="对照：段落级基线与本 Skill 管线")
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--out", default="out")
    ap.add_argument("--max-pages", type=int, default=None)
    args = ap.parse_args(argv)

    parsed = bp.parse_pdf_bundle(args.pdf, args.max_pages)
    source = core.build_source(parsed)
    prov = bp.build_provenance(parsed, args.pdf, {})

    skill_claims, fragments = core.extract_claims(source)
    for c in skill_claims:
        c["quality"]["issues"] = core.qc_claim(c, prov)
    skill_claims, _merged = core.dedupe_claims(skill_claims)

    base = baseline_claims(parsed)
    vocab_path = os.path.join(os.path.dirname(HERE), "assets", "relation-vocab.json")
    vocab = set(json.load(open(vocab_path, encoding="utf-8"))["relations"]) \
        if os.path.exists(vocab_path) else set()

    rows = [metrics("baseline_paragraph", base, "段落级搬运", source["text"], vocab),
            metrics("skill_nanopub", skill_claims, "断言级绑定", source["text"], vocab)]

    os.makedirs(args.out, exist_ok=True)
    report = {
        "paper": prov.get("paper"),
        "doi": prov.get("doi"),
        "pages": prov.get("n_pages"),
        "baseline_definition": "每个正文段落整体作为一个断言，仅页码定位，无偏移、无关系类型、无质控",
        "skill_version": prov.get("version"),
        "rows": rows,
        "fragments_not_asserted": len(fragments),
    }
    with open(os.path.join(args.out, "comparison.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=1)

    b, s = rows
    lines = [
        "# 对照结果", "",
        f"- 论文：{report['paper']}（{report['pages']} 页）",
        f"- 基线定义：{report['baseline_definition']}",
        f"- 管线版本：`{report['skill_version']}`", "",
        "| 指标 | 基线 | 本 Skill |",
        "|---|---|---|",
    ]
    labels = {
        "assertions": "断言条数", "mean_words_per_assertion": "平均每条词数",
        "assertions_over_40_words": "超过 40 词的断言数",
        "assertions_with_two_predicate_cues": "含多个谓词线索（含不定式/从句，非缺陷计数）",
        "char_offset_coverage": "字符级偏移覆盖率",
        "verbatim_quote_rate": "证据逐字命中率",
        "typed_relation_rate": "关系类型化比例",
        "assertions_with_quantities": "捕获数值的断言数",
        "assertions_with_conditions": "捕获条件的断言数",
        "quality_findings": "质控记录条数",
        "evidence_chars_mean": "证据平均字符数",
    }
    for key, label in labels.items():
        lines.append(f"| {label} | {b[key]} | {s[key]} |")
    lines += ["", "说明：基线是本脚本实现的段落级搬运，用于说明字段与保证的差异，"
                  "不代表对某个 Agent 的实测分数。"]
    with open(os.path.join(args.out, "comparison.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print(json.dumps({"baseline": b, "skill": s}, ensure_ascii=False, indent=1)[:1500])
    return 0


if __name__ == "__main__":
    sys.exit(main())
