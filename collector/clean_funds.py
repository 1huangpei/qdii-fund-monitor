
import json
import re
from pathlib import Path
from collections import defaultdict
from datetime import datetime, timezone


INPUT_FILE = Path("data/candidates.json")

MASTER_FILE = Path("data/funds_master.json")
SHARES_FILE = Path("data/funds_shares.json")
REVIEW_FILE = Path("data/funds_review.json")


def read_candidates():
    if not INPUT_FILE.exists():
        raise FileNotFoundError(
            "找不到 data/candidates.json，请先运行基金导出程序"
        )

    with INPUT_FILE.open("r", encoding="utf-8") as f:
        data = json.load(f)

    if isinstance(data, dict):
        return data.get("candidates", [])

    if isinstance(data, list):
        return data

    raise ValueError("候选基金文件格式不正确")


def detect_index(name):
    name = str(name).upper()

    if "NASDAQ" in name or "纳斯达克" in name:
        return "NASDAQ100"

    if any(x in name for x in ["标普500", "S&P500", "标准普尔500"]):
        return "SP500"

    return "UNKNOWN"


def detect_share_class(name):
    name = str(name).strip()

    patterns = [
        (r"美元现汇", "美元现汇"),
        (r"美元现钞", "美元现钞"),
        (r"人民币", "人民币"),
        (r"(?<![A-Z])([A-Z])$", None),
    ]

    for pattern, fixed_value in patterns:
        match = re.search(pattern, name, re.IGNORECASE)
        if match:
            if fixed_value:
                return fixed_value
            return match.group(1).upper()

    return "UNKNOWN"


def normalize_product_name(name):
    name = str(name).strip()

    # 仅去除名称末尾明确的份额类别标识
    name = re.sub(
        r"[\s（(]*(?:A|C|I|D|E|H|人民币|美元现汇|美元现钞)[）)]*$",
        "",
        name,
        flags=re.IGNORECASE,
    )

    return name.strip()


def detect_currency(name):
    name = str(name)

    if "美元现汇" in name:
        return "USD_SPOT"
    if "美元现钞" in name:
        return "USD_CASH"
    if "美元" in name or "USD" in name.upper():
        return "USD"
    if "人民币" in name or "人民币" in str(name):
        return "CNY"

    return "UNKNOWN"


def detect_market(name, fund_type):
    name = str(name)
    fund_type = str(fund_type)

    # ETF联接基金本身属于场外基金
    if "ETF联接" in name or "ETF联接" in fund_type:
        return "OTC"

    # 明确的交易型ETF，才暂时归入场内
    if "ETF" in name.upper() or "ETF" in fund_type.upper():
        return "EXCHANGE"

    return "OTC_OR_UNKNOWN"


def detect_strategy(name):
    name = str(name)

    if "等权" in name:
        return "EQUAL_WEIGHT"

    if "精选" in name or "优选" in name:
        return "ACTIVE_OR_SELECTION"

    if "指数" in name or "ETF联接" in name:
        return "INDEX"

    return "NEEDS_CONFIRMATION"


def normalize_status(status):
    status = str(status or "").strip()

    if "暂停" in status:
        return "SUSPENDED"

    if "封闭" in status:
        return "CLOSED_PERIOD"

    if "限大额" in status or "限额" in status:
        return "LIMITED"

    if "开放申购" in status:
        return "OPEN"

    if "开放" in status:
        return "OPEN_OR_UNCONFIRMED"

    return "UNKNOWN"


