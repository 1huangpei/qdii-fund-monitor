#!/usr/bin/env python3
"""QDII cleaner V1.4: conservative share, currency, market classification and product grouping."n"""
from __future__ import annotations
import json, re, sys
from pathlib import Path
from collections import Counter

VERSION = "1.4"
ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parent if ROOT.name == "collector" else ROOT
DATA_DIR = REPO_ROOT / "data"
INPUT = DATA_DIR / "candidates.json"

NASDAQ_EXCLUSIONS = ("生物科技", "生物技术", "BIOTECH", "科技", "精选", "小盘", "成长", "创新", "综合指数", "综合")
SP500_EXCLUSIONS = ("等权", "等权重", "EQUAL WEIGHT", "EQUAL-WEIGHT")
SHARE_CLASSES = set("ACDEHIT")


def records_from_json(obj):
    if isinstance(obj, list): return obj
    if isinstance(obj, dict):
        for k in ("candidates", "records", "data", "funds"):
            if isinstance(obj.get(k), list): return obj[k]
    raise ValueError("JSON中未找到基金记录数组")


def s(value): return "" if value is None else str(value).strip()


def detect_index(name):
    n = s(name).upper().replace("－", "-").replace("—", "-")
    if any(x.upper() in n for x in NASDAQ_EXCLUSIONS):
        if "纳斯达克" in n or "NASDAQ" in n: return "OTHER_NASDAQ", "名称包含非目标纳斯达克类别词"
    if any(x.upper() in n for x in SP500_EXCLUSIONS) or re.search(r"\bEW\b", n):
        if "标普500" in n or "S&P 500" in n or "SP500" in n: return "SP500_VARIANT", "名称包含标普500但为非传统版本"
    if re.search(r"纳斯达克\s*[-_ ]?\s*100|NASDAQ\s*[-_ ]?\s*100|NDX\s*100", n):
        return "NASDAQ100", "名称明确匹配纳斯达克100"
    if re.search(r"标普\s*500|S\s*&\s*P\s*500|S&P\s*500|SP\s*500", n):
        return "SP500", "名称明确匹配标普500"
    if "纳斯达克" in n or "NASDAQ" in n: return "OTHER_NASDAQ", "含纳斯达克关键词但非目标指数"
    return "OTHER", "未明确匹配目标指数"


CURRENCY_PATTERNS = [
    ("USD_CASH", r"美元现钞|美元现金|美钞"),
    ("USD_SPOT", r"美元现汇|美元汇|美汇"),
    (("CNY"), r"人民币|RMB"),
    ("USD", r"美元|USD"),
]

def detect_currency(name):
    n=s(name).upper()
    for label, pat in CURRENCY_PATTERNS:
        if re.search(pat, n, re.I): return label
    return "UNKNOWN"



def detect_share(name):
    n=s(name)
    # Currency suffixes may appear either after the share class or before it, e.g. A(美元现汇) or (人民币)C.
    n=re.sub(r"[（(]\s*(?:人民币|RMB|美元现汇|美元现钞|美元汇|美元|美汇|美钞|USD)\s*[）)]\s*$", "", n, flags=re.I)
    n=re.sub(r"(?:人民币|RMB|美元现汇|美元现钞|美元汇|美元|美汇|美钞|USD)\s*$", "", n, flags=re.I)
    patterns=[r"[）)]\s*([ACDEHIT])\s*$", r"(?<![A-Za-z])([ACDEHIT])\s*$"]
    for pat in patterns:
        m=re.search(pat,n,re.I)
        if m: return m.group(1).upper()
    return "UNKNOWN"


def detect_market(name, code):
    n=s(name).upper(); c=s(code)
    if "联接" in n or "联接基金" in n: return "OTC", "明确为ETF联接产品"
    # Strong evidence of listed ETF from code segment and name.
    if re.match(r"^(159|513|515|516|517|518|588)\d{3}$",c) and "ETF" in n:
        return "EXCHANGE", "代码和ETF名称均支持场内判断"
    # LOF codes / LOF text may have both OTC subscription and exchange trading.
    if c.startswith(("160", "161")) or "LOF" in n or "LOF" in n.replace("－","-"):
        return "DUAL", "LOF可能同时具有场外申购与场内交易，需核验渠道"
    # Names of QDII index funds without listed ETF evidence are treated as OTC candidates, not confirmed buyable.
    if any(k in n for k in ("指数", "发起", "QDII", "FOF")):
        return "OTC_CANDIDATE", "名称呈现基金申购产品特征，但渠道仍需官方核验"
    if "ETF" in n: return "UNKNOWN", "ETF名称缺少可靠场内/场外证据"
    return "UNKNOWN", "渠道无法仅凭名称确认"


def detect_strategy(name, index_type):
    n=s(name).upper()
    if "等权" in n or "EQUAL WEIGHT" in n: return "EQUAL_WEIGHT"
    if any(x in n for x in ("精选", "选股", "ACTIVE")): return "STOCK_SELECTION"
    if index_type in ("NASDAQ100", "SP500"): return "INDEX"
    return "UNKNOWN"


def normalize_status(raw):
    x=s(raw)
    if not x: return "UNKNOWN"
    if "场内交易" in x or "上市交易" in x: return "EXCHANGE_TRADING"
    if "封闭期" in x or "封闭" in x or "持有期" in x: return "CLOSED"
    if "暂停" in x or "停止申购" in x or "不开放" in x: return "SUSPENDED"
    if "限大额" in x or "限制申购" in x or "限额" in x or "限申购" in x: return "LIMITED"
    if "开放申购" in x or "正常申购" in x or x=="开放": return "OPEN"
    return "UNKNOWN"


