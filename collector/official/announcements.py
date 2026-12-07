#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""官方公告解析：从基金公告 PDF 里取申购限额。

数据源：
  公告列表  https://api.fund.eastmoney.com/f10/JJGG?fundcode={code}&type=5
  PDF       https://pdf.dfcfw.com/pdf/H2_{AN...}_1.pdf

公告里的「限制申购金额」是基金公司口径，通常分两种：
  - 直销渠道（基金公司 APP / 官网 / 公众号 / 柜台）
  - 代销渠道（东方财富、天天基金、银行、券商等）
所以我们能同时给出「官方直销额度」和「代销额度」，这也是第三方数据显示 5 元、
官方 App 显示 50 元的根本原因。

依赖 pypdf（GitHub Actions 里 pip install pypdf）。
"""

import gzip
import json
import re
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CACHE_FILE = DATA / "announcement_cache.json"

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"
LIST_API = "https://api.fund.eastmoney.com/f10/JJGG?fundcode={code}&pageIndex=1&pageSize=20&type=5"
PDF_URL = "https://pdf.dfcfw.com/pdf/H2_{id}_1.pdf"

# 标题里出现这些才当作申购相关公告
TITLE_OK = re.compile(r"(大额申购|限制申购|暂停申购|恢复申购|申购.{0,12}(限额|金额限制|上限)|金额限制)")
TITLE_BAD = re.compile(r"(节假日|终止|招募|上市|份额发售|分红|清算|开户|费率|优惠|参加|托管|审计|风险|销售机构)")


def now_utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _get(url, referer="https://fundf10.eastmoney.com/", binary=False, timeout=30):
    req = urllib.request.Request(
        url,
        headers={"User-Agent": UA, "Referer": referer, "Accept-Encoding": "gzip"},
    )
    resp = urllib.request.urlopen(req, timeout=timeout)
    body = resp.read()
    if body[:2] == b"\x1f\x8b":
        body = gzip.decompress(body)
    return body if binary else body.decode("utf-8", "replace")


def load_cache():
    try:
        return json.loads(CACHE_FILE.read_text("utf-8"))
    except Exception:
        return {}


def save_cache(cache):
    try:
        CACHE_FILE.write_text(json.dumps(cache, ensure_ascii=False, indent=1) + "\n", "utf-8")
    except Exception:
        pass


def list_announcements(code):
    obj = json.loads(_get(LIST_API.format(code=code)))
    rows = obj.get("Data") or []
    out = []
    for row in rows:
        title = str(row.get("TITLE") or "")
        if not TITLE_OK.search(title) or TITLE_BAD.search(title):
            continue
        out.append({
            "id": row.get("NOTICEID") or row.get("ID"),
            "title": title,
            "date": str(row.get("PUBLISHDATE") or "")[:10],
        })
    return out


def pdf_text(notice_id):
    raw = _get(PDF_URL.format(id=notice_id), binary=True, timeout=40)
    if raw[:4] != b"%PDF":
        return ""
    try:
        import pypdf
    except ImportError:
        return ""
    import io

    reader = pypdf.PdfReader(io.BytesIO(raw))
    return "\n".join((page.extract_text() or "") for page in reader.pages[:6])


def normalize(text):
    t = text.replace("\u00a0", " ")
    # 数字中间被排版拆开的情况：50 . 00 / 1 000
    t = re.sub(r"(?<=\d)\s+(?=[\d.]\d)", "", t)
    return re.sub(r"\s+", " ", t)


def amount(text, patterns):
    for pat in patterns:
        for m in re.finditer(pat, text):
            try:
                value = float(m.group(1).replace(",", ""))
            except (ValueError, IndexError):
                continue
            if value > 0:
                return int(value) if value.is_integer() else value
    return None


def parse_notice(text, title):
    """返回 {status, direct, agency, class_limits}"""
    t = normalize(text)
    # 「暂停大额申购」= 限大额；只有「暂停申购」才是不能买
    big_limit = bool(re.search(r"(暂停|限制)大额申购", t)) or ("暂停大额申购" in title) or ("限制大额申购" in title)
    paused = (not big_limit) and (
        "暂停申购" in title or "暂停接受申购" in t or bool(re.search(r"暂停申购(?!大额)", t))
    ) and "恢复申购" not in title

    # 份额类别 → 限额，例如「A 类人民币份额、C 类人民币份额…限额为 5.00 元」
    class_limits = {}
    for m in re.finditer(
        r"((?:[A-Z]\s*类(?:人民币|美元)?份额[、和及与]?\s*)+)[^。；]{0,90}?限额为\s*([\d,]+(?:\.\d+)?)\s*元",
        t,
    ):
        letters = re.findall(r"([A-Z])\s*类", m.group(1))
        try:
            value = float(m.group(2).replace(",", ""))
        except ValueError:
            continue
        for letter in letters:
            class_limits.setdefault(letter, int(value) if value.is_integer() else value)

    direct = amount(t, [
        r"直销渠道[^。；]{0,120}?不超过\s*([\d,]+(?:\.\d+)?)\s*元",
        r"本公司直销[^。；]{0,120}?不超过\s*([\d,]+(?:\.\d+)?)\s*元",
        r"限制申购金额[（(][^）)]*[）)]\s*([\d,]+(?:\.\d+)?)",
        r"下属基金份额的限制金额[^0-9]{0,20}([\d,]+(?:\.\d+)?)",
    ])
    agency = amount(t, [
        r"代销机构[^。；]{0,120}?不超过\s*([\d,]+(?:\.\d+)?)\s*元",
        r"各代销[^。；]{0,120}?不超过\s*([\d,]+(?:\.\d+)?)\s*元",
        r"销售机构[^。；]{0,120}?不超过\s*([\d,]+(?:\.\d+)?)\s*元",
    ])

    # 「下属基金份额的代码 + 限制金额」表格：按 6 位代码顺序对齐金额
    code_limits = {}
    codes_seq = None
    for m in re.finditer(r"(?<!\d)((?:\d{6}){2,})(?!\d)", t):
        seq = m.group(1)
        if len(seq) % 6 == 0 and 6 <= len(seq) <= 60:
            codes_seq = [seq[i:i + 6] for i in range(0, len(seq), 6)]
            break
    if not codes_seq:
        single = re.search(r"(?:下属基金份额的代码|基金份额的代码|交易代码)\s*(\d{6})(?!\d)", t)
        if single:
            codes_seq = [single.group(1)]
    if codes_seq:
        idx = t.find("限制金额")
        if idx < 0:
            idx = t.find("限制申购金额")
        if idx >= 0:
            seg = t[idx:idx + 20 + 14 * len(codes_seq)]
            vals = []
            for num in re.findall(r"([\d,]+(?:\.\d+)?)\s*元", seg):
                try:
                    v = float(num.replace(",", ""))
                except ValueError:
                    continue
                if v > 0:
                    vals.append(int(v) if v.is_integer() else v)
            vals = vals[:len(codes_seq)]
            if len(vals) == len(codes_seq):
                code_limits = dict(zip(codes_seq, vals))

    limited = bool(class_limits) or bool(code_limits) or direct is not None or agency is not None
    if paused:
        status = "SUSPENDED"
    elif limited:
        status = "LIMITED"
    else:
        status = "OPEN"
    return {"status": status, "direct": direct, "agency": agency,
            "class_limits": class_limits, "code_limits": code_limits}


def share_class(code):
    """从基金代码反查份额类别（A/C/E/F/I/T 等），由 build.py 传入的映射覆盖。"""
    return SHARE_MAP.get(code, "")


SHARE_MAP = {}


def resolve_limit(parsed, letter, code=None):
    """把公告里的份额类别限额，解析成这只基金自己的额度。"""
    code_limits = parsed.get("code_limits") or {}
    if code and code in code_limits:
        return code_limits[code]
    limits = parsed.get("class_limits") or {}
    if letter and letter in limits:
        return limits[letter]
    if letter in ("B", "C") and "A" in limits:
        return limits["A"]      # A/C 通常同额
    if parsed.get("direct") is not None:
        return parsed["direct"]
    if parsed.get("agency") is not None:
        return parsed["agency"]
    if len(set(limits.values())) == 1:
        return next(iter(limits.values()))
    return None


def collect(codes, cache=None, max_fetch=60):
    """抓取公告额度。返回 {code: {status, direct, agency, date, title, id}}"""
    cache = cache if cache is not None else load_cache()
    result = {}
    fetched = 0
    for code in sorted(codes):
        try:
            items = list_announcements(code)
        except Exception:
            continue
        if not items:
            continue
        latest = items[0]
        key = f"{code}:{latest['id']}"
        if key in cache:
            result[code] = cache[key]
            continue
        if fetched >= max_fetch:
            continue
        try:
            text = pdf_text(latest["id"])
        except Exception:
            text = ""
        fetched += 1
        if not text:
            continue
        parsed = parse_notice(text, latest["title"])
        if parsed["status"] == "OPEN" and not parsed["direct"] and not parsed["agency"]:
            # 恢复申购类公告也可能没有金额
            parsed["status"] = "OPEN"
        parsed.update({"date": latest["date"], "title": latest["title"][:60], "id": latest["id"]})
        parsed["resolved"] = resolve_limit(parsed, share_class(code), code)
        result[code] = parsed
        cache[key] = parsed
        time.sleep(0.2)
    save_cache(cache)
    return result


if __name__ == "__main__":
    codes = ["000834", "008971", "021778", "016452"]
    for code, row in collect(codes, cache={}).items():
        print(code, row["status"], "direct", row["direct"], "agency", row["agency"], row["date"])
