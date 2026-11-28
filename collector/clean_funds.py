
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
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("candidates", "records"):
            if isinstance(data.get(key), list):
                return data[key]
    return []


def get_field(row, *keys, default=None):
    for key in keys:
        if key in row and row[key] is not None:
            return row[key]
    return default


# 1. 指数识别：严格匹配，不将生物科技等误归入纳斯达克100
def detect_index(name, fund_type=""):
    text = str(name).upper().replace(" ", "")

    # 先排除非NASDAQ100的具体指数
    if any(x in text for x in (
        "生物科技", "BIOTECH", "BIOTECHNOLOGY",
        "纳斯达克生物", "NASDAQBIOTECH"
    )):
        return "OTHER_NASDAQ"

    if any(x in text for x in (
        "纳斯达克100", "NASDAQ100", "NASDAQ-100",
        "NASDAQ_100", "NDX100"
    )):
        return "NASDAQ100"

    if any(x in text for x in (
        "标普500", "标准普尔500", "S&P500",
        "S&P-500", "SP500"
    )):
        return "SP500"

    return "UNKNOWN"


# 2. 份额类别识别
def detect_share_class(name):
    text = str(name).strip()

    # 移除常见币种后缀
    text = re.sub(
        r"(人民币|美元现汇|美元现钞|美元汇|美元|USD|CNY)\s*$",
        "",
        text,
        flags=re.IGNORECASE
    ).strip()

    # A/C/I/D 等末尾份额字母
    match = re.search(
        r"([ACIDEH])\s*$",
        text,
        flags=re.IGNORECASE
    )

    if match:
        return match.group(1).upper()

    return "UNKNOWN"


# 3. 币种识别
def detect_currency(name):
    text = str(name).upper()

    if "美元现汇" in text or "美元汇" in text:
        return "USD_SPOT"

    if "美元现钞" in text:
        return "USD_CASH"

    if "美元" in text or "USD" in text:
        return "USD"

    if "人民币" in text or "CNY" in text:
        return "CNY"

    # 未标明币种，不猜
    return "UNKNOWN"


# 4. 产品名称清理
def normalize_product_name(name):
    text = str(name).strip()

    # 移除币种后缀
    text = re.sub(
        r"(人民币|美元现汇|美元现钞|美元汇|美元|USD|CNY)\s*$",
        "",
        text,
        flags=re.IGNORECASE
    ).strip()

    # 移除末尾份额字母
    text = re.sub(
        r"([（(]?\s*[ACIDEH]\s*[）)]?)\s*$",
        "",
        text,
        flags=re.IGNORECASE
    ).strip()

    return text


# 5. 场内 / 场外识别
def detect_market(name, fund_type=""):
    text = f"{name} {fund_type}".upper().replace(" ", "")

    # ETF联接类属于场外
    if "ETF联接" in text or "ETF发起式联接" in text:
        return "OTC"

    # 明确名称为ETF且非联接，暂归场内
    if "ETF" in text and "联接" not in text:
        return "EXCHANGE"

    # 其他非ETF指数QDII基金，先归场外候选
    if any(x in text for x in (
        "指数", "QDII", "联接", "发起式"
    )):
        return "OTC"

    return "UNKNOWN"


# 6. 策略分类
def detect_strategy(name, fund_type=""):
    text = f"{name} {fund_type}".upper()

    if "等权" in text:
        return "EQUAL_WEIGHT"

    if any(x in text for x in ("精选", "优选", "主动")):
        return "SELECTION_OR_ACTIVE"

    if any(x in text for x in ("指数", "ETF", "联接")):
        return "INDEX"

    return "UNKNOWN"


# 7. 申购状态识别
def normalize_status(status):
    text = str(status or "").strip()

    if not text:
        return "UNKNOWN"

    if any(x in text for x in (
        "暂停申购", "暂停定投", "暂停购买",
        "暂停大额申购", "暂停全部申购"
    )):
        return "SUSPENDED"

    if any(x in text for x in (
        "封闭期", "尚未开放", "未开放", "封闭运作"
    )):
        return "CLOSED_PERIOD"

    if any(x in text for x in (
        "限大额", "大额限购", "限额", "限制申购",
        "单日限额", "单笔限额"
    )):
        return "LIMITED"

    if any(x in text for x in (
        "开放申购", "开放购买", "正常申购"
    )):
        return "OPEN"

    return "UNKNOWN"


