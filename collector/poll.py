
import csv
import json
import math
import re
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
LATEST = DATA / "latest.json"
EVENTS = DATA / "events.json"
CONFIG = ROOT / "sources.json"
TIMEOUT = 20
MAX_EVENTS = 20000


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def fetch(url):
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "QDII-Monitor/0.9"}
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT) as response:
        return response.read(), response.headers.get("Content-Type", "")


def walk_path(obj, path):
    if not path:
        return obj
    for key in path.split("."):
        if isinstance(obj, dict):
            obj = obj.get(key)
        else:
            return None
    return obj


def as_number(value):
    if value is None:
        return None

    s = str(value).strip()
    if s.lower() in {"", "null", "none", "--", "n/a", "未知"}:
        return None

    s = s.replace(",", "").replace("%", "").strip()

    try:
        n = float(s)
        return n if math.isfinite(n) else None
    except (ValueError, TypeError):
        return None


def normalize_status(value):
    s = str(value or "").strip().lower()

    # 暂停类优先判断，防止被误判为开放
    suspended_words = [
        "暂停", "停止", "关闭", "不开放", "暂不开放",
        "暂停申购", "暂停购买", "suspend", "closed"
    ]
    if any(word in s for word in suspended_words):
        return "SUSPENDED"

    open_words = [
        "开放申购", "开放购买", "可申购", "可购买",
        "正常开放", "开放", "正常", "open"
    ]
    if any(word in s for word in open_words):
        return "OPEN"

    return "UNKNOWN"


def normalize_index(value):
    s = str(value or "").upper().replace("-", "").replace("_", "")

    if "NASDAQ" in s or "纳斯达克" in s or "纳指" in s:
        return "NASDAQ100"

    if "SP500" in s or "S&P500" in s or "标普500" in s or "标普" in s:
        return "SP500"

    return "UNKNOWN"


def normalize_market(value):
    s = str(value or "").upper().strip()

    if "场外" in s or s == "OTC":
        return "OTC"

    if "场内" in s or "ETF" in s:
        return "ETF"

    return "UNKNOWN"


def normalize_record(raw, source, mapping, collected_at):
    def get(field):
        key = mapping.get(field)
        return raw.get(key) if key else None

    code = str(get("fund_code") or "").strip()
    if code.isdigit():
        code = code.zfill(6)

    quota = as_number(get("quota_yuan"))
    premium = as_number(get("premium_pct"))

    market = normalize_market(get("market"))
    index = normalize_index(get("index"))
    status = normalize_status(get("status"))

    record = {
        "fund_code": code,
        "fund_name": str(get("fund_name") or "").strip(),
        "index": index,
        "market": market,
        "share_class": str(get("share_class") or "").strip(),
        "channel": str(get("channel") or "").strip(),
        "quota_yuan": quota,
        "status": status,
        "premium_pct": premium,
        "source_name": source.get("name", ""),
        "collected_at": collected_at,
        "source_url": source.get("url", ""),
    }

    errors = []

    if not re.fullmatch(r"\d{6}", code):
        errors.append("invalid_fund_code")

    if not record["fund_name"]:
        errors.append("missing_fund_name")

    if index == "UNKNOWN":
        errors.append("unknown_index")

    if market == "UNKNOWN":
        errors.append("unknown_market")

    if status == "UNKNOWN":
        errors.append("unknown_status")

    if quota is not None and quota < 0:
        errors.append("negative_quota")

    if market == "OTC" and quota is None:
        errors.append("missing_quota")

    if market == "ETF" and premium is None:
        errors.append("missing_premium")

    if premium is not None and abs(premium) > 100:
        errors.append("premium_out_of_range")

    record["validation_errors"] = errors
    record["data_valid"] = len(errors) == 0

    return record


def load_records(source):
    body, content_type = fetch(source["url"])
    fmt = source.get("format", "json").lower()

    if fmt == "csv":
        text = body.decode("utf-8-sig")
        raw_rows = list(csv.DictReader(text.splitlines()))
    else:
        payload = json.loads(body.decode("utf-8-sig"))
        raw_rows = walk_path(payload, source.get("records_path", ""))

        if not isinstance(raw_rows, list):
            raise ValueError(
                f"{source.get('name')}: records_path does not point to a list"
            )

    timestamp = utc_now()
    mapping = source.get("mapping", {})

    records = [
        normalize_record(row, source, mapping, timestamp)
        for row in raw_rows
        if isinstance(row, dict)
    ]

    # 同一个数据源内部，基金代码+份额+渠道去重
    unique = {}
    duplicates = 0

    for record in records:
        key = (
            record["fund_code"],
            record["share_class"],
            record["channel"],
        )

        if key in unique:
            duplicates += 1

        unique[key] = record

    return list(unique.values()), duplicates


def identity(record):
    # 不同来源仍然独立保留，暂不贸然合并
    return "|".join([
        record.get("fund_code", ""),
        record.get("share_class", ""),
        record.get("channel", ""),
        record.get("source_name", ""),
    ])


def safe_read_json(path, default):
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        pass
    return default


def main():
    DATA.mkdir(parents=True, exist_ok=True)

    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    old = safe_read_json(LATEST, {"records": [], "updated_at": None})
    old_map = {
        identity(r): r
        for r in old.get("records", [])
        if isinstance(r, dict)
    }

    records = []
    errors = []
    duplicates_removed = 0
    enabled_sources = [
        s for s in config.get("sources", [])
        if s.get("enabled")
    ]

    successful_sources = 0

    for source in enabled_sources:
        try:
            loaded, duplicates = load_records(source)
            records.extend(loaded)
            duplicates_removed += duplicates
            successful_sources += 1
        except Exception as e:
            errors.append({
                "source": source.get("name"),
                "error": str(e),
                "at": utc_now()
            })

    new_map = {identity(r): r for r in records}
    events = []

    for key, new in new_map.items():
        prev = old_map.get(key)

        if not prev:
            events.append({
                "type": "NEW_RECORD",
                "identity": key,
                "record": new,
                "at": utc_now()
            })
            continue

        for field in ("quota_yuan", "status", "premium_pct"):
            if prev.get(field) != new.get(field):
                events.append({
                    "type": "FIELD_CHANGE",
                    "identity": key,
                    "field": field,
                    "old": prev.get(field),
                    "new": new.get(field),
                    "at": utc_now()
                })

    # 如果有来源采集失败，暂不判断旧记录消失，
    # 避免部分数据源故障造成大规模误报。
    if not errors:
        for key, prev in old_map.items():
            if key not in new_map:
                events.append({
                    "type": "SOURCE_MISSING",
                    "identity": key,
                    "previous": prev,
                    "at": utc_now()
                })

    history = safe_read_json(EVENTS, [])
    history.extend(events)
    history = history[-MAX_EVENTS:]

    latest = {
        "updated_at": utc_now(),
        "records": records,
        "collector_errors": errors,
        "enabled_source_count": len(enabled_sources),
        "successful_source_count": successful_sources,
        "duplicates_removed": duplicates_removed,
    }

    LATEST.write_text(
        json.dumps(latest, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )

    EVENTS.write_text(
        json.dumps(history, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )

    print(
        f"records={len(records)} "
        f"events_added={len(events)} "
        f"source_errors={len(errors)} "
        f"duplicates_removed={duplicates_removed}"
    )

    if errors:
        print("WARNING: Data source errors occurred.")
        print("Missing data must not be interpreted as buyable.")


if __name__ == "__main__":
    main()
