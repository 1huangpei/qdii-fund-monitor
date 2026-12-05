#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抓场内（交易所）纳斯达克 100 / 标普 500 ETF 的实时价格与溢价率。

溢价率 = (场内价格 / 最新公布净值 - 1) × 100
最新净值由基金公司按 T 日公布，通常滞后一个交易日；QDII 尤其如此。
所以这里算的是「相对最新净值的溢价」，不是交易所实时 IOPV，偏保守：
远端市场大涨时可能高估溢价，所以页面把它当作「禁止买入」的闸门。

价格用新浪批量行情（一次请求），净值用东方财富 F10 接口。
"""

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

SINA = "https://hq.sinajs.cn/list={}"
ULIST = ("https://push2.eastmoney.com/api/qt/ulist.np/get?fltt=2&invt=2"
         "&fields=f12,f13,f14,f2,f3,f116,f168,f48&secids={}")
NAV_API = "https://api.fund.eastmoney.com/f10/lsjz?fundCode={}&pageIndex=1&pageSize=1"

UA = "Mozilla/5.0 (Linux; Android 12) AppleWebKit/537.36 Chrome/120 Mobile Safari/537.36"
DESKTOP_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"

# 已知的场内纳指 100 / 标普 500 ETF。新发产品在这里补一行即可。
SEED = [
    ("513100", "纳指ETF国泰", "NASDAQ100"),
    ("513300", "纳斯达克ETF华夏", "NASDAQ100"),
    ("513110", "纳指100ETF华泰柏瑞", "NASDAQ100"),
    ("513390", "纳指基金博时", "NASDAQ100"),
    ("513870", "纳斯达克100ETF", "NASDAQ100"),
    ("159941", "纳指ETF广发", "NASDAQ100"),
    ("159632", "纳斯达克ETF华安", "NASDAQ100"),
    ("159659", "纳斯达克100ETF招商", "NASDAQ100"),
    ("159660", "纳指100ETF汇添富", "NASDAQ100"),
    ("159696", "纳斯达克100ETF", "NASDAQ100"),
    ("513500", "标普500ETF博时", "SP500"),
    ("513650", "标普500ETF南方", "SP500"),
    ("159612", "标普500ETF国泰", "SP500"),
    ("159655", "标普500ETF华夏", "SP500"),
]

# 名字里带这些的不属于纯纳指100/标普500
EXCLUDE = ("科技", "生物", "医药", "消费", "半导体", "信息", "能源", "黄金", "油气", "REIT")

INDEX_NAME = {"NASDAQ100": "纳斯达克100", "SP500": "标普500"}


def now_utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def trade_date():
    return datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=8))).date().isoformat()


def sina_symbol(code):
    return ("sh" if code.startswith("5") else "sz") + code


def fetch_prices(codes):
    """一次请求拿全部价格。返回 code -> {price, prev_close, amount, name}"""
    out = {}
    for i in range(0, len(codes), 40):
        chunk = codes[i : i + 40]
        url = SINA.format(",".join(sina_symbol(c) for c in chunk))
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": "https://finance.sina.com.cn"})
        text = urllib.request.urlopen(req, timeout=20).read().decode("gbk", "replace")
        for m in re.finditer(r'hq_str_(s[hz])(\d{6})="([^"]*)"', text):
            code, body = m.group(2), m.group(3)
            parts = body.split(",")
            if len(parts) < 10:
                continue
            try:
                price = float(parts[3])
                prev = float(parts[2])
                amount = float(parts[9])
            except (ValueError, IndexError):
                continue
            out[code] = {"price": price, "prev_close": prev, "amount": amount, "name": parts[0]}
    return out


def fetch_scale(codes):
    """规模（总市值）、换手率、成交额，一次批量拿。"""
    out = {}
    secids = ",".join(("1." if c.startswith("5") else "0.") + c for c in codes)
    for i in range(2):
        try:
            req = urllib.request.Request(
                ULIST.format(secids),
                headers={"User-Agent": UA, "Referer": "https://quote.eastmoney.com/"},
            )
            obj = json.loads(urllib.request.urlopen(req, timeout=25).read().decode("utf-8", "replace"))
            for row in (obj.get("data") or {}).get("diff") or []:
                code = str(row.get("f12") or "")
                if code:
                    def num(v):
                        try:
                            f = float(v)
                            return f if f > 0 else None
                        except (TypeError, ValueError):
                            return None
                    out[code] = {
                        "scale": num(row.get("f116")),
                        "turnover_rate": num(row.get("f168")),
                    }
            return out
        except Exception:
            time.sleep(2)
    return out


def fetch_scale_yi(code, retries=2):
    """从天天基金详情页解析「规模：197.66亿元」。"""
    for i in range(retries + 1):
        try:
            req = urllib.request.Request(
                f"https://fund.eastmoney.com/{code}.html",
                headers={"User-Agent": DESKTOP_UA, "Referer": "https://fund.eastmoney.com/", "Accept-Encoding": "gzip"},
            )
            raw = urllib.request.urlopen(req, timeout=20).read()
            if raw[:2] == b"\x1f\x8b":
                import gzip
                raw = gzip.decompress(raw)
            text = raw.decode("utf-8", "replace")
            m = re.search(r"规模[^0-9]{0,60}([\d.]+)\s*亿元", text)
            if m:
                return float(m.group(1))
            return None
        except Exception:
            if i == retries:
                return None
            time.sleep(1.5)
    return None


def fetch_nav(code, retries=2):
    for i in range(retries + 1):
        try:
            req = urllib.request.Request(
                NAV_API.format(code),
                headers={"User-Agent": UA, "Referer": f"https://fundf10.eastmoney.com/jjjz_{code}.html"},
            )
            obj = json.loads(urllib.request.urlopen(req, timeout=20).read().decode("utf-8", "replace"))
            rows = ((obj.get("Data") or {}).get("LSJZList") or [])
            if not rows:
                return None
            row = rows[0]
            return {"nav": float(row["DWJZ"]), "nav_date": row["FSRQ"]}
        except Exception:
            if i == retries:
                return None
            time.sleep(1.5)
    return None


def discover():
    """从东方财富搜索接口补充新上市的 ETF。失败不影响主流程。"""
    found = []
    for key in ("纳斯达克100ETF", "纳指ETF", "标普500ETF"):
        try:
            url = "https://fundsuggest.eastmoney.com/FundSearch/api/FundSearchAPI.ashx?m=1&key=" + urllib.parse.quote(key)
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": "https://fund.eastmoney.com/"})
            obj = json.loads(urllib.request.urlopen(req, timeout=15).read().decode("utf-8", "replace"))
            for item in obj.get("Datas") or []:
                code = str(item.get("CODE") or "")
                name = str(item.get("NAME") or "")
                if len(code) == 6 and code[:1] in "15" and "ETF" in name:
                    index = "SP500" if "标普500" in name else "NASDAQ100"
                    found.append((code, name, index))
        except Exception:
            continue
    return found


def classify(name):
    """按行情里的真实名称判断，名称对不上的直接丢弃，避免标错指数。"""
    if any(w in name for w in EXCLUDE):
        return None
    if "标普" in name:
        return "SP500"
    if "纳斯达克" in name or "纳指" in name or "纳100" in name:
        return "NASDAQ100"
    return None


def collect():
    """返回场内 ETF 快照（不写文件），供 build.py 合并。"""
    seed_names = {c: n for c, n, _ in SEED}
    seeds = {c: (n, i) for c, n, i in SEED}
    for code, name, index in discover():
        if code in seeds:
            continue
        idx = classify(name) or index
        if idx:
            seeds[code] = (name, idx)

    codes = sorted(seeds)
    prices = fetch_prices(codes)

    etfs = []
    for code in codes:
        name, index = seeds[code]
        p = prices.get(code)
        if not p or p["price"] <= 0:
            continue
        live_name = (p.get("name") or "").strip()
        if live_name:
            live_index = classify(live_name)
            if live_index is None:
                continue          # 行情名称不是纳指/标普500，丢弃
            index = live_index
            name = seed_names.get(code) or live_name
        nav = fetch_nav(code)
        rec_scale = fetch_scale_yi(code)
        rec = {
            "code": code,
            "name": name,
            "index": index,
            "index_label": INDEX_NAME[index],
            "price": p["price"],
            "prev_close": p["prev_close"],
            "change_pct": round((p["price"] / p["prev_close"] - 1) * 100, 2) if p["prev_close"] else None,
            "turnover": p["amount"],
            "scale_yi": None,
            "nav": None,
            "nav_date": None,
            "premium_pct": None,
        }
        rec["scale_yi"] = rec_scale
        if nav and nav["nav"] > 0:
            rec["nav"] = nav["nav"]
            rec["nav_date"] = nav["nav_date"]
            rec["premium_pct"] = round((p["price"] / nav["nav"] - 1) * 100, 2)
        etfs.append(rec)

    etfs.sort(key=lambda x: ((x["premium_pct"] is None), x["premium_pct"] if x["premium_pct"] is not None else 999))
    return {
        "generated_at": now_utc(),
        "trade_date": trade_date(),
        "note": "溢价率 = 场内价格 / 最新公布净值 - 1，净值通常滞后一个交易日",
        "etfs": etfs,
    }


def main():
    payload = collect()
    (DATA / "quota_etf.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", "utf-8")
    ok = sum(1 for e in payload["etfs"] if e["premium_pct"] is not None)
    print(f"场内 ETF：{len(payload['etfs'])} 只，{ok} 只有溢价率")


if __name__ == "__main__":
    main()
