
import json
import re
import urllib.request
from datetime import datetime, timezone

URL = (
    "https://fund.eastmoney.com/Data/Fund_JJJZ_Data.aspx"
    "?t=8&page=1,50000&js=reData&sort=fcode,asc"
)

def now():
    return datetime.now(timezone.utc).isoformat()

def fetch():
    req = urllib.request.Request(
        URL,
        headers={
            "User-Agent": "Mozilla/5.0",
            "Referer": "https://fund.eastmoney.com/Fund_sgzt_bzdm.html"
        }
    )

    with urllib.request.urlopen(req, timeout=30) as resp:
        text = resp.read().decode("utf-8", errors="replace")

    # 返回内容是 JS 对象，不能直接 json.loads 整体解析
    start = text.find("datas:")
    if start == -1:
        raise RuntimeError("响应中未找到 datas 字段")

    start = text.find("[", start)
    end = text.find("],record:", start)

    if start == -1 or end == -1:
        raise RuntimeError("无法定位基金数据数组")

    rows_text = text[start:end + 1]
    rows = json.loads(rows_text)

    return rows, len(text)

def main():
    print("开始测试东方财富基金申购数据接口")
    print("请求地址:", URL)

    rows, response_size = fetch()

    print("测试时间:", now())
    print("HTTP数据读取成功")
    print("响应字符数:", response_size)
    print("基金记录总数:", len(rows))

    print("\n前5条数据样例:")
    for row in rows[:5]:
        print(json.dumps(row, ensure_ascii=False))

    # 找出名字中含有纳斯达克或标普关键词的候选基金
    keywords = ["纳斯达克", "NASDAQ", "标普500", "S&P500", "标准普尔500"]
    matched = []

    for row in rows:
        if len(row) < 13:
            continue

        name = str(row[1])
        if any(k.lower() in name.lower() for k in keywords):
            matched.append(row)

    print("\n关键词候选数量:", len(matched))
    print("候选基金样例:")

    for row in matched[:30]:
        print(
            "代码:", row[0],
            "| 名称:", row[1],
            "| 类型:", row[2],
            "| 申购状态:", row[5],
            "| 日累计限额:", row[9]
        )

    print("\n接口测试完成。当前仅打印结果，不写入正式数据文件。")

if __name__ == "__main__":
    main()
