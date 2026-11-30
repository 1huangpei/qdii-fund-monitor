
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
QDII V1.7.2 多渠道基金额度数据库

功能：
1. 读取基金数据
2. 建立基金 × 渠道独立记录
3. 生成 CSV 空白观察模板
4. 读取人工观察数据
5. 验证数据格式
6. 生成 JSON、CSV 审计及渠道统计

注意：
不自动猜测额度，不将空白数据认定为可购买。
"""

import argparse
import csv
import json
import os
import re
from datetime import datetime, timezone


# =========================
# 1. 渠道配置
# =========================

CHANNELS = [
    {
        "channel_id": "fund_company_direct",
        "channel_name": "基金公司官方直销App",
        "channel_type": "OFFICIAL_DIRECT",
        "priority": 1,
    },
    {
        "channel_id": "tiantian_fund",
        "channel_name": "天天基金",
        "channel_type": "THIRD_PARTY",
        "priority": 2,
    },
    {
        "channel_id": "eastmoney",
        "channel_name": "东方财富",
        "channel_type": "THIRD_PARTY",
        "priority": 2,
    },
    {
        "channel_id": "alipay",
        "channel_name": "支付宝",
        "channel_type": "THIRD_PARTY",
        "priority": 2,
    },
    {
        "channel_id": "exchange",
        "channel_name": "场内交易",
        "channel_type": "EXCHANGE",
        "priority": 3,
    },
]


# =========================
# 2. 字段定义
# =========================

STATUSES = {
    "OPEN",
    "LIMITED",
    "SUSPENDED",
    "CLOSED",
    "UNKNOWN",
    "EXCHANGE_TRADING",
    "SUBSCRIBABLE",
    "NOT_AVAILABLE",
}

VERIFICATIONS = {
    "VERIFIED",
    "SELF_REPORTED",
    "UNVERIFIED",
}

CSV_FIELDS = [
    "code",
    "fund_name",
    "share",
    "channel_id",
    "channel_name",
    "channel_type",
    "purchase_status",
    "daily_limit",
    "min_purchase",
    "fee",
    "observed_at",
    "verification",
    "evidence",
    "notes",
]

CODE_KEYS = {
    "code",
    "fundcode",
    "fund_code",
    "fundid",
    "share_code",
    "sharecode",
}

NAME_KEYS = {
    "name",
    "fundname",
    "fund_name",
    "shortname",
    "short_name",
    "productname",
    "product_name",
}

SHARE_KEYS = {
    "share",
    "share_class",
    "shareclass",
    "class",
    "份额",
    "份额类别",
}


# =========================
# 3. 基础工具
# =========================

def now_utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_json(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return None


def norm_key(key):
    return re.sub(
        r"[^a-z0-9]",
        "",
        str(key).lower()
    )


def pick(data, keyset):
    wanted = {norm_key(k) for k in keyset}

    for key, value in data.items():
        if norm_key(key) in wanted:
            if value not in (None, ""):
                return value

    return ""


def valid_code(value):
    value = str(value).strip()
    return bool(re.fullmatch(r"\d{6}", value))


# =========================
# 4. 读取基金数据
# =========================

def records_from_json(obj):

    if isinstance(obj, list):
        return [
            item for item in obj
            if isinstance(item, dict)
        ]

    if isinstance(obj, dict):

        for key in (
            "records",
            "funds",
            "data",
            "items",
            "list",
        ):
            value = obj.get(key)

            if isinstance(value, list):
                return [
                    item for item in value
                    if isinstance(item, dict)
                ]

        # 兼容多层 JSON 包装
        for value in obj.values():

            if isinstance(value, dict):

                result = records_from_json(value)

                if result:
                    return result

    return []


def load_funds(input_dir):

    files = [
        "funds_shares.json",
        "candidates.json",
        "funds_master.json",
    ]

    funds = {}

    for filename in files:

        path = os.path.join(input_dir, filename)

        obj = load_json(path)

        if obj is None:
            continue

        records = records_from_json(obj)

        for row in records:

            code = pick(row, CODE_KEYS)

            if not valid_code(code):
                continue

            code = str(code).strip()

            name = str(
                pick(row, NAME_KEYS)
                or "未命名基金"
            ).strip()

            share = str(
                pick(row, SHARE_KEYS)
                or "未知份额"
            ).strip()

            # 防止将指数类型误当成份额类别
            if share.lower() in {
                "index",
                "qdii",
                "fund",
                "基金",
                "指数",
                "指数型",
            }:
                share = "未知份额"

            if code not in funds:

                funds[code] = {
                    "code": code,
                    "fund_name": name,
                    "share": share,
                }

            else:

                old = funds[code]

                if (
                    old["fund_name"] == "未命名基金"
                    and name != "未命名基金"
                ):
                    old["fund_name"] = name

                if (
                    old["share"] == "未知份额"
                    and share != "未知份额"
                ):
                    old["share"] = share

    return sorted(
        funds.values(),
        key=lambda x: (
            x["code"],
            x["share"]
        )
    )


# =========================
# 5. 创建观察模板
# =========================

def create_template(funds, path):

    os.makedirs(
        os.path.dirname(path) or ".",
        exist_ok=True
    )

    # 已有文件绝不覆盖
    if os.path.exists(path):
        return False

    with open(
        path,
        "w",
        newline="",
        encoding="utf-8-sig"
    ) as f:

        writer = csv.DictWriter(
            f,
            fieldnames=CSV_FIELDS
        )

        writer.writeheader()

        for fund in funds:

            for channel in CHANNELS:

                writer.writerow({

                    "code": fund["code"],
                    "fund_name": fund["fund_name"],
                    "share": fund["share"],

                    "channel_id":
                        channel["channel_id"],

                    "channel_name":
                        channel["channel_name"],

                    "channel_type":
                        channel["channel_type"],

                    "purchase_status": "",
                    "daily_limit": "",
                    "min_purchase": "",
                    "fee": "",
                    "observed_at": "",

                    "verification": "UNVERIFIED",

                    "evidence": "",
                    "notes": "",
                })

    return True


# =========================
# 6. 读取观察记录
# =========================

def load_observations(path):

    if not os.path.isfile(path):
        return []

    rows = []

    with open(
        path,
        "r",
        newline="",
        encoding="utf-8-sig"
    ) as f:

        reader = csv.DictReader(f)

        for row in reader:

            # 跳过完全没有填写的模板行
            fields_to_check = [
                "purchase_status",
                "daily_limit",
                "min_purchase",
                "fee",
                "observed_at",
                "evidence",
                "notes",
            ]

            if not any(
                str(row.get(field, "")).strip()
                for field in fields_to_check
            ):
                continue

            clean_row = {}

            for field in CSV_FIELDS:
                clean_row[field] = str(
                    row.get(field, "") or ""
                ).strip()

            rows.append(clean_row)

    return rows


# =========================
# 7. 数值验证
# =========================

def is_numeric_nonnegative(value):

    if value is None or str(value).strip() == "":
        return True

    try:
        return float(
            str(value).replace(",", "")
        ) >= 0

    except ValueError:
        return False


# =========================
# 8. 观察记录审计
# =========================

def validate_observations(rows, funds):

    known_codes = {
        fund["code"]
        for fund in funds
    }

    audit = []

    for row_number, row in enumerate(rows, start=2):

        errors = []

        code = row.get("code", "").strip()

        if not valid_code(code):

            errors.append(
                "INVALID_FUND_CODE"
            )

        elif code not in known_codes:

            errors.append(
                "FUND_CODE_NOT_IN_INPUT_DATABASE"
            )

        if not row.get("channel_id"):

            errors.append(
                "MISSING_CHANNEL_ID"
            )

        status = (
            row.get("purchase_status", "")
            .strip()
            .upper()
        )

        if status and status not in STATUSES:

            errors.append(
                "INVALID_PURCHASE_STATUS"
            )

        verification = (
            row.get("verification", "")
            .strip()
            .upper()
        )

        if (
            verification
            and verification not in VERIFICATIONS
        ):

            errors.append(
                "INVALID_VERIFICATION"
            )

        for field in (
            "daily_limit",
            "min_purchase",
            "fee",
        ):

            if not is_numeric_nonnegative(
                row.get(field)
            ):

                errors.append(
                    "INVALID_NUMERIC_"
                    + field.upper()
                )

        observed_at = row.get(
            "observed_at", ""
        ).strip()

        if observed_at:

            try:

                datetime.fromisoformat(
                    observed_at.replace(
                        "Z",
                        "+00:00"
                    )
                )

            except ValueError:

                errors.append(
                    "INVALID_OBSERVED_AT_FORMAT"
                )

        # VERIFIED 必须附带证据说明
        if (
            verification == "VERIFIED"
            and not row.get("evidence")
        ):

            errors.append(
                "VERIFIED_WITHOUT_EVIDENCE"
            )

        audit.append({

            "csv_row": row_number,

            "code": code,

            "fund_name":
                row.get("fund_name", ""),

            "share":
                row.get("share", ""),

            "channel_id":
                row.get("channel_id", ""),

            "purchase_status":
                status or "EMPTY",

            "verification":
                verification or "UNVERIFIED",

            "result":
                "ERROR" if errors
                else "VALID_FORMAT",

            "errors":
                ";".join(errors),
        })

    return audit


# =========================
# 9. 渠道统计
# =========================

def channel_summary(rows):

    # 先建立所有渠道，哪怕没有观察数据也显示出来
    summary = {}

    for channel in CHANNELS:

        summary[channel["channel_id"]] = {

            "channel_name":
                channel["channel_name"],

            "total_observations": 0,

            "verified": 0,
            "self_reported": 0,
            "unverified": 0,

            "status_counts": {},
        }

    for row in rows:

        channel_id = (
            row.get("channel_id")
            or "UNKNOWN"
        )

        # 兼容未知渠道
        if channel_id not in summary:

            summary[channel_id] = {

                "channel_name":
                    row.get("channel_name", ""),

                "total_observations": 0,

                "verified": 0,
                "self_reported": 0,
                "unverified": 0,

                "status_counts": {},
            }

        item = summary[channel_id]

        item["total_observations"] += 1

        verification = (
            row.get("verification")
            or "UNVERIFIED"
        ).upper()

        if verification == "VERIFIED":

            item["verified"] += 1

        elif verification == "SELF_REPORTED":

            item["self_reported"] += 1

        else:

            item["unverified"] += 1

        status = (
            row.get("purchase_status")
            or "EMPTY"
        ).upper()

        item["status_counts"][status] = (
            item["status_counts"].get(
                status, 0
            ) + 1
        )

    return summary


# =========================
# 10. 输出 JSON
# =========================

def write_json(path, payload):

    with open(
        path,
        "w",
        encoding="utf-8"
    ) as f:

        json.dump(
            payload,
            f,
            ensure_ascii=False,
            indent=2
        )

        f.write("\n")


# =========================
# 11. 主程序
# =========================

def main():

    parser = argparse.ArgumentParser(
        description="QDII V1.7.2 多渠道数据库"
    )

    parser.add_argument(
        "--input",
        default="data"
    )

    parser.add_argument(
        "--output",
        default="v1_7_2_results"
    )

    parser.add_argument(
        "--template",
        default="data/channel_observations_v1_7_2.csv"
    )

    args = parser.parse_args()

    os.makedirs(
        args.output,
        exist_ok=True
    )

    print("开始读取基金数据...")

    funds = load_funds(args.input)

    if not funds:

        raise SystemExit(
            "错误：未找到有效基金代码。\n"
            "请确认 data 文件夹中存在基金 JSON 文件。"
        )

    print("基金数量:", len(funds))

    print("建立多渠道模板...")

    created = create_template(
        funds,
        args.template
    )

    observations = load_observations(
        args.template
    )

    audit = validate_observations(
        observations,
        funds
    )

    summary = channel_summary(
        observations
    )

    # 数据库文件
    database = {

        "generated_at": now_utc(),

        "version": "1.7.2",

        "source_files": [
            filename
            for filename in (
                "funds_shares.json",
                "candidates.json",
                "funds_master.json",
            )
            if os.path.exists(
                os.path.join(
                    args.input,
                    filename
                )
            )
        ],

        "fund_count": len(funds),

        "channels": CHANNELS,

        "observation_count":
            len(observations),

        "note":
            "额度和购买状态按渠道独立记录。"
            "空白模板不代表可以购买。"
            "格式验证不代表来源真实性。",

        "records": observations,
    }

    write_json(
        os.path.join(
            args.output,
            "channel_database_v1_7_2.json"
        ),
        database
    )

    # 审计 CSV
    audit_path = os.path.join(
        args.output,
        "channel_observations_audit_v1_7_2.csv"
    )

    audit_fields = [
        "csv_row",
        "code",
        "fund_name",
        "share",
        "channel_id",
        "purchase_status",
        "verification",
        "result",
        "errors",
    ]

    with open(
        audit_path,
        "w",
        newline="",
        encoding="utf-8-sig"
    ) as f:

        writer = csv.DictWriter(
            f,
            fieldnames=audit_fields
        )

        writer.writeheader()
        writer.writerows(audit)

    # 渠道统计 JSON
    write_json(
        os.path.join(
            args.output,
            "channel_summary_v1_7_2.json"
        ),
        {
            "generated_at": now_utc(),
            "channels": summary,
        }
    )

    error_count = sum(
        1
        for row in audit
        if row["result"] == "ERROR"
    )

    print("=" * 50)
    print("QDII V1.7.2 多渠道数据库生成完成")
    print("=" * 50)
    print("基金数量:", len(funds))
    print("渠道数量:", len(CHANNELS))
    print(
        "观察记录数量:",
        len(observations)
    )
    print(
        "格式错误记录:",
        error_count
    )
    print(
        "模板状态:",
        "新建模板"
        if created
        else "已有模板，保留原内容"
    )
    print("输出目录:", args.output)
    print("=" * 50)


if __name__ == "__main__":
    main()