def base_product_name(name):
    n=s(name)
    # Remove currency labels anywhere in the name so CNY/USD share variants group together.
    n=re.sub(r"人民币|RMB|美元现汇|美元现钞|美元汇|美元|美汇|美钞|USD", "", n, flags=re.I)
    n=re.sub(r"[（(]\s*[）)]", "", n)  # clean empty currency parentheses left behind
    # Remove trailing share class when it is not part of a Latin abbreviation (protect QDII).
    n=re.sub(r"(?<=[）)])\s*[ACDEHIT]\s*$", "", n, flags=re.I)
    n=re.sub(r"(?<![A-Za-z])([ACDEHIT])\s*$", "", n, flags=re.I)
    n=re.sub(r"\s+", "", n)
    return n


def clean_record(raw):
    code=s(raw.get("fund_code") or raw.get("code")); name=s(raw.get("fund_name") or raw.get("name"))
    idx, idx_reason=detect_index(name); share=detect_share(name); currency=detect_currency(name); market, market_reason=detect_market(name,code); strategy=detect_strategy(name,idx); status=normalize_status(raw.get("subscription_status"))
    reasons=[]
    if idx not in ("NASDAQ100","SP500"): reasons.append(idx_reason)
    if share=="UNKNOWN": reasons.append("份额类别未明确识别")
    if currency=="UNKNOWN": reasons.append("币种未明确识别")
    if market in ("UNKNOWN","DUAL","OTC_CANDIDATE"): reasons.append(market_reason)
    if status=="UNKNOWN": reasons.append("申购状态未知")
    if status in ("SUSPENDED","CLOSED"): reasons.append("暂停或封闭，购买前核验")
    return {
        "fund_code":code,"fund_name":name,"product_name":base_product_name(name),"fund_type":s(raw.get("fund_type")),
        "index_type":idx,"index_reason":idx_reason,"share_class":share,"currency":currency,
        "market_type":market,"market_reason":market_reason,"strategy":strategy,
        "subscription_status":status,"raw_subscription_status":s(raw.get("subscription_status")),
        "redemption_status":s(raw.get("redemption_status")),"nav":raw.get("nav"),"nav_date":s(raw.get("nav_date")),
        "min_purchase_amount_raw":raw.get("min_purchase_amount_raw"),"raw_limit_field":raw.get("raw_limit_field"),
        "raw_field_10":raw.get("raw_field_10"),"raw_field_11":raw.get("raw_field_11"),"raw_purchase_fee":raw.get("purchase_fee_raw"),
        "review_reasons":reasons,"needs_review":bool(reasons) or status in ("SUSPENDED","CLOSED","UNKNOWN") or idx not in ("NASDAQ100","SP500") or market in ("UNKNOWN","DUAL","OTC_CANDIDATE"),
        "raw_row":raw
    }


def product_key(rec):
    if rec["index_type"] not in ("NASDAQ100","SP500") or rec["strategy"]!="INDEX": return None
    if rec["market_type"] not in ("OTC","OTC_CANDIDATE","DUAL","EXCHANGE"): return None
    return f"{rec['index_type']}|{base_product_name(rec['fund_name'])}|{rec['market_type']}|{rec['strategy']}"


def run(input_path=INPUT,out_dir=DATA_DIR):
    data=json.loads(Path(input_path).read_text(encoding="utf-8")); raws=records_from_json(data); clean=[clean_record(x) for x in raws]
    master={}
    for r in clean:
        key=product_key(r)
        if not key: continue
        m=master.setdefault(key,{"product_key":key,"product_name":r["product_name"],"index_type":r["index_type"],"market_type":r["market_type"],"strategy":r["strategy"],"share_codes":[],"share_classes":[],"currencies":[],"subscription_statuses":[],"needs_review":False,"review_reasons":[]})
        m["share_codes"].append(r["fund_code"])
        for field,val in (("share_classes",r["share_class"]),("currencies",r["currency"]),("subscription_statuses",r["subscription_status"])):
            if val not in m[field]:m[field].append(val)
        m["needs_review"] |= r["needs_review"]
        for reason in r["review_reasons"]:
            if reason not in m["review_reasons"]:m["review_reasons"].append(reason)
    review=[r for r in clean if r["needs_review"]]
    out=Path(out_dir);out.mkdir(parents=True,exist_ok=True)
    common={"generated_at":data.get("generated_at"),"source":data.get("source","unknown"),"version":VERSION}
    output={"funds_shares.json":{**common,"description":"V1.4份额明细","count":len(clean),"records":clean},"funds_master.json":{**common,"description":"V1.4产品归组表","count":len(master),"records":list(master.values())},"funds_review.json":{**common,"description":"V1.4审核列表","count":len(review),"records":review}}
    for fn,obj in output.items():(out/fn).write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding="utf-8")
    assert len(clean)==len(raws)
    assert len(set(r["fund_code"] for r in clean))==len(clean)
    assert all(r["raw_row"] for r in clean)
    print(f"V{VERSION}: input={len(raws)} cleaned={len(clean)} masters={len(master)} review={len(review)}")
    for field in ("index_type","share_class","currency","market_type","subscription_status"):
        print(field,dict(Counter(r[field] for r in clean)))
    return clean, list(master.values()), review


if __name__=="__main__":
    input_path=sys.argv[1] if len(sys.argv)>1 else str(INPUT)
    out_dir=sys.argv[2] if len(sys.argv)>2 else str(DATA_DIR)
    run(input_path,out_dir)
