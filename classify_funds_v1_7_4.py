#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""QDII V1.7.4: classify fund strategy and group share classes.

Input: V1.7.3.1 audit JSON.
Outputs: product_groups_v1_7_4.json, product_groups_v1_7_4.csv,
         classification_summary_v1_7_4.json.

This is a conservative name-based classifier. It does not verify investability.
"""
import argparse
import csv
import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

VERSION = "1.7.4"

def load_json(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)

def norm_name(name):
    s = str(name or "").strip()
    # Normalize full-width punctuation and whitespace.
    s = s.replace("（", "(").replace("）", ")").replace("－", "-")
    s = re.sub(r"\s+", "", s)
    return s

def classify(name):
    n = norm_name(name)
    # More specific categories must be checked before broad index matches.
    if any(x in n for x in ("生物科技", "Biotechnology", "NASDAQBiotech")):
        return "NASDAQ_BIOTECH", "纳斯达克生物科技", "SEPARATE", "HIGH"
    if any(x in n for x in ("等权重", "等权", "EqualWeight")):
        return "SP500_EQUAL_WEIGHT", "标普500等权重", "SEPARATE", "HIGH"
    if any(x in n for x in ("增强", "精选", "优选", "策略", "Enhanced")):
        if "纳斯达克" in n or "NASDAQ" in n.upper():
            return "NASDAQ_OTHER_STRATEGY", "纳斯达克其他策略", "SEPARATE", "MEDIUM"
        if "标普500" in n or "S&P500" in n.upper() or "SP500" in n.upper():
            return "SP500_OTHER_STRATEGY", "标普500其他策略", "SEPARATE", "MEDIUM"
        return "OTHER_STRATEGY", "其他策略指数", "SEPARATE", "LOW"
    if any(x in n for x in ("纳斯达克100", "NASDAQ100", "NASDAQ-100")):
        return "NASDAQ_100", "传统纳斯达克100", "CORE", "HIGH"
    if any(x in n for x in ("标普500", "标准普尔500", "S&P500", "SP500")):
        return "SP500", "传统标普500", "CORE", "HIGH"
    if any(x in n for x in ("纳斯达克", "NASDAQ")):
        return "NASDAQ_OTHER", "其他纳斯达克指数", "SEPARATE", "MEDIUM"
    if any(x in n for x in ("海外", "全球", "美国", "印度", "日本", "德国", "越南", "恒生", "日经", "MSCI")):
        return "OTHER_OVERSEAS_INDEX", "其他海外指数", "WATCH", "LOW"
    return "UNCLASSIFIED", "未分类", "WATCH", "LOW"

def share_tag(name, share):
    s = norm_name(name)
    # Preserve currency/settlement variants as explicit variant labels.
    currency = "USD" if any(x in s.upper() for x in ("美元", "USD")) else (
        "HKD" if any(x in s.upper() for x in ("港币", "港元", "HKD")) else "RMB"
    )
    sh = str(share or "").upper().strip()
    if sh not in ("A", "C", "I", "E", "Y", "F"):
        m = re.search(r"(?:^|[)）])([A-Z])$", s)
        sh = m.group(1) if m else "未标明"
    return sh, currency

def family_name(name):
    s = norm_name(name)
    # Remove currency/settlement suffix first (many names end in "A人民币"/"C美元现汇").
    s = re.sub(r"(?:美元现汇|美元现钞|人民币|美元|港币|港元|USD|RMB|HKD)$", "", s, flags=re.I)
    # Then remove the share-class suffix, while keeping the original code/name on each share row.
    s = re.sub(r"(?:份额)?[ACIEYF]$", "", s, flags=re.I)
    s = re.sub(r"[（(](?:QDII|QDII-LOF|QDII-FOF|LOF|ETF)[）)]", "", s, flags=re.I)
    return s or norm_name(name)

def classify_record(rec):
    name = rec.get("fund_name") or rec.get("name") or ""
    code = str(rec.get("code") or "").zfill(6)
    cat, label, scope, confidence = classify(name)
    sh, currency = share_tag(name, rec.get("share"))
    # Stable family key based on strategy category + normalized fund family name.
    fam = family_name(name)
    family_key = cat + "|" + fam
    out = {
        "code": code,
        "fund_name": name,
        "share": sh,
        "currency_variant": currency,
        "category": cat,
        "category_name": label,
        "scope": scope,
        "classification_confidence": confidence,
        "product_family_key": family_key,
        "channel_id": rec.get("channel_id", ""),
        "channel_name": rec.get("channel_name", ""),
        "purchase_status": rec.get("purchase_status", ""),
        "daily_limit": rec.get("daily_limit", ""),
        "min_purchase": rec.get("min_purchase", ""),
        "fee": rec.get("fee", ""),
        "decision_status": rec.get("decision_status", ""),
        "can_buy_candidate": bool(rec.get("can_buy_candidate", False)),
        "verification": rec.get("verification", ""),
        "observed_at": rec.get("observed_at", ""),
        "classification_note": (
            "按基金名称关键词自动分类；请人工复核产品跟踪指数及策略"
            if confidence != "HIGH" else "按基金名称关键词初步分类；仍建议核对基金合同/产品资料"
        )
    }
    return out

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--output", required=True)
    args = ap.parse_args()

    src = load_json(args.input)
    records = src.get("records", [])
    if not isinstance(records, list):
        raise SystemExit("输入 JSON 的 records 不是数组")

    classified = [classify_record(x) for x in records if isinstance(x, dict)]
    groups = defaultdict(list)
    for r in classified:
        groups[r["product_family_key"]].append(r)

    product_groups = []
    for key, items in sorted(groups.items()):
        first = items[0]
        product_groups.append({
            "product_family_key": key,
            "product_name": first["product_family_key"].split("|", 1)[-1],
            "category": first["category"],
            "category_name": first["category_name"],
            "scope": first["scope"],
            "classification_confidence": first["classification_confidence"],
            "share_count": len(items),
            "codes": [x["code"] for x in items],
            "shares": [
                {
                    "code": x["code"], "share": x["share"],
                    "currency_variant": x["currency_variant"],
                    "fund_name": x["fund_name"],
                    "channel_id": x["channel_id"],
                    "purchase_status": x["purchase_status"],
                    "daily_limit": x["daily_limit"],
                    "min_purchase": x["min_purchase"],
                    "fee": x["fee"],
                    "decision_status": x["decision_status"],
                    "can_buy_candidate": x["can_buy_candidate"],
                    "verification": x["verification"],
                    "observed_at": x["observed_at"]
                } for x in items
            ],
            "needs_manual_review": first["classification_confidence"] != "HIGH"
        })

    outdir = Path(args.output)
    outdir.mkdir(parents=True, exist_ok=True)
    generated = datetime.now(timezone.utc).isoformat()
    payload = {
        "generated_at": generated,
        "version": VERSION,
        "source_file": str(args.input),
        "source": src.get("source", "unknown"),
        "record_count": len(classified),
        "product_count": len(product_groups),
        "warning": "分类依据基金名称关键词，不代表基金合同核验或官方可申购确认。",
        "records": classified,
        "product_groups": product_groups
    }
    with open(outdir / "product_groups_v1_7_4.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    fields = [
        "code","fund_name","share","currency_variant","category","category_name",
        "scope","classification_confidence","product_family_key","channel_id",
        "channel_name","purchase_status","daily_limit","min_purchase","fee",
        "decision_status","can_buy_candidate","verification","observed_at",
        "classification_note"
    ]
    with open(outdir / "product_groups_v1_7_4.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(classified)

    summary = {
        "generated_at": generated,
        "version": VERSION,
        "record_count": len(classified),
        "product_count": len(product_groups),
        "category_counts": dict(Counter(x["category"] for x in classified)),
        "scope_counts": dict(Counter(x["scope"] for x in classified)),
        "share_group_size_counts": dict(Counter(str(len(g["shares"])) for g in product_groups)),
        "manual_review_count": sum(1 for g in product_groups if g["needs_manual_review"]),
        "warning": payload["warning"]
    }
    with open(outdir / "classification_summary_v1_7_4.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print(json.dumps(summary, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
