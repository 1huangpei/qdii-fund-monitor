#!/usr/bin/env python3
"""QDII fund cleaner V1.3 - conservative classifications, raw data preserved."""
from __future__ import annotations
import json, re, sys
from pathlib import Path

VERSION = "1.3"
ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parent if ROOT.name == "collector" else ROOT
DATA_DIR = REPO_ROOT / "data"
INPUT = DATA_DIR / "candidates.json"

# Terms indicating the name is not the target index, even if the name contains Nasdaq/标普500.
NASDAQ_EXCLUSIONS = ["生物科技", "生物技术", "BIOTECH", "科技", "精选", "小盘", "成长", "创新"]
SP500_EXCLUSIONS = ["等权", "等权重", "EW", "EQUAL WEIGHT"]


def get_records(obj):
    if isinstance(obj, list):
        return obj
    if isinstance(obj, dict):
        for key in ("candidates", "records", "data", "funds"):
            val = obj.get(key)
            if isinstance(val, list):
                return val
    raise ValueError("输入JSON中找不到基金记录列表(candidates/records/data/funds)。")


def textval(x):
    return "" if x is None else str(x).strip()


def detect_index(name):
    n = textval(name).upper().replace("－", "-").replace("—", "-")
    if any(term.upper() in n for term in NASDAQ_EXCLUSIONS):
        return "OTHER_NASDAQ", "名称含非目标纳斯达克类别关键词"
    # target Nasdaq-100 only; do not match Nasdaq Composite or other broad Nasdaq indices
    nasdaq100 = bool(re.search(r"纳斯达克\s*[-_ ]?\s*100|NASDAQ\s*[-_ ]?\s*100|NDX\s*100", n))
    if nasdaq100:
        return "NASDAQ100", "名称明确包含纳斯达克100"
    if "纳斯达克" in n or "NASDAQ" in n:
        return "OTHER_NASDAQ", "含纳斯达克但未明确匹配纳斯达克100"
    if any(term.upper() in n for term in SP500_EXCLUSIONS):
        return "SP500_VARIANT", "名称含标普500但属于等权等非传统版本"
    sp500 = bool(re.search(r"标普\s*500|S\s*&\s*P\s*500|S&P\s*500|SP\s*500", n))
    if sp500:
        return "SP500", "名称明确包含标普500"
    return "OTHER", "基金名称未明确匹配目标指数"


def detect_share(name):
    n = textval(name)
    # Share class may be after currency, before currency parentheses, or after (QDII).
    patterns = [
        r"(?:人民币|RMB)\s*([ACDEHIT])\s*$",                 # RMB-A/C/I
        r"([ACDEHIT])\s*(?:人民币|RMB)\s*$",                 # A/C/I-RMB
        r"(?:美元现汇|美元现钞|美元|美汇|美钞)\s*([ACDEHIT])\s*$", # USD-A/C/I
        r"([ACDEHIT])\s*(?:美元现汇|美元现钞|美元|美汇|美钞)\s*$", # A/C/I-USD
        r"([ACDEHIT])\s*[（(]\s*(?:人民币|美元|美元现汇|美元现钞|美汇|美钞)\s*[）)]\s*$", # A(USD)
        r"[）)]\s*([ACDEHIT])\s*$",                             # (QDII)A
        r"(?<![A-Za-z])([ACDEHIT])\s*$",                           # standalone suffix
    ]
    for pat in patterns:
        m = re.search(pat, n, re.I)
        if m:
            return m.group(1).upper()
    return "UNKNOWN"


def detect_currency(name):
    n = textval(name)
    if "美元现钞" in n or "美钞" in n:
        return "USD_CASH"
    if "美元现汇" in n or "美汇" in n or "美元汇" in n or "美元" in n or "USD" in n.upper():
        return "USD"
    if "人民币" in n or "人民币" in n or "RMB" in n.upper():
        return "CNY"
    return "UNKNOWN"


