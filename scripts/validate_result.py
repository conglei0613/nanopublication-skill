#!/usr/bin/env python3
"""Self-check a nanopublication result.

Every check is mechanical, so a reviewer can rerun it instead of trusting the
prose. Reads the produced result directory, never the network.

Usage: python validate_result.py out/ [--vocab assets/relation-vocab.json]
Exit codes: 0 all checks pass, 1 at least one check failed, 4 bad input.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import np_core as core  # noqa: E402

REQUIRED_TOP = ("schema_version", "case_id", "run_status", "source", "nanopublications",
                "statistics", "quality_report", "uncertainties", "source_text")
REQUIRED_PROV = ("paper", "year", "doi", "venue", "version", "source_sha256", "locator_uri")
REQUIRED_EV = ("quote", "locator", "support", "sufficiency")


def load_vocab(path: str) -> set[str]:
    if not os.path.exists(path):
        return set()
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    rels = data.get("relations", data)
    if isinstance(rels, dict):
        return set(rels)
    return {r["id"] for r in rels} if isinstance(rels, list) else set()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="校验 nanopublication 结果")
    ap.add_argument("out_dir", help="build_nanopubs.py 的输出目录")
    ap.add_argument("--vocab", default=os.path.join(ROOT, "assets", "relation-vocab.json"))
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    rp = os.path.join(args.out_dir, "result.json")
    if not os.path.exists(rp):
        print(json.dumps({"status": "cannot_determine", "reason": "result.json 不存在"}, ensure_ascii=False))
        return 4
    with open(rp, encoding="utf-8") as fh:
        res = json.load(fh)
    vocab = load_vocab(args.vocab)

    failures: list[dict] = []
    warnings: list[dict] = []

    def fail(code: str, detail: str, where: str = ""):
        failures.append({"code": code, "detail": detail, "where": where})

    def warn(code: str, detail: str, where: str = ""):
        warnings.append({"code": code, "detail": detail, "where": where})

    for key in REQUIRED_TOP:
        if key not in res:
            fail("V001", f"缺少顶层字段 {key}")

    text = ""
    st = res.get("source_text") or {}
    sp = os.path.join(args.out_dir, st.get("file", "source.txt"))
    if os.path.exists(sp):
        with open(sp, encoding="utf-8") as fh:
            text = fh.read()
        got = hashlib.sha256(text.encode("utf-8")).hexdigest()
        if st.get("sha256") and got != st["sha256"]:
            fail("V002", "source.txt 与 result.json 记录的 sha256 不一致")
    else:
        fail("V002", "source.txt 缺失，逐字校验无法进行")

    units = st.get("units") or []
    claims = res.get("nanopublications") or []
    ids, npids, verbatim, located = set(), set(), 0, 0

    for c in claims:
        cid = c.get("assertion_id", "?")
        if cid in ids:
            fail("V005", f"assertion_id 重复：{cid}", cid)
        ids.add(cid)
        npid = c.get("nanopub_id")
        if npid in npids:
            fail("V005", f"nanopub_id 重复：{npid}", cid)
        npids.add(npid)

        ev = c.get("evidence") or {}
        for key in REQUIRED_EV:
            if key not in ev:
                fail("V009", f"证据缺少字段 {key}", cid)
        loc = ev.get("locator") or {}
        quote = ev.get("quote", "")
        s, e = loc.get("char_start"), loc.get("char_end")
        if text and isinstance(s, int) and isinstance(e, int):
            if text[s:e] != quote:
                fail("V003", f"quote 与 source.txt[{s}:{e}] 不一致：{text[s:e][:60]!r}", cid)
            else:
                verbatim += 1
            if not any(u["start"] <= s and e <= u["end"] for u in units):
                fail("V004", "证据区间不在任何单元的范围内", cid)
            else:
                located += 1
        else:
            fail("V004", "缺少字符级偏移", cid)
        if not loc.get("block_id") or loc.get("page") is None:
            fail("V004", "缺少页码或块号", cid)

        rel = (c.get("assertion") or {}).get("relation") or {}
        if vocab and rel.get("id") not in vocab:
            fail("V007", f"关系 {rel.get('id')!r} 不在受控词表中", cid)

        for q in (c.get("assertion") or {}).get("quantities") or []:
            token = q.get("raw", "").split()[0].lower() if q.get("raw") else ""
            if token and token not in core.norm_key(quote):
                fail("V008", f"数值 {q.get('raw')} 未出现在证据片段中", cid)

        prov = c.get("provenance") or {}
        missing = [k for k in REQUIRED_PROV if not prov.get(k)]
        if missing:
            warn("V009", f"来源字段缺失 {missing}（不阻断，但影响回溯）", cid)

        if c.get("quality", {}).get("needs_review") and cid not in (
                res["quality_report"].get("review_queue") or []):
            fail("V010", "该条标记为待复核，但不在 review_queue 中", cid)

    stats = res.get("statistics") or {}
    if stats.get("claims") is not None and stats["claims"] != len(claims):
        fail("V012", f"statistics.claims={stats['claims']} 与实际 {len(claims)} 条不一致")

    jp = os.path.join(args.out_dir, "nanopubs.jsonl")
    if os.path.exists(jp):
        with open(jp, encoding="utf-8") as fh:
            lines = [json.loads(l) for l in fh if l.strip()]
        if len(lines) != len(claims):
            fail("V011", f"nanopubs.jsonl 有 {len(lines)} 行，result.json 有 {len(claims)} 条")
        elif {l.get("assertion_id") for l in lines} != ids:
            fail("V011", "nanopubs.jsonl 的 assertion_id 集合与 result.json 不一致")
    else:
        warn("V011", "nanopubs.jsonl 缺失")

    n = max(1, len(claims))
    report = {
        "status": "pass" if not failures else "fail",
        "claims": len(claims),
        "verbatim_quotes": verbatim,
        "locatable_evidence": located,
        "checks": {
            "quote_verbatim_rate": round(verbatim / n, 4),
            "locator_rate": round(located / n, 4),
            "vocab_size": len(vocab),
        },
        "failures": failures[:50],
        "failure_count": len(failures),
        "warnings": warnings[:20],
        "warning_count": len(warnings),
    }
    if not args.quiet:
        print(json.dumps(report, ensure_ascii=False, indent=1))
    out = os.path.join(args.out_dir, "validation.json")
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=1)
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
