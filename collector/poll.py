import csv, json, os, re, sys, urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
LATEST = DATA / "latest.json"
EVENTS = DATA / "events.json"
CONFIG = ROOT / "sources.json"
TIMEOUT = 20

def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00","Z")

def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent":"QDII-Monitor/0.8 (+public-data polling)"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as response:
        body=response.read()
        content_type=response.headers.get("Content-Type","")
    return body, content_type

def walk_path(obj, path):
    if not path: return obj
    for key in path.split("."):
        if isinstance(obj, dict): obj=obj.get(key)
        else: return None
    return obj

def as_number(value):
    if value is None or value == "" or str(value).strip().lower() in {"null","none","--","n/a","未知"}: return None
    s=str(value).strip().replace(",","").replace("%","")
    try: return float(s)
    except (ValueError,TypeError): return None

def normalize_status(value):
    s=str(value or "").strip().lower()
    if any(x in s for x in ["暂停","关闭","suspend","closed","不开放"]): return "SUSPENDED"
    if any(x in s for x in ["开放","open","正常","可申购"]): return "OPEN"
    return "UNKNOWN"

def normalize_record(raw, source, mapping, collected_at):
    def get(field):
        key=mapping.get(field)
        return raw.get(key) if key else None
    code=str(get("fund_code") or "").strip()
    if code and code.isdigit(): code=code.zfill(6)
    quota=as_number(get("quota_yuan"))
    premium=as_number(get("premium_pct"))
    index=str(get("index") or "").upper().replace("-","")
    if "NASDAQ" in index or "纳指" in index: index="NASDAQ100"
    elif "SP500" in index or "S&P" in index or "标普" in index: index="SP500"
    else: index="UNKNOWN"
    market=str(get("market") or "").upper()
    if "场外" in market or market=="OTC": market="OTC"
    elif "场内" in market or market=="ETF": market="ETF"
    else: market="UNKNOWN"
    record={
      "fund_code":code,
      "fund_name":str(get("fund_name") or "").strip(),
      "index":index,
      "market":market,
      "share_class":str(get("share_class") or "").strip(),
      "channel":str(get("channel") or "").strip(),
      "quota_yuan":quota,
      "status":normalize_status(get("status")),
      "premium_pct":premium,
      "source_name":source["name"],
      "collected_at":collected_at,
      "source_url":source["url"]
    }
    errors=[]
    if not re.fullmatch(r"\d{6}",code): errors.append("invalid_fund_code")
    if not record["fund_name"]: errors.append("missing_fund_name")
    if record["index"]=="UNKNOWN": errors.append("unknown_index")
    if record["market"]=="UNKNOWN": errors.append("unknown_market")
    if record["status"]=="UNKNOWN": errors.append("unknown_status")
    if record["market"]=="OTC" and quota is None: errors.append("missing_quota")
    if record["market"]=="ETF" and premium is None: errors.append("missing_premium")
    record["validation_errors"]=errors
    return record

def load_records(source):
    body,ctype=fetch(source["url"])
    fmt=source.get("format","json").lower()
    if fmt=="csv":
        text=body.decode("utf-8-sig")
        raw_rows=list(csv.DictReader(text.splitlines()))
    else:
        payload=json.loads(body.decode("utf-8-sig"))
        raw_rows=walk_path(payload,source.get("records_path",""))
        if not isinstance(raw_rows,list): raise ValueError(f"{source['name']}: expected JSON list at records_path")
    timestamp=utc_now()
    mapping=source.get("mapping",{})
    return [normalize_record(row,source,mapping,timestamp) for row in raw_rows if isinstance(row,dict)]

def identity(r):
    # Identity is deliberately channel- and share-class-aware to avoid false merges.
    return "|".join([r.get("fund_code",""),r.get("share_class",""),r.get("channel",""),r.get("source_name","")])

def main():
    DATA.mkdir(parents=True,exist_ok=True)
    config=json.loads(CONFIG.read_text(encoding="utf-8"))
    old=json.loads(LATEST.read_text(encoding="utf-8")) if LATEST.exists() else {"records":[],"updated_at":None}
    old_map={identity(r):r for r in old.get("records",[])}
    records=[]; errors=[]
    for source in config.get("sources",[]):
        if not source.get("enabled"): continue
        try: records.extend(load_records(source))
        except Exception as e: errors.append({"source":source.get("name"),"error":str(e),"at":utc_now()})
    new_map={identity(r):r for r in records}
    events=[]
    for key,new in new_map.items():
        prev=old_map.get(key)
        if not prev: events.append({"type":"NEW_RECORD","identity":key,"record":new,"at":utc_now()}); continue
        for field in ("quota_yuan","status","premium_pct"):
            if prev.get(field)!=new.get(field):
                events.append({"type":"FIELD_CHANGE","identity":key,"field":field,"old":prev.get(field),"new":new.get(field),"at":utc_now()})
    for key,prev in old_map.items():
        if key not in new_map: events.append({"type":"SOURCE_MISSING","identity":key,"previous":prev,"at":utc_now()})
    history=json.loads(EVENTS.read_text(encoding="utf-8")) if EVENTS.exists() else []
    history.extend(events)
    # Cap event history at 20,000 entries.
    history=history[-20000:]
    latest={"updated_at":utc_now(),"records":records,"collector_errors":errors,"source_count":sum(1 for s in config.get("sources",[]) if s.get("enabled"))}
    LATEST.write_text(json.dumps(latest,ensure_ascii=False,indent=2),encoding="utf-8")
    EVENTS.write_text(json.dumps(history,ensure_ascii=False,indent=2),encoding="utf-8")
    print(f"records={len(records)} events_added={len(events)} source_errors={len(errors)}")
    if errors:
        print("Some sources failed; no assumption of buyability should be made from missing data.")

if __name__=="__main__": main()