def detect_market(name, code):
    n = textval(name)
    c = textval(code)
    # Link funds are clearly OTC subscription products.
    if "联接" in n:
        return "OTC", "名称含ETF联接"
    # Clear exchange ETF code families plus ETF naming.
    if re.match(r"^(159|513|515|516|517|518|588)\d{3}$", c) and "ETF" in n.upper():
        return "EXCHANGE", "代码属于常见场内ETF代码段且名称含ETF"
    # LOF/dual-market codes are not confidently classified by code alone.
    if c.startswith(("160", "161")) or "LOF" in n.upper():
        return "UNKNOWN", "LOF/双渠道可能性，需人工核验场内外属性"
    if "ETF" in n.upper():
        return "UNKNOWN", "名称含ETF但代码/产品属性不足以确认场内或场外"
    return "UNKNOWN", "仅凭名称和代码无法确认市场属性"


def detect_strategy(name, idx):
    n = textval(name).upper()
    if "等权" in n or "EQUAL WEIGHT" in n or "EW" in n:
        return "EQUAL_WEIGHT"
    if "精选" in n or "选股" in n or "ACTIVE" in n:
        return "STOCK_SELECTION"
    if idx in ("NASDAQ100", "SP500"):
        return "INDEX"
    return "UNKNOWN"


def normalize_status(raw):
    s = textval(raw)
    if not s:
        return "UNKNOWN"
    if "场内交易" in s or "上市交易" in s:
        return "EXCHANGE_TRADING"
    if "封闭" in s or "持有期" in s or "定期开放" in s:
        return "CLOSED"
    if "暂停" in s or "停止" in s or "不开放" in s:
        return "SUSPENDED"
    if "限大额" in s or "限制申购" in s or "限额" in s or "限申购" in s:
        return "LIMITED"
    if "开放申购" in s or "正常申购" in s or s == "开放":
        return "OPEN"
    return "UNKNOWN"


def clean_one(raw):
    code = textval(raw.get("fund_code") or raw.get("code"))
    name = textval(raw.get("fund_name") or raw.get("name"))
    idx, idx_reason = detect_index(name)
    share = detect_share(name)
    currency = detect_currency(name)
    market, market_reason = detect_market(name, code)
    strategy = detect_strategy(name, idx)
    status = normalize_status(raw.get("subscription_status"))
    reasons = []
    if idx not in ("NASDAQ100", "SP500"):
        reasons.append(idx_reason)
    if share == "UNKNOWN":
        reasons.append("份额类别未明确识别")
    if currency == "UNKNOWN":
        reasons.append("币种未明确识别")
    if market == "UNKNOWN":
        reasons.append(market_reason)
    elif market_reason.endswith("需核验"):
        reasons.append(market_reason)
    if status == "UNKNOWN":
        reasons.append("申购状态未知")
    if status in ("SUSPENDED", "CLOSED"):
        reasons.append("申购受限或暂停，购买前需核验")
    # These fields are preserved verbatim; do not treat raw_limit as confirmed daily quota.
    return {
        "fund_code": code,
        "fund_name": name,
        "product_name": name,
        "fund_type": textval(raw.get("fund_type")),
        "index_type": idx,
        "index_reason": idx_reason,
        "share_class": share,
        "currency": currency,
        "market_type": market,
        "market_reason": market_reason,
        "strategy": strategy,
        "subscription_status": status,
        "raw_subscription_status": textval(raw.get("subscription_status")),
        "redemption_status": textval(raw.get("redemption_status")),
        "nav": raw.get("nav"),
        "nav_date": textval(raw.get("nav_date")),
        "min_purchase_amount_raw": raw.get("min_purchase_amount_raw"),
        "raw_limit_field": raw.get("raw_limit_field"),
        "raw_field_10": raw.get("raw_field_10"),
        "raw_field_11": raw.get("raw_field_11"),
        "raw_purchase_fee": raw.get("purchase_fee_raw"),
        "review_reasons": reasons,
        "needs_review": bool(reasons) or idx not in ("NASDAQ100", "SP500") or status in ("SUSPENDED", "CLOSED", "UNKNOWN"),
        "raw_row": raw,
    }


