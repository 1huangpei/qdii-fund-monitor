
import json
import re
import urllib.request
from datetime import datetime, timezone

URL = (
    "https://fund.eastmoney.com/Data/Fund_JJJZ_Data.aspx"
    "?t=8&page=1,50000&js=reData&sort=fcode,asc"
)

def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def fetch():
    req = urllib.request.Request(
        URL,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                          "AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
            "Referer": "https://fund.eastmoney.com/"
        }
    )

    with urllib.request.urlopen(req, timeout=30) as resp:
        body = resp.read()
        status_code = resp.status

    text = body.decode("utf-8", errors="replace")

    print("HTTP状态码:", status_code)
    print("响应字节数:", len(body))

    return text

def parse(text):
    # 兼容 datas:[...] 的 JS 格式
    match = re.search(r"datas\s*:\s*(\[[\s\S]*?\])\s*,\s*record\s*:", text)

    if not match:
        print("接口响应预览:")
        print(text[:500])
        raise RuntimeError("未找到基金数据数组 datas")

    rows_text = match.group(1)
    rows = json.loads(rows_text)

    return rows

def main():
    print("=" * 50)
    print("东方财富基金接口测试开始")
    print("测试时间:", now())
    print("=" * 50)

    text = fetch()
    rows = parse(text)

    print("\n接口解析成功！")
    print("基金记录总数:", len(rows))

    print("\n前5条记录:")
    for row in rows[:5]:
        print(json.dumps(row, ensure_ascii=False))

    keywords = [
        "纳斯达克",
        "NASDAQ",
        "标普500",
        "S&P500",
        "标准普尔500"
    ]

    matched = []

    for row in rows:
        if not isinstance(row, list) or len(row) < 2:
            continue

        name = str(row[1] or "")

        if any(k.lower() in name.lower() for k in keywords):
            matched.append(row)

    print("\n纳斯达克/标普候选数量:", len(matched))
    print("\n候选基金列表:")

    for row in matched[:50]:
        print(json.dumps(row, ensure_ascii=False))

    print("\n" + "=" * 50)
    print("测试完成")
    print("=" * 50)

if __name__ == "__main__":
    main()
