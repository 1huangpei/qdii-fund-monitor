#!/usr/bin/env python3
"""V1.7.3.1 conservative safety audit for Eastmoney channel data.
Third-party screening only; never represents official purchase confirmation.
"""
import argparse
import csv
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path


def number(value):
    if value is None or str(value).strip() in ("", "None", "null"):
        return None
    s = str(value).strip().replace(",", "")
    if s.upper() in {"UNLIMITED", "INF", "INFINITY"}:
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def classify(record):
    status = str(record.get("purchase_status", "UNKNOWN")).strip().upper()
    raw_status = str(record.get("raw_status", "")).strip()
    limit_raw = str(record.get("daily_limit", "")).strip()
    quota_type = str(record.get("quota_type", "")).strip().upper()
    minimum = number(record.get("min_purchase"))
    limit = number(limit_raw)
    is_unlimited = quota_type == "UNLIMITED" or limit_raw.upper() == "UNLIMITED"

    result = {
        "decision_status": "UNKNOWN",
        "can_buy_candidate": False,
        "decision_reason": "状态或额度信息不足，暂不判断可购买",
    }

    # Status always takes precedence over quota.
    if status in {"SUSPENDED", "CLOSED"}:
        result.update(decision_status="BLOCKED_" + status,
                      decision_reason="申购状态为暂停或封闭；额度字段不能覆盖该状态")
        return result
    if status not in {"OPEN", "LIMITED"}:
        result.update(decision_status="UNKNOWN",
                      decision_reason=f"申购状态未明确识别（{raw_status or status or '空白'}）")
        return result

    if is_unlimited:
        result.update(decision_status="REVIEW_UNLIMITED",
                      decision_reason="额度字段为不限额标记；需核对实际购买页面后再确认")
        return result

    if limit is None:
        result.update(decision_status="UNKNOWN_QUOTA",
                      decision_reason="额度无法解析，不能判断是否满足购买条件")
        return result
    if limit <= 0:
        result.update(decision_status="BLOCKED_ZERO_QUOTA",
                      decision_reason="每日额度为0，不能列为可购买候选")
        return result
    if minimum is not None and limit < minimum:
        result.update(decision_status="BLOCKED_BELOW_MINIMUM",
                      decision_reason=f"每日额度{limit}低于最低购买金额{minimum}")
        return result

    result.update(decision_status="REVIEW_CANDIDATE",
                  can_buy_candidate=True,
                  decision_reason="状态与额度条件初步满足；第三方数据仍需官方购买页面核实")
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--input", required=True, help="V1.7.3 JSON文件路径")
    p.add_argument("--output", required=True, help="输出目录")
    a = p.parse_args()
    src = Path(a.input)
    out = Path(a.output)
    out.mkdir(parents=True, exist_ok=True)
    data = json.loads(src.read_text(encoding="utf-8"))
    records = data.get("records", [])
    if not isinstance(records, list):
        raise ValueError("JSON中的records不是列表")

    audited = []
    for original in records:
        row = dict(original)
        row.update(classify(row))
        audited.append(row)

    counts = {}
    for row in audited:
        key = row["decision_status"]
        counts[key] = counts.get(key, 0) + 1

    report = {
        "generated_at": data.get("generated_at"),
        "audit_version": "1.7.3.1",
        "source": data.get("source", "Eastmoney"),
        "channel_id": data.get("channel_id", "eastmoney"),
        "record_count": len(audited),
        "decision_counts": counts,
        "candidate_count": sum(1 for r in audited if r["can_buy_candidate"]),
        "warning": "第三方数据审计结果，不构成基金公司官方可申购确认；购买前以实际销售页面为准。",
        "records": audited,
    }
    (out / "eastmoney_channel_audit_v1_7_3_1.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    fields = ["code", "fund_name", "share", "raw_status", "purchase_status",
              "raw_limit", "daily_limit", "quota_type", "min_purchase", "fee",
              "decision_status", "can_buy_candidate", "decision_reason", "observed_at"]
    with (out / "eastmoney_channel_audit_v1_7_3_1.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(audited)

    (out / "eastmoney_channel_audit_summary_v1_7_3_1.json").write_text(
        json.dumps({k: v for k, v in report.items() if k != "records"}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    print(json.dumps({"record_count": len(audited), "candidate_count": report["candidate_count"],
                      "decision_counts": counts}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