# 8. 清洗单条记录
def make_record(row):
    name = str(get_field(
        row, "fund_name", "name", "基金名称", default=""
    ) or "").strip()

    code = str(get_field(
        row, "fund_code", "code", "基金代码", default=""
    ) or "").strip()

    fund_type = str(get_field(
        row, "fund_type", "type", "基金类型", default=""
    ) or "").strip()

    raw_status = str(get_field(
        row, "subscription_status", "purchase_status",
        "status", "申购状态", default=""
    ) or "").strip()

    index_type = detect_index(name, fund_type)
    share_class = detect_share_class(name)
    currency = detect_currency(name)
    product_name = normalize_product_name(name)
    market = detect_market(name, fund_type)
    strategy = detect_strategy(name, fund_type)
    status = normalize_status(raw_status)

    reasons = []

    if not code:
        reasons.append("基金代码缺失")
    if not name:
        reasons.append("基金名称缺失")
    if index_type == "UNKNOWN":
        reasons.append("指数类型未知")
    if index_type == "OTHER_NASDAQ":
        reasons.append("其他纳斯达克指数，非纳斯达克100")
    if share_class == "UNKNOWN":
        reasons.append("份额类别未知")
    if currency == "UNKNOWN":
        reasons.append("币种待确认")
    if market == "UNKNOWN":
        reasons.append("市场类型待确认")
    if strategy == "UNKNOWN":
        reasons.append("投资策略未知")
    if strategy == "SELECTION_OR_ACTIVE":
        reasons.append("精选或主动策略需核验")
    if status == "UNKNOWN":
        reasons.append("申购状态未知")
    if status in ("LIMITED", "SUSPENDED"):
        reasons.append("申购受限或暂停，购买前需核验")

    return {
        "fund_code": code,
        "fund_name": name,
        "product_name": product_name,
        "fund_type": fund_type,
        "index_type": index_type,
        "share_class": share_class,
        "currency": currency,
        "market_type": market,
        "strategy": strategy,
        "subscription_status": status,
        "raw_subscription_status": raw_status,
        "redemption_status": get_field(
            row, "redemption_status", "赎回状态", default=None
        ),
        "nav": get_field(row, "nav", "净值", default=None),
        "nav_date": get_field(row, "nav_date", "净值日期", default=None),
        "min_purchase_amount_raw": get_field(
            row, "min_purchase_amount_raw", default=None
        ),
        "raw_limit_field": get_field(
            row, "raw_limit_field", default=None
        ),
        "raw_field_10": get_field(row, "raw_field_10", default=None),
        "raw_field_11": get_field(row, "raw_field_11", default=None),
        "raw_purchase_fee": get_field(
            row, "purchase_fee_raw", "raw_purchase_fee", default=None
        ),
        "review_reasons": reasons,
        "needs_review": bool(reasons),
        "raw_row": row
    }


# 9. 归组：未知信息不影响同名份额归组
def make_product_key(r):
    if (
        r["index_type"] in ("UNKNOWN", "OTHER_NASDAQ")
        or r["market_type"] == "UNKNOWN"
        or r["strategy"] in ("UNKNOWN", "SELECTION_OR_ACTIVE")
        or not r["product_name"]
    ):
        return "UNMERGED_" + (r["fund_code"] or "NO_CODE")

    return "|".join([
        r["index_type"],
        r["product_name"],
        r["market_type"],
        r["strategy"]
    ])


def build_master(shares):
    groups = {}

    for r in shares:
        key = make_product_key(r)

        if key not in groups:
            groups[key] = {
                "product_key": key,
                "product_name": r["product_name"],
                "index_type": r["index_type"],
                "market_type": r["market_type"],
                "strategy": r["strategy"],
                "share_codes": [],
                "share_classes": [],
                "currencies": [],
                "subscription_statuses": [],
                "needs_review": False,
                "review_reasons": []
            }

        g = groups[key]

        for field, value in (
            ("share_codes", r["fund_code"]),
            ("share_classes", r["share_class"]),
            ("currencies", r["currency"]),
            ("subscription_statuses", r["subscription_status"])
        ):
            if value not in g[field]:
                g[field].append(value)

        if r["needs_review"]:
            g["needs_review"] = True

        for reason in r["review_reasons"]:
            if reason not in g["review_reasons"]:
                g["review_reasons"].append(reason)

    return list(groups.values())


# 10. 主程序
def clean_funds():
    if not INPUT_FILE.exists():
        raise FileNotFoundError(f"找不到文件: {INPUT_FILE}")

    raw_data = load_json(INPUT_FILE)
    raw_records = get_records(raw_data)

    if not raw_records:
        raise ValueError("候选数据为0条，停止清洗，避免输出空数据库。")

    shares = []
    seen = set()

    for row in raw_records:
        r = make_record(row)

        if r["fund_code"] and r["fund_code"] in seen:
            r["review_reasons"].append("基金代码重复")
            r["needs_review"] = True

        if r["fund_code"]:
            seen.add(r["fund_code"])

        shares.append(r)

    master = build_master(shares)
    review = [r for r in shares if r["needs_review"]]

    meta = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": "Eastmoney",
        "version": "1.2"
    }

    save_json(SHARES_FILE, {
        **meta,
        "description": "基金份额级数据",
        "count": len(shares),
        "records": shares
    })

    save_json(MASTER_FILE, {
        **meta,
        "description": "基金主产品归组数据",
        "count": len(master),
        "records": master
    })

    save_json(REVIEW_FILE, {
        **meta,
        "description": "待人工复核数据",
        "count": len(review),
        "records": review
    })

    print("=" * 45)
    print("QDII 清洗模块 V1.2")
    print("=" * 45)
    print("候选记录:", len(raw_records))
    print("份额记录:", len(shares))
    print("主产品:", len(master))
    print("待复核:", len(review))

    print("\n指数分类:")
    for t in ("NASDAQ100", "SP500", "OTHER_NASDAQ", "UNKNOWN"):
        print(t, sum(1 for r in shares if r["index_type"] == t))

    print("\n市场分类:")
    for t in ("OTC", "EXCHANGE", "UNKNOWN"):
        print(t, sum(1 for r in shares if r["market_type"] == t))

    print("\n申购状态:")
    for t in ("OPEN", "LIMITED", "SUSPENDED", "CLOSED_PERIOD", "UNKNOWN"):
        print(t, sum(1 for r in shares if r["subscription_status"] == t))

    print("\n文件生成完成:")
    print(MASTER_FILE)
    print(SHARES_FILE)
    print(REVIEW_FILE)


if __name__ == "__main__":
    clean_funds()
