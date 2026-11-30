
"""V1.7.1 东方财富全市场申购数据验证（独立测试）"""
from __future__ import annotations
import argparse, csv, json, re, sys, time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

URL = "https://fund.eastmoney.com/Data/Fund_JJJZ_Data.aspx?t=8&page=1,50000&js=reData&sort=fcode,asc"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Linux; Android 12) AppleWebKit/537.36 Chrome/120.0 Mobile Safari/537.36",
    "Referer": "https://fund.eastmoney.com/Fund_sgzt_bzdm.html",
}
COLS = ["code","name","type","nav","nav_date","purchase_status",
         "redemption_status","next_open_date","min_purchase","daily_limit",
         "unknown_10","unknown_11","fee"]

def fetch_text():
    req = Request(URL, headers=HEADERS)
    with urlopen(req, timeout=45) as resp:
        if resp.status != 200:
            raise RuntimeError(f"HTTP {resp.status}")
        raw = resp.read()
    text = raw.decode("utf-8-sig", errors="replace")
    if len(raw) < 1000:
        raise RuntimeError(f"响应异常，只有 {len(raw)} 字节")
    return text, len(raw)

def parse_rows(text):
    marker = "datas:["
    start = text.find(marker)
    if start < 0:
        raise ValueError("找不到 datas 数据区")
    start += len(marker)
    end = text.find("],record:", start)
    if end < 0:
        raise ValueError("找不到数据区结束标记")
    rows = json.loads(text[start:end] + "]")
    result = []
    for row in rows:
        if not isinstance(row, list) or len(row) < 13:
            continue
        result.append({
            k: str(row[i]).strip() if row[i] is not None else ""
            for i, k in enumerate(COLS)
        })
    return result

def load_local_codes(data_dir):
    codes = {}
    for fname in ("funds_shares.json","candidates.json","funds_master.json"):
        p = data_dir / fname
        if not p.exists():
            continue
        try:
            payload = json.loads(p.read_text(encoding="utf-8-sig"))
        except Exception:
            continue
        records = payload.get("records", []) if isinstance(payload,dict) else payload
        if not isinstance(records,list):
            continue
        for r in records:
            if not isinstance(r,dict):
                continue
            code = str(r.get("code") or r.get("fund_code") or r.get("FCODE") or "").strip()
            if re.fullmatch(r"\d{6}", code):
                name = r.get("name") or r.get("fund_name") or r.get("SHORTNAME") or ""
                codes.setdefault(code, name)
    return codes

def classify_limit(raw):
    val = str(raw).strip().replace(",", "")
    if not val:
        return "UNKNOWN"
    try:
        num = float(val)
    except ValueError:
        return "NON_NUMERIC"
    if num >= 1e10:
        return "POSSIBLE_UNLIMITED_SENTINEL"
    if num == 0:
        return "ZERO_NEEDS_REVIEW"
    return "NUMERIC_LIMIT"

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="data")
    ap.add_argument("--output", default="data")
    ap.add_argument("--retry", type=int, default=2)
    args = ap.parse_args()
    inp, out = Path(args.input), Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    local = load_local_codes(inp)

    error = None
    for attempt in range(args.retry + 1):
        try:
            text, size = fetch_text()
            rows = parse_rows(text)
            break
        except Exception as e:
            error = str(e)
            if attempt < args.retry:
                time.sleep(3 * (attempt + 1))
    else:
        report = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "source_url": URL, "success": False,
            "error": error, "local_codes": len(local)
        }
        (out / "eastmoney_purchase_data_test_v1_7_1.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print("测试失败:", error)
        sys.exit(1)

    indexed = {r["code"]: r for r in rows if r.get("code")}
    matched_codes = set(local) & set(indexed)
    missing = sorted(set(local) - set(indexed))
    status_counts, limit_counts = {}, {}
    for r in rows:
        s = r.get("purchase_status") or "EMPTY"
        status_counts[s] = status_counts.get(s, 0) + 1
        cat = classify_limit(r.get("daily_limit"))
        limit_counts[cat] = limit_counts.get(cat, 0) + 1

    matched = []
    for code in sorted(matched_codes):
        r = dict(indexed[code])
        r["local_name"] = local.get(code, "")
        r["limit_interpretation"] = classify_limit(r["daily_limit"])
        matched.append(r)

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_url": URL,
        "success": True,
        "response_bytes": size,
        "source_row_count": len(rows),
        "source_unique_code_count": len(indexed),
        "local_database_code_count": len(local),
        "matched_count": len(matched),
        "coverage_percent": round(100 * len(matched) / len(local), 2) if local else None,
        "missing_codes": missing,
        "duplicate_source_codes": len(rows) - len(indexed),
        "status_counts": status_counts,
        "limit_interpretation_counts": limit_counts,
        "matched_records": matched,
        "notes": [
            "保留原始限额，不直接生成购买建议。",
            "超大数字仅标记可能的无限额哨兵值，不自动确认。",
            "0值及非数字限额需要人工核验。",
            "该接口为非官方数据接口，字段和稳定性可能变化。"
        ]
    }

    json_path = out / "eastmoney_purchase_data_test_v1_7_1.json"
    csv_path = out / "eastmoney_purchase_data_test_v1_7_1.csv"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=COLS + ["local_name","limit_interpretation"])
        writer.writeheader()
        writer.writerows(matched)

    print("V1.7.1测试完成")
    print(f"来源数据：{len(rows)} 条 | 唯一代码：{len(indexed)}")
    print(f"本地基金：{len(local)} | 匹配：{len(matched)}")
    print(f"覆盖率：{report['coverage_percent']}%")
    print(f"缺失代码：{len(missing)} | 重复源记录：{report['duplicate_source_codes']}")
    print("申购状态分布:", status_counts)
    print("限额分类:", limit_counts)
    print("输出文件:", json_path, csv_path)

if __name__ == "__main__":
    main()
