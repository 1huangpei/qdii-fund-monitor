import json
import re
from pathlib import Path
from datetime import datetime, timezone

from collector.eastmoney import fetch, parse


# 纳斯达克 / 标普关键词
KEYWORDS = [
    "纳斯达克",
    "NASDAQ",
    "标普500",
    "S&P500",
    "标准普尔500",
]


def match_fund(row):
    if not isinstance(row, list) or len(row) < 3:
        return False

    name = str(row[1]).upper()
    fund_type = str(row[2]).upper()

    text = name + " " + fund_type

    return any(keyword.upper() in text for keyword in KEYWORDS)


def safe_value(row, index):
    if len(row) > index:
        return row[index]
    return None


def classify_index(name):
    name = str(name).upper()

    if "NASDAQ" in name or "纳斯达克" in name:
        return "NASDAQ100"

    if (
        "标普500" in name
        or "S&P500" in name
        or "标准普尔500" in name
    ):
        return "SP500"

    return "UNKNOWN"


def build_candidates():
    print("开始获取东方财富基金数据...")

    response_text = fetch()
    rows = parse(response_text)

    candidates = []

    for row in rows:
        if not match_fund(row):
            continue

        name = str(safe_value(row, 1) or "")
        code = str(safe_value(row, 0) or "")

        item = {
            "fund_code": code,
            "fund_name": name,
            "index_type": classify_index(name),
            "fund_type": safe_value(row, 2),

            "nav": safe_value(row, 3),
            "nav_date": safe_value(row, 4),

            "subscription_status": safe_value(row, 5),
            "redemption_status": safe_value(row, 6),
            "status_date": safe_value(row, 7),

            "min_purchase_amount_raw": safe_value(row, 8),

            # 暂不确认该字段含义，原样保留
            "raw_limit_field": safe_value(row, 9),
            "raw_field_10": safe_value(row, 10),
            "raw_field_11": safe_value(row, 11),
            "purchase_fee_raw": safe_value(row, 12),

            # 完整原始数据，供后续核对
            "raw_row": row,
        }

        candidates.append(item)

    # 按基金代码排序
    candidates.sort(key=lambda x: x["fund_code"])

    output = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": "Eastmoney",
        "total_market_records": len(rows),
        "candidate_count": len(candidates),
        "candidates": candidates,
    }

    output_path = Path("data/candidates.json")
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with output_path.open("w", encoding="utf-8") as f:
        json.dump(
            output,
            f,
            ensure_ascii=False,
            indent=2,
        )

    print("=" * 40)
    print("基金候选数据库生成成功")
    print(f"全市场基金数量: {len(rows)}")
    print(f"候选基金数量: {len(candidates)}")
    print(f"文件保存位置: {output_path}")
    print("=" * 40)

    # 输出分类数量
    nasdaq_count = sum(
        1 for x in candidates if x["index_type"] == "NASDAQ100"
    )
    sp500_count = sum(
        1 for x in candidates if x["index_type"] == "SP500"
    )

    print(f"纳斯达克候选: {nasdaq_count}")
    print(f"标普500候选: {sp500_count}")

    return output


if __name__ == "__main__":
    build_candidates()
