#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抓东方财富全市场申购状态，只保留我们关注的 QDII 基金。

数据口径：东方财富（第三方代销渠道）的“日累计申购限额”。
它不代表基金公司官方直销额度，官方额度可能更高。
"""

import gzip
import json
import re
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

URL = (
    "https://fund.eastmoney.com/Data/Fund_JJJZ_Data.aspx"
    "?t=8&page=1,50000&js=reData&sort=fcode,asc"
)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Linux; Android 12) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0 Mobile Safari/537.36"
    ),
    "Referer": "https://fund.eastmoney.com/Fund_sgzt_bzdm.html",
    "Accept-Encoding": "gzip",
}

STATUS_MAP = {
    "开放申购": "OPEN",
    "限大额": "LIMITED",
    "暂停申购": "SUSPENDED",
    "场内交易": "EXCHANGE",
    "封闭期": "CLOSED",
    "认购期": "SUBSCRIPTION",
}

# 基金公司不想要的哨兵值，当成“未公布”
SENTINEL = 10_000_000_000


def now_utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def fetch(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=60) as resp:
        raw = resp.read()
        if resp.headers.get("Content-Encoding") == "gzip":
            raw = gzip.decompress(raw)
    return raw.decode("utf-8", errors="replace")


def extract_datas(raw):
    """从 JS 包装文本里截出 datas 数组，不把整个响应当 JSON。"""
    marker = "datas:"
    start = raw.find(marker)
    if start < 0:
        raise ValueError("响应中未找到 datas 字段")
    start += len(marker)
    while start < len(raw) and raw[start].isspace():
        start += 1
    if start >= len(raw) or raw[start] != "[":
        raise ValueError("datas 字段不是数组")

    depth = 0
    in_string = False
    escape = False
    for i in range(start, len(raw)):
        ch = raw[i]
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                return json.loads(raw[start : i + 1])
    raise ValueError("datas 数组解析不完整")


def parse_limit(raw_limit):
    """返回 (limit_yuan 或 None, quota_type)。

    东方财富的限额字段里，0 有两种含义：
      - 开放申购 + 0：通常表示“未设限额”
      - 限大额 + 0：表示限购但没公布具体额度
    所以这里不把 0 当成“只能买 0 元”。
    """
    text = str(raw_limit or "").strip().replace(",", "")
    if text == "":
        return None, "UNKNOWN"
    try:
        amount = float(text)
    except ValueError:
        return None, "UNKNOWN"

    if amount >= SENTINEL:
        return None, "UNLIMITED"
    if amount <= 0:
        return None, "ZERO"
    return (int(amount) if amount.is_integer() else amount), "LIMITED"


NON_PURE = ("等权", "精选", "生物", "科技", "医药", "消费", "信息", "半导体",
            "红利", "增强", "价值", "成长", "低波", "金矿", "油气")


def is_pure_index(name):
    if not ("纳斯达克100" in name or "纳指100" in name or "标普500" in name):
        return False
    if "美元" in name or "美汇" in name or "美钞" in name:
        return False          # 不要美元份额
    return not any(w in name for w in NON_PURE)


def normalize(item, wanted):
    code = str(item[0]).strip()
    if code not in wanted:
        return None

    raw_status = str(item[5] or "").strip()
    status = STATUS_MAP.get(raw_status, "UNKNOWN")
    limit, quota_type = parse_limit(item[9])
    min_purchase = str(item[8] or "").strip()

    if status in {"SUSPENDED", "CLOSED", "EXCHANGE", "SUBSCRIPTION"}:
        limit = None
        quota_type = "NOT_APPLICABLE"

    return {
        "code": code,
        "name": str(item[1] or "").strip() or wanted[code]["fund_name"],
        "status": status,
        "raw_status": raw_status,
        "limit": limit,
        "quota_type": quota_type,
        "min_purchase": min_purchase,
        "channel": "东方财富（第三方）",
    }


def main():
    raw = fetch(URL)
    rows = extract_datas(raw)

    funds = {}
    for item in rows:
        if not isinstance(item, list) or len(item) < 13:
            continue
        name = str(item[1] or "").strip()
        if not is_pure_index(name):
            continue
        rec = normalize(item, {str(item[0]).strip(): {"fund_name": name}})
        if rec:
            funds[rec["code"]] = rec

    payload = {
        "generated_at": now_utc(),
        "source": "eastmoney",
        "source_url": URL,
        "channel": "东方财富（第三方）",
        "watched": len(wanted),
        "matched": len(funds),
        "missing": sorted(set(wanted) - set(funds)),
        "funds": funds,
    }
    out = DATA / "quota_eastmoney.json"
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", "utf-8")
    print(f"东方财富：{len(funds)}/{len(wanted)} 只匹配，写入 {out}")


if __name__ == "__main__":
    main()