def make_product_key(rec):
    # Merge only confidently classified index products and markets.
    if rec["index_type"] not in ("NASDAQ100", "SP500") or rec["market_type"] == "UNKNOWN" or rec["strategy"] != "INDEX":
        return None
    n = rec["fund_name"]
    # Remove share class only in suffix contexts, protecting the I in QDII.
    n = re.sub(r"(人民币|RMB)\s*[ACDEHIT]$", r"\1", n, flags=re.I)
    n = re.sub(r"[ACDEHIT](?=\s*[（(]\s*(?:人民币|美元|美元现汇|美元现钞|美汇|美钞))", "", n, flags=re.I)
    n = re.sub(r"(?<=[）)])\s*[ACDEHIT]$", "", n, flags=re.I)
    n = re.sub(r"(?:人民币|RMB|美元现汇|美元现钞|美元|美汇|美钞)$", "", n, flags=re.I)
    n = re.sub(r"\s+", "", n)
    return f"{rec['index_type']}|{n}|{rec['market_type']}|{rec['strategy']}"


def run(input_path=INPUT, out_dir=DATA_DIR):
    input_path = Path(input_path)
    out_dir = Path(out_dir)
    data = json.loads(input_path.read_text(encoding="utf-8"))
    raw_records = get_records(data)
    cleaned = [clean_one(r) for r in raw_records]
    masters = {}
    for rec in cleaned:
        key = make_product_key(rec)
        if key is None:
            continue
        item = masters.setdefault(key, {
            "product_key": key,
            "product_name": rec["fund_name"],
            "index_type": rec["index_type"],
            "market_type": rec["market_type"],
            "strategy": rec["strategy"],
            "share_codes": [], "share_classes": [], "currencies": [],
            "subscription_statuses": [], "needs_review": False, "review_reasons": []
        })
        item["share_codes"].append(rec["fund_code"])
        for fld, val in (("share_classes", rec["share_class"]), ("currencies", rec["currency"]), ("subscription_statuses", rec["subscription_status"])):
            if val not in item[fld]: item[fld].append(val)
        item["needs_review"] |= rec["needs_review"]
        for reason in rec["review_reasons"]:
            if reason not in item["review_reasons"]: item["review_reasons"].append(reason)
    review = [r for r in cleaned if r["needs_review"]]
    out_dir.mkdir(parents=True, exist_ok=True)
    base = {"generated_at": data.get("generated_at"), "source": data.get("source", "unknown"), "version": VERSION}
    files = {
        "funds_shares.json": {**base, "description": "V1.3 清洗后的份额明细；保留原始字段", "count": len(cleaned), "records": cleaned},
        "funds_master.json": {**base, "description": "V1.3 严格分类产品主表", "count": len(masters), "records": list(masters.values())},
        "funds_review.json": {**base, "description": "V1.3 待审核记录", "count": len(review), "records": review},
    }
    for filename, obj in files.items():
        (out_dir / filename).write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    # Explicit sanity checks
    assert len(cleaned) == len(raw_records), "清洗记录数量发生变化"
    assert len({r["fund_code"] for r in cleaned}) == len(cleaned), "基金代码重复"
    assert all(r["raw_row"] for r in cleaned), "原始记录丢失"
    print(f"V{VERSION} 清洗完成：原始 {len(raw_records)} 条；份额 {len(cleaned)} 条；主表 {len(masters)} 条；审核 {len(review)} 条")
    print("指数分类统计：")
    from collections import Counter
    for k, v in Counter(r["index_type"] for r in cleaned).items(): print(f"  {k}: {v}")
    print("申购状态统计：")
    for k, v in Counter(r["subscription_status"] for r in cleaned).items(): print(f"  {k}: {v}")
    print("份额统计：")
    for k, v in Counter(r["share_class"] for r in cleaned).items(): print(f"  {k}: {v}")
    print("市场分类统计：")
    for k, v in Counter(r["market_type"] for r in cleaned).items(): print(f"  {k}: {v}")
    print("输出文件：", ", ".join(files))

if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else str(INPUT)
    run(arg)
