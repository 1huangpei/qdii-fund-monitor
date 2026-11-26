
import json
import re
from pathlib import Path
from datetime import datetime, timezone


ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"

INPUT_FILE = DATA_DIR / "candidates.json"
MASTER_FILE = DATA_DIR / "funds_master.json"
SHARES_FILE = DATA_DIR / "funds_shares.json"
REVIEW_FILE = DATA_DIR / "funds_review.json"


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def get_records(data):
    if isinstance(data, dict):
        return data.get("records", [])
    if isinstance(data, list):
        return data
    return []


# -------------------------
# 1. 指数分类
# -------------------------

def detect_index(name, fund_type=""):
    text = f"{name} {fund_type}".upper()

    if "NASDAQ" in text or "纳斯达克" in text:
        return "NASDAQ100"

    if "S&P500" in text or "标普500" in text or "标准普尔500" in text:
        return "SP500"

    return "UNKNOWN"


# -------------------------
# 2. 份额类别识别
# -------------------------

def detect_share_class(name):
    text = str(name).strip().upper()

    # 先移除币种后缀，避免人民币/美元被当成份额
    text = re.sub(
        r"(人民币|美元现汇|美元现钞|美元|USD|CNY)\s*$",
        "",
        text
    ).strip()

    # 常见份额类型
    match = re.search(
        r"([ACIDEH])\s*[）)]?\s*$",
        text
    )

    if match:
        return match.group(1)

    return "UNKNOWN"


# -------------------------
# 3. 币种识别
# -------------------------

def detect_currency(name):
    text = str(name).upper()

    if "美元现汇" in text:
        return "USD_SPOT"

    if "美元现钞" in text:
        return "USD_CASH"

    if "美元" in text or "USD" in text:
        return "USD"

    if "人民币" in text or "CNY" in text:
        return "CNY"

    # 不猜币种
    return "UNKNOWN"


# -------------------------
# 4. 产品名称标准化
# -------------------------

def normalize_product_name(name):
    text = str(name).strip()

    # 移除币种后缀
    text = re.sub(
        r"(人民币|美元现汇|美元现钞|美元|USD|CNY)\s*$",
        "",
        text,
        flags=re.IGNORECASE
    ).strip()

    # 移除末尾份额字母，但保留产品名称中的其他字母
    text = re.sub(
        r"(?<=[）)])\s*[ACIDEH]\s*$",
        "",
        text,
        flags=re.IGNORECASE
    ).strip()

    # 处理独立括号中的份额类别
    text = re.sub(
        r"[（(]\s*[ACIDEH]\s*[）)]\s*$",
        "",
        text,
        flags=re.IGNORECASE
    ).strip()

    return text


# -------------------------
# 5. 市场类型识别
# -------------------------

def detect_market(name, fund_type=""):
    text = f"{name} {fund_type}".upper()

    # ETF联接基金属于场外基金
    if "ETF联接" in text or "ETF LINK" in text:
        return "OTC"

    # 明确的交易所ETF
    if "ETF" in text:
        return "EXCHANGE"

    # 明确的场外基金特征
    if any(word in text for word in [
        "指数",
        "联接",
        "发起式",
        "QDII"
    ]):
        return "OTC"

    return "UNKNOWN"


# -------------------------
# 6. 投资策略识别
# -------------------------

def detect_strategy(name, fund_type=""):
    text = f"{name} {fund_type}".upper()

    if "等权" in text:
        return "EQUAL_WEIGHT"

    if any(word in text for word in [
        "精选",
        "优选",
        "主动"
    ]):
        return "SELECTION_OR_ACTIVE"

    if any(word in text for word in [
        "指数",
        "ETF",
        "联接"
    ]):
        return "INDEX"

    return "UNKNOWN"


# -------------------------
# 7. 申购状态识别
# -------------------------

