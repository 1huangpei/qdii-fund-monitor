
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
QDII V1.7.3
东方财富第三方申购数据独立采集器

仅作为第三方渠道参考，不代表基金公司官方直销额度。
"""

import argparse
import csv
import json
import os
import re
import urllib.request
from datetime import datetime, timezone


URL = (
    "https://fund.eastmoney.com/Data/"
    "Fund_JJJZ_Data.aspx"
    "?t=8&page=1,50000&js=reData&sort=fcode,asc"
)

HEADERS = [
    "code",
    "fund_name",
    "share",
    "channel_id",
    "channel_name",
    "channel_type",
    "purchase_status",
    "daily_limit",
    "quota_type",
    "min_purchase",
    "fee",
    "observed_at",
    "verification",
    "source",
    "raw_status",
    "raw_limit",
    "notes",
]


def now_utc():
    return datetime.now(timezone.utc).isoformat(
        timespec="seconds"
    )


def norm_key(key):
    return re.sub(
        r"[^a-z0-9]",
        "",
        str(key).lower()
    )


def find_value(row, keys):
    wanted = {norm_key(k) for k in keys}

    if not isinstance(row, dict):
        return ""

    for key, value in row.items():
        if norm_key(key) in wanted and value not in (None, ""):
            return value

    return ""


def valid_code(value):
    return bool(
        re.fullmatch(
            r"\d{6}",
            str(value).strip()
        )
    )


def extract_records(obj):
    if isinstance(obj, list):
        return [
            x for x in obj
            if isinstance(x, dict)
        ]

    if isinstance(obj, dict):
        for key in (
            "records",
            "funds",
            "data",
            "items",
        ):
            value = obj.get(key)
            if isinstance(value, list):
                return [
                    x for x in value
                    if isinstance(x, dict)
                ]

        for value in obj.values():
            if isinstance(value, dict):
                result = extract_records(value)
                if result:
                    return result

    return []


def load_local_codes(input_dir):
    filenames = [
        "funds_shares.json",
        "candidates.json",
        "funds_master.json",
    ]

    funds = {}

    for filename in filenames:
        path = os.path.join(input_dir, filename)

        if not os.path.isfile(path):
            continue

        try:
            with open(path, encoding="utf-8") as f:
                obj = json.load(f)
        except Exception as exc:
            print("读取失败:", filename, str(exc))
            continue

        for row in extract_records(obj):
            code = find_value(
                row,
                [
                    "code",
                    "fundcode",
                    "fund_code",
                ]
            )

            if not valid_code(code):
                continue

            code = str(code).strip()

            name = find_value(
                row,
                [
                    "name",
                    "fundname",
                    "fund_name",
                ]
            )

            share = find_value(
                row,
                [
                    "share",
                    "share_class",
                    "shareclass",
                ]
            )

            funds.setdefault(
                code,
                {
                    "code": code,
                }
            )

            if name:
                funds[code]["fund_name"] = str(name)

            if share:
                funds[code]["share"] = str(share)

    return funds


def fetch_data():
    request = urllib.request.Request(
        URL,
        headers={
            "User-Agent": (
                "Mozilla/5.0 "
                "(Linux; Android 12) "
                "AppleWebKit/537.36 "
                "Chrome/120.0 Mobile Safari/537.36"
            ),
            "Referer": (
                "https://fund.eastmoney.com/"
                "Fund_sgzt_bzdm.html"
            ),
        },
    )

    with urllib.request.urlopen(
        request,
        timeout=60
    ) as response:
        raw = response.read().decode(
            "utf-8",
            errors="replace"
        )

    return raw


def extract_datas(raw):
    """
    从 JS 包装文本中安全提取 datas 数组。
    不直接把整个 JS 响应当 JSON。
    """

    marker = "datas:"
    start = raw.find(marker)

    if start < 0:
        raise ValueError(
            "响应中未找到 datas 字段"
        )

    start += len(marker)

    while start < len(raw) and raw[start].isspace():
        start += 1

    if start >= len(raw) or raw[start] != "[":
        raise ValueError(
            "datas 字段不是数组"
        )

    depth = 0
    in_string = False
    escape = False

    for i in range(start, len(raw)):
        char = raw[i]

        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
            continue

        if char == '"':
            in_string = True

        elif char == "[":
            depth += 1

        elif char == "]":
            depth -= 1

            if depth == 0:
                text = raw[start:i + 1]
                return json.loads(text)

    raise ValueError(
        "datas 数组解析不完整"
    )


def parse_limit(raw_limit):
    value = str(raw_limit or "").strip()

    if value == "":
        return "", "UNKNOWN"

    try:
        amount = float(
            value.replace(",", "")
        )
    except ValueError:
        return "", "UNKNOWN"

    # 东方财富公开字段的无限额哨兵值
    if amount >= 10_000_000_000:
        return "UNLIMITED", "UNLIMITED"

    if amount < 0:
        return "", "UNKNOWN"

    if amount.is_integer():
        return str(int(amount)), "LIMITED"

    return str(amount), "LIMITED"


def normalize_status(raw_status):
    status = str(
        raw_status or ""
    ).strip()

    mapping = {
        "开放申购": "OPEN",
        "限大额": "LIMITED",
        "暂停申购": "SUSPENDED",
        "场内交易": "EXCHANGE_TRADING",
        "封闭期": "CLOSED",
        "认购期": "SUBSCRIBABLE",
    }

    return mapping.get(
        status,
        "UNKNOWN"
    )


def parse_records(data, local_funds):
    output = []

    for item in data:
        if not isinstance(item, list):
            continue

        if len(item) < 13:
            continue

        code = str(item[0]).strip()

        if code not in local_funds:
            continue

        fund = local_funds[code]

        raw_status = str(
            item[5] or ""
        ).strip()

        raw_limit = str(
            item[9] or ""
        ).strip()

        raw_min = str(
            item[8] or ""
        ).strip()

        raw_fee = str(
            item[12] or ""
        ).strip()

        purchase_status = normalize_status(
            raw_status
        )

        daily_limit, quota_type = parse_limit(
            raw_limit
        )

        # 场内交易没有场外申购额度概念
        if purchase_status == "EXCHANGE_TRADING":
            daily_limit = ""
            quota_type = "EXCHANGE"

        output.append({
            "code": code,
            "fund_name": (
                str(item[1] or "")
                or fund.get("fund_name", "")
            ),
            "share": fund.get("share", ""),
            "channel_id": "eastmoney",
            "channel_name": "东方财富",
            "channel_type": "THIRD_PARTY",
            "purchase_status": purchase_status,
            "daily_limit": daily_limit,
            "quota_type": quota_type,
            "min_purchase": raw_min,
            "fee": raw_fee,
            "observed_at": now_utc(),
            "verification": "UNVERIFIED",
            "source": "Eastmoney public endpoint",
            "raw_status": raw_status,
            "raw_limit": raw_limit,
            "notes": (
                "第三方数据；"
                "需以实际购买页面为准"
            ),
        })

    return output


def write_csv(path, rows):
    with open(
        path,
        "w",
        newline="",
        encoding="utf-8-sig"
    ) as f:
        writer = csv.DictWriter(
            f,
            fieldnames=HEADERS
        )
        writer.writeheader()
        writer.writerows(rows)


def write_json(path, data):
    with open(
        path,
        "w",
        encoding="utf-8"
    ) as f:
        json.dump(
            data,
            f,
            ensure_ascii=False,
            indent=2
        )
        f.write("\n")


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--input",
        default="data"
    )

    parser.add_argument(
        "--output",
        default="v1_7_3_results"
    )

    args = parser.parse_args()

    os.makedirs(
        args.output,
        exist_ok=True
    )

    print("读取本地基金数据库...")

    local_funds = load_local_codes(
        args.input
    )

    if not local_funds:
        raise SystemExit(
            "没有读取到基金代码，请检查 data 目录"
        )

    print(
        "监控基金代码数量:",
        len(local_funds)
    )

    print("获取东方财富数据...")

    raw = fetch_data()

    print(
        "响应长度:",
        len(raw)
    )

    source_data = extract_datas(raw)

    print(
        "全市场源记录:",
        len(source_data)
    )

    rows = parse_records(
        source_data,
        local_funds
    )

    found_codes = {
        row["code"]
        for row in rows
    }

    missing_codes = sorted(
        set(local_funds) - found_codes
    )

    payload = {
        "generated_at": now_utc(),
        "version": "1.7.3",
        "source": "Eastmoney",
        "channel_id": "eastmoney",
        "channel_type": "THIRD_PARTY",
        "monitored_fund_count": len(local_funds),
        "matched_fund_count": len(found_codes),
        "record_count": len(rows),
        "missing_codes": missing_codes,
        "note": (
            "第三方数据，不能替代官方直销额度。"
            "UNLIMITED 为源数据哨兵值的归一化结果。"
            "UNVERIFIED 表示未进行人工渠道验证。"
        ),
        "records": rows,
    }

    json_path = os.path.join(
        args.output,
        "eastmoney_channel_v1_7_3.json"
    )

    csv_path = os.path.join(
        args.output,
        "eastmoney_channel_v1_7_3.csv"
    )

    missing_path = os.path.join(
        args.output,
        "eastmoney_missing_codes_v1_7_3.csv"
    )

    write_json(
        json_path,
        payload
    )

    write_csv(
        csv_path,
        rows
    )

    with open(
        missing_path,
        "w",
        newline="",
        encoding="utf-8-sig"
    ) as f:

        writer = csv.writer(f)

        writer.writerow([
            "code",
            "fund_name",
            "share",
        ])

        for code in missing_codes:
            fund = local_funds[code]

            writer.writerow([
                code,
                fund.get("fund_name", ""),
                fund.get("share", ""),
            ])

    print("=" * 45)
    print("V1.7.3 数据采集完成")
    print("=" * 45)
    print("监控基金:", len(local_funds))
    print("匹配成功:", len(found_codes))
    print("匹配率:", round(
        len(found_codes) / len(local_funds) * 100,
        2
    ), "%")
    print("缺失代码:", len(missing_codes))
    print("生成文件:")
    print(json_path)
    print(csv_path)
    print(missing_path)
    print("=" * 45)


if __name__ == "__main__":
    main()