def make_record(item):
    code = str(item.get("fund_code", "")).strip()
    name = str(item.get("fund_name", "")).strip()

    fund_type = item.get("fund_type")
    index_type = detect_index(name)

    if index_type == "UNKNOWN":
        index_type = item.get("index_type", "UNKNOWN")

    share_class = detect_share_class(name)
    product_name = normalize_product_name(name)

    return {
        "fund_code": code,
        "fund_name": name,
        "product_name": product_name,
        "product_key": product_name,
        "index_type": index_type,
        "strategy_type": detect_strategy(name),
        "market_type": detect_market(name, fund_type),
        "share_class": share_class,
        "currency": detect_currency(name),
        "fund_type": fund_type,
        "nav": item.get("nav"),
        "nav_date": item.get("nav_date"),
        "subscription_status_raw": item.get("subscription_status"),
        "subscription_status": normalize_status(
            item.get("subscription_status")
        ),
        "redemption_status_raw": item.get("redemption_status"),
        "min_purchase_amount_raw": item.get(
            "min_purchase_amount_raw"
        ),
        "raw_limit_field": item.get("raw_limit_field"),
        "purchase_fee_raw": item.get("purchase_fee_raw"),
        "source": "Eastmoney",
        "raw_row": item.get("raw_row"),
    }


def clean_funds():
    print("开始清洗基金候选数据库...")

    candidates = read_candidates()

    shares = []
    review = []
    groups = defaultdict(list)

    seen_codes = set()

    for item in candidates:
        record = make_record(item)
        code = record["fund_code"]

        if not code or not record["fund_name"]:
            record["review_reason"] = "基金代码或名称缺失"
            review.append(record)
            continue

        if code in seen_codes:
            record["review_reason"] = "发现重复基金代码"
            review.append(record)
            continue

        seen_codes.add(code)
        shares.append(record)

        if record["index_type"] == "UNKNOWN":
            record["review_reason"] = "无法确认跟踪指数"
            review.append(record)

        if record["share_class"] == "UNKNOWN":
            record["review_reason"] = "无法识别份额类别"

            if record not in review:
                review.append(record)

        if record["market_type"] == "OTC_OR_UNKNOWN":
            record["review_reason"] = "需要核实交易渠道"

            if record not in review:
                review.append(record)

        if record["strategy_type"] == "NEEDS_CONFIRMATION":
            record["review_reason"] = "需要核实基金投资策略"

            if record not in review:
                review.append(record)

        # 未确认的产品名称归类不自动合并
        if (
            record["share_class"] == "UNKNOWN"
            or record["product_name"] == record["fund_name"]
        ):
            group_key = "CODE_" + code
        else:
            group_key = (
                record["index_type"]
                + "_"
                + record["product_key"]
            )

        groups[group_key].append(record)

    master = []

    for group_key, group_shares in groups.items():
        first = group_shares[0]

        master.append({
            "product_id": group_key,
            "product_name": first["product_name"],
            "index_type": first["index_type"],
            "strategy_type": first["strategy_type"],
            "market_type": first["market_type"],
            "share_count": len(group_shares),
            "share_codes": [
                x["fund_code"] for x in group_shares
            ],
            "share_classes": [
                x["share_class"] for x in group_shares
            ],
            "needs_review": any(
                x["index_type"] == "UNKNOWN"
                or x["strategy_type"] == "NEEDS_CONFIRMATION"
                for x in group_shares
            ),
        })

    generated_at = datetime.now(timezone.utc).isoformat()

    def save(path, records, description):
        output = {
            "generated_at": generated_at,
            "source": "Eastmoney",
            "description": description,
            "count": len(records),
            "records": records,
        }

        path.parent.mkdir(parents=True, exist_ok=True)

        with path.open("w", encoding="utf-8") as f:
            json.dump(output, f, ensure_ascii=False, indent=2)

    save(
        MASTER_FILE,
        master,
        "基金产品主数据库",
    )

    save(
        SHARES_FILE,
        shares,
        "基金份额明细数据库",
    )

    save(
        REVIEW_FILE,
        review,
        "需要人工核实的基金记录",
    )

    print("=" * 40)
    print("基金分类清洗完成")
    print(f"原始候选记录: {len(candidates)}")
    print(f"有效份额记录: {len(shares)}")
    print(f"归类产品数量: {len(master)}")
    print(f"待核实记录: {len(review)}")
    print(f"纳斯达克份额: {sum(x['index_type'] == 'NASDAQ100' for x in shares)}")
    print(f"标普500份额: {sum(x['index_type'] == 'SP500' for x in shares)}")
    print("=" * 40)


if __name__ == "__main__":
    clean_funds()
