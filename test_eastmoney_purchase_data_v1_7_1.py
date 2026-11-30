
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
QDII V1.7.1 东方财富申购数据验证工具
独立测试版本，不修改原数据库及其他工作流。
"""

import argparse
import csv
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen


URL = (
    "https://fund.eastmoney.com/Data/Fund_JJJZ_Data.aspx"
    "?t=8&page=1,50000&js=reData&sort=fcode,asc"
)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Linux; Android 12; Mobile) "
        "AppleWebKit/537.36 Chrome/120.0 Safari/537.36"
    ),
    "Referer": "https://fund.eastmoney.com/",
}

COLS = [
    "code",
    "name",
    "type",
    "nav",
    "nav_date",
    "purchase_status",
    "redemption_status",
    "next_open_date",
    "min_purchase",
    "daily_limit",
    "unknown_10",
    "unknown_11",
    "fee",
]


def now_utc():
    return datetime.now(timezone.utc).isoformat()


def fetch_text():
    """下载东方财富接口原始响应。"""
    req = Request(URL, headers=HEADERS)

    with urlopen(req, timeout=45) as resp:
        status = resp.status
        raw = resp.read()

    if status != 200:
        raise RuntimeError(f"HTTP状态异常: {status}")

    if len(raw) < 1000:
        raise RuntimeError(f"响应数据过短: {len(raw)} bytes")

    text = raw.decode("utf-8-sig", errors="replace")
    return text, len(raw)


def extract_array(text):
    """
    从 JavaScript / JSONP 文本中提取 datas 数组。

    不依赖固定的 ],record: 结束标记。
    支持：
    - datas:[...]
    - datas : [...]
    - 嵌套数组
    - 字符串中的括号
    - 字符串转义符
    """

    marker = re.search(r"\bdatas\b\s*:", text)

    if not marker:
        raise ValueError("找不到 datas 数据标记")

    # 定位冒号后真正的数组起点
    pos = marker.end()

    while pos < len(text) and text[pos].isspace():
        pos += 1

    if pos >= len(text) or text[pos] != "[":
        raise ValueError(
            f"datas 后没有数组起始符，实际字符: "
            f"{text[pos:pos+50]!r}"
        )

    start = pos

    depth = 0
    in_string = False
    escape = False
    end = None

    for i in range(start, len(text)):
        ch = text[i]

        # 正在解析字符串时，不把括号作为数组结构
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue

        # 字符串开始
        if ch == '"':
            in_string = True
            continue

        # 数组层级
        if ch == "[":
            depth += 1

        elif ch == "]":
            depth -= 1

            if depth == 0:
                end = i + 1
                break

            if depth < 0:
                raise ValueError("数组括号层级异常")

    if end is None:
        raise ValueError("datas 数组未完整结束")

    array_text = text[start:end]

    return array_text


def parse_rows(text):
    """解析完整 datas 数组并转换为基金记录。"""

    array_text = extract_array(text)

    try:
        rows = json.loads(array_text)

    except json.JSONDecodeError as e:
        left = max(0, e.pos - 120)
        right = min(len(array_text), e.pos + 120)
        excerpt = array_text[left:right]

        raise ValueError(
            "datas JSON解析失败。\n"
            f"错误信息: {e}\n"
            f"错误位置附近: {excerpt}"
        ) from e

    if not isinstance(rows, list):
        raise ValueError("datas 解析结果不是数组")

    result = []

    for row in rows:

        if not isinstance(row, list):
            continue

        if len(row) < len(COLS):
            continue

        record = {}

        for i, key in enumerate(COLS):
            value = row[i]

            if value is None:
                record[key] = ""
            else:
                record[key] = str(value).strip()

        result.append(record)

    if not result:
        raise ValueError(
            f"datas解析成功，但没有有效基金记录。"
            f"原始行数={len(rows)}"
        )

    return result


def load_local_codes(data_dir):
    """读取现有数据库，汇总基金代码。"""

    codes = {}

    filenames = [
        "funds_shares.json",
        "candidates.json",
        "funds_master.json",
    ]

    for filename in filenames:

        path = data_dir / filename

        if not path.exists():
            continue

        try:
            payload = json.loads(
                path.read_text(encoding="utf-8-sig")
            )

        except Exception as e:
            print(f"本地文件读取跳过: {filename} ({e})")
            continue

        if isinstance(payload, dict):
            records = payload.get("records", [])
        elif isinstance(payload, list):
            records = payload
        else:
            records = []

        if not isinstance(records, list):
            continue

        for record in records:

            if not isinstance(record, dict):
                continue

            code = str(
                record.get("code")
                or record.get("fund_code")
                or record.get("FCODE")
                or ""
            ).strip()

            if not re.fullmatch(r"\d{6}", code):
                continue

            name = (
                record.get("name")
                or record.get("fund_name")
                or record.get("SHORTNAME")
                or ""
            )

            # 保留第一次读取的名称
            codes.setdefault(code, str(name))

    return codes


def classify_limit(raw):
    """限额初步分类，不将其直接作为购买建议。"""

    value = str(raw).strip().replace(",", "")

    if not value:
        return "UNKNOWN"

    try:
        number = float(value)

    except (ValueError, TypeError):
        return "NON_NUMERIC"

    if number < 0:
        return "NEGATIVE_NEEDS_REVIEW"

    if number >= 1e10:
        return "POSSIBLE_UNLIMITED_SENTINEL"

    if number == 0:
        return "ZERO_NEEDS_REVIEW"

    return "NUMERIC_LIMIT"


def write_failure_report(out, error, local_count):
    """失败时也输出报告，便于下载诊断。"""

    report = {
        "generated_at": now_utc(),
        "source_url": URL,
        "success": False,
        "error": str(error),
        "local_database_code_count": local_count,
        "notes": [
            "本次数据获取或解析失败。",
            "没有覆盖原有数据库。",
            "请查看 error 字段中的详细错误信息。",
        ],
    }

    path = out / "eastmoney_purchase_data_test_v1_7_1.json"

    path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    return path


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("--input", default="data")
    parser.add_argument("--output", default="test-results")
    parser.add_argument("--retry", type=int, default=2)

    args = parser.parse_args()

    input_dir = Path(args.input)
    output_dir = Path(args.output)

    output_dir.mkdir(parents=True, exist_ok=True)

    local_codes = load_local_codes(input_dir)

    print("=" * 50)
    print("QDII V1.7.1 东方财富申购数据验证")
    print("=" * 50)
    print(f"本地基金代码数量: {len(local_codes)}")

    error = None
    rows = None
    response_size = 0

    # 重试下载及解析
    for attempt in range(args.retry + 1):

        try:
            print(f"尝试获取数据: {attempt + 1}/{args.retry + 1}")

            text, response_size = fetch_text()

            print(f"响应字节数: {response_size}")

            rows = parse_rows(text)

            print(f"成功解析基金记录: {len(rows)}")

            error = None
            break

        except Exception as e:

            error = str(e)

            print(f"本次失败: {error}")

            if attempt < args.retry:
                wait_seconds = 3 * (attempt + 1)
                print(f"{wait_seconds}秒后重试...")
                time.sleep(wait_seconds)

    # 全部重试失败
    if rows is None:

        report_path = write_failure_report(
            output_dir,
            error,
            len(local_codes),
        )

        print("=" * 50)
        print("测试失败")
        print(f"错误: {error}")
        print(f"错误报告: {report_path}")

        sys.exit(1)

    # 构建代码索引
    indexed = {}

    duplicate_codes = []

    for record in rows:

        code = record.get("code", "")

        if not code:
            continue

        if code in indexed:
            duplicate_codes.append(code)

        # 保留第一条，避免后续重复覆盖
        indexed.setdefault(code, record)

    source_codes = set(indexed.keys())
    local_code_set = set(local_codes.keys())

    matched_codes = local_code_set & source_codes
    missing_codes = sorted(local_code_set - source_codes)

    # 状态统计
    status_counts = {}

    limit_counts = {}

    for record in rows:

        status = record.get("purchase_status") or "EMPTY"

        status_counts[status] = (
            status_counts.get(status, 0) + 1
        )

        category = classify_limit(record.get("daily_limit"))

        limit_counts[category] = (
            limit_counts.get(category, 0) + 1
        )

    # 本地匹配记录
    matched_records = []

    for code in sorted(matched_codes):

        record = dict(indexed[code])

        record["local_name"] = local_codes.get(code, "")

        record["limit_interpretation"] = classify_limit(
            record.get("daily_limit")
        )

        matched_records.append(record)

    coverage = (
        round(100 * len(matched_codes) / len(local_codes), 2)
        if local_codes
        else None
    )

    report = {
        "generated_at": now_utc(),
        "source_url": URL,
        "success": True,
        "response_bytes": response_size,
        "source_row_count": len(rows),
        "source_unique_code_count": len(indexed),
        "local_database_code_count": len(local_codes),
        "matched_count": len(matched_records),
        "coverage_percent": coverage,
        "missing_codes": missing_codes,
        "duplicate_source_count": len(duplicate_codes),
        "duplicate_source_codes": sorted(set(duplicate_codes)),
        "status_counts": status_counts,
        "limit_interpretation_counts": limit_counts,
        "matched_records": matched_records,
        "notes": [
            "保留原始限额字段，不直接生成购买建议。",
            "超大数值仅标记为可能的无限额哨兵值。",
            "0值及非数字限额需要人工核验。",
            "该接口为非官方数据接口，字段及稳定性可能变化。",
            "基金代码是匹配依据，不使用基金名称进行模糊匹配。",
        ],
    }

    # 输出 JSON
    json_path = (
        output_dir / "eastmoney_purchase_data_test_v1_7_1.json"
    )

    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # 输出 CSV
    csv_path = (
        output_dir / "eastmoney_purchase_data_test_v1_7_1.csv"
    )

    csv_fields = COLS + [
        "local_name",
        "limit_interpretation",
    ]

    with csv_path.open(
        "w",
        newline="",
        encoding="utf-8-sig",
    ) as file:

        writer = csv.DictWriter(
            file,
            fieldnames=csv_fields,
            extrasaction="ignore",
        )

        writer.writeheader()
        writer.writerows(matched_records)

    # 打印测试摘要
    print()
    print("=" * 50)
    print("V1.7.1 测试完成")
    print("=" * 50)
    print(f"来源总记录: {len(rows)}")
    print(f"来源唯一基金代码: {len(indexed)}")
    print(f"本地基金代码: {len(local_codes)}")
    print(f"成功匹配: {len(matched_records)}")
    print(f"覆盖率: {coverage}%")
    print(f"未匹配代码: {len(missing_codes)}")
    print(f"重复代码记录: {len(duplicate_codes)}")
    print()
    print("申购状态分布:")
    print(json.dumps(status_counts, ensure_ascii=False, indent=2))
    print()
    print("限额分类:")
    print(json.dumps(limit_counts, ensure_ascii=False, indent=2))
    print()
    print("输出文件:")
    print(json_path)
    print(csv_path)
    print("=" * 50)


if __name__ == "__main__":
    main()