def normalize_status(status):
    text = str(status or "").strip()

    if not text:
        return "UNKNOWN"

    if any(word in text for word in [
        "暂停申购",
        "暂停定投",
        "暂停购买",
        "暂停大额申购"
    ]):
        return "SUSPENDED"

    if any(word in text for word in [
        "封闭期",
        "尚未开放",
        "未开放",
        "封闭运作"
    ]):
        return "CLOSED_PERIOD"

    if any(word in text for word in [
        "限额",
        "限制申购",
        "大额限购"
    ]):
        return "LIMITED"

    if any(word in text for word in [
        "开放申购",
        "开放购买",
        "正常申购"
    ]):
        return "OPEN"

    return "UNKNOWN"


# -------------------------
# 8. 提取原始字段
# -------------------------

def get_field(row, *keys, default=""):
    for key in keys:
        if key in row and row[key] is not None:
            return row[key]
    return default


# -------------------------
# 9. 单条基金清洗
# -------------------------

def make_record(row):
    name = str(get_field(
        row, "fund_name", "name", "基金名称", default=""
    )).strip()

    code = str(get_field(
        row, "fund_code", "code", "基金代码", default=""
    )).strip()

    fund_type = str(get_field(
        row, "fund_type", "type", "基金类型", default=""
    )).strip()

    raw_status = str(get_field(
        row,
        "subscription_status",
        "purchase_status",
        "status",
        "申购状态",
        default=""
    )).strip()

    index_type = detect_index(name, fund_type)
    share_class = detect_share_class(name)
    currency = detect_currency(name)
    product_name = normalize_product_name(name)
    market = detect_market(name, fund_type)
    strategy = detect_strategy(name, fund_type)
    subscription_status = normalize_status(raw_status)

    review_reasons = []

    if not code:
        review_reasons.append("基金代码缺失")

    if not name:
        review_reasons.append("基金名称缺失")

    if index_type == "UNKNOWN":
        review_reasons.append("指数类型无法识别")

    if share_class == "UNKNOWN":
        review_reasons.append("份额类别无法识别")

    if currency == "UNKNOWN":
        review_reasons.append("币种无法确认")

    if market == "UNKNOWN":
        review_reasons.append("市场类型无法确认")

    if strategy == "UNKNOWN":
        review_reasons.append("投资策略无法识别")

    if strategy == "SELECTION_OR_ACTIVE":
        review_reasons.append("精选或主动策略需要确认")

    if subscription_status == "UNKNOWN":
        review_reasons.append("申购状态无法确认")

    if subscription_status in ["LIMITED", "SUSPENDED"]:
        review_reasons.append("当前申购受限或暂停，需核验")

    record = {
        "fund_code": code,
        "fund_name": name,
        "product_name": product_name,
        "fund_type": fund_type,

        "index_type": index_type,
        "share_class": share_class,
        "currency": currency,

        "market_type": market,
        "strategy": strategy,

        "subscription_status": subscription_status,
        "raw_subscription_status": raw_status,

        "nav": get_field(row, "nav", "净值", default=None),
        "nav_date": get_field(row, "nav_date", "净值日期", default=None),

        "raw_limit_field": get_field(
            row, "raw_limit_field", "limit", "限额", default=None
        ),

        "raw_purchase_fee": get_field(
            row, "raw_purchase_fee", "purchase_fee", "申购费", default=None
        ),

        "review_reasons": review_reasons,
        "needs_review": bool(review_reasons),

        # 保留东方财富原始行，后续可重新解析
        "raw_row": row
    }

    return record


# -------------------------
# 10. 主产品归组
# -------------------------

def make_product_key(record):
    # 无法可靠识别时，不合并，使用基金代码作为独立键
    if (
        record["index_type"] == "UNKNOWN"
        or record["share_class"] == "UNKNOWN"
        or record["currency"] == "UNKNOWN"
        or record["market_type"] == "UNKNOWN"
        or record["strategy"] in ["UNKNOWN", "SELECTION_OR_ACTIVE"]
        or not record["product_name"]
    ):
        return "UNMERGED_" + record["fund_code"]

    return "|".join([
        record["index_type"],
        record["product_name"],
        record["market_type"],
        record["strategy"],
        record["currency"]
    ])


def build_master(shares):
    groups = {}

    for record in shares:
        key = make_product_key(record)

        if key not in groups:
            groups[key] = {
                "product_key": key,
                "product_name": record["product_name"],
                "index_type": record["index_type"],
                "market_type": record["market_type"],
                "strategy": record["strategy"],
                "currency": record["currency"],
                "share_codes": [],
                "share_classes": [],
                "subscription_statuses": [],
                "needs_review": False,
                "review_reasons": []
            }

        group = groups[key]

        if record["fund_code"] not in group["share_codes"]:
            group["share_codes"].append(record["fund_code"])

        if record["share_class"] not in group["share_classes"]:
            group["share_classes"].append(record["share_class"])

        if record["subscription_status"] not in group["subscription_statuses"]:
            group["subscription_statuses"].append(
                record["subscription_status"]
            )

        if record["needs_review"]:
            group["needs_review"] = True

        for reason in record["review_reasons"]:
            if reason not in group["review_reasons"]:
                group["review_reasons"].append(reason)

    return list(groups.values())


# -------------------------
# 11. 数据处理主程序
# -------------------------

def clean_funds():
    if not INPUT_FILE.exists():
        raise FileNotFoundError(
            f"输入文件不存在: {INPUT_FILE}"
        )

    source_data = load_json(INPUT_FILE)
    raw_records = get_records(source_data)

    shares = []
    seen_codes = set()

    for row in raw_records:
        record = make_record(row)

        # 检查重复基金代码
        code = record["fund_code"]

        if code and code in seen_codes:
            record["review_reasons"].append("基金代码重复")
            record["needs_review"] = True

        if code:
            seen_codes.add(code)

        shares.append(record)

    master = build_master(shares)

    review = [
        record for record in shares
        if record["needs_review"]
    ]

    generated_at = datetime.now(timezone.utc).isoformat()

    metadata = {
        "generated_at": generated_at,
        "source": "Eastmoney",
        "version": "1.1"
    }

    save_json(SHARES_FILE, {
        **metadata,
        "description": "基金份额级清洗数据",
        "count": len(shares),
        "records": shares
    })

    save_json(MASTER_FILE, {
        **metadata,
        "description": "基金主产品归组数据",
        "count": len(master),
        "records": master
    })

    save_json(REVIEW_FILE, {
        **metadata,
        "description": "需要人工复核的基金记录",
        "count": len(review),
        "records": review
    })

    print("=" * 50)
    print("基金数据清洗 V1.1 完成")
    print("=" * 50)
    print(f"原始候选记录: {len(raw_records)}")
    print(f"份额级记录: {len(shares)}")
    print(f"主产品数量: {len(master)}")
    print(f"待复核记录: {len(review)}")

    print("\n指数分类:")
    print("NASDAQ100:", sum(
        1 for r in shares if r["index_type"] == "NASDAQ100"
    ))
    print("SP500:", sum(
        1 for r in shares if r["index_type"] == "SP500"
    ))
    print("UNKNOWN:", sum(
        1 for r in shares if r["index_type"] == "UNKNOWN"
    ))

    print("\n市场分类:")
    print("场外 OTC:", sum(
        1 for r in shares if r["market_type"] == "OTC"
    ))
    print("场内 ETF:", sum(
        1 for r in shares if r["market_type"] == "EXCHANGE"
    ))
    print("未知:", sum(
        1 for r in shares if r["market_type"] == "UNKNOWN"
    ))

    print("\n申购状态:")
    for status in [
        "OPEN",
        "LIMITED",
        "SUSPENDED",
        "CLOSED_PERIOD",
        "UNKNOWN"
    ]:
        count = sum(
            1 for r in shares
            if r["subscription_status"] == status
        )
        print(f"{status}: {count}")

    print("\n输出文件:")
    print(MASTER_FILE)
    print(SHARES_FILE)
    print(REVIEW_FILE)


if __name__ == "__main__":
    clean_funds()
