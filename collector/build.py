#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""合并第三方与官方额度，生成前端要用的 data/latest.json。

优先级：手动录入 > 基金公司官方 > 东方财富第三方
判断“今天能不能买”以官方为准；官方没有数据时用第三方，并明确标成参考。
"""

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .fetch_eastmoney import fetch as fetch_eastmoney_source, extract_datas, normalize, is_pure_index, URL as EM_URL
from .official import all_adapters
from .fetch_etf import collect as collect_etf
from .official import announcements as ann_mod

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

COMPANIES = [
    "华泰柏瑞", "景顺长城", "国海富兰克林", "汇丰晋信", "中信保诚", "申万菱信",
    "前海开源", "创金合信", "红土创新", "恒生前海", "信达澳亚", "西部利得",
    "汇添富", "易方达", "天弘", "摩根", "大成", "建信", "华夏", "广发",
    "华安", "嘉实", "南方", "宝盈", "国泰", "华宝", "万家", "招商",
    "博时", "富国", "银华", "鹏华", "工银", "中欧", "兴全", "交银",
    "浦银", "中银", "平安", "光大", "民生", "国联安", "海富通", "金鹰",
    "新华", "中邮", "融通", "诺安", "诺德", "上投摩根", "泰达宏利",
    "华商", "宏利", "长信", "浙商", "东财", "德邦", "中加", "国投",
]

INDEX_LABEL = {"NASDAQ100": "纳斯达克100", "SP500": "标普500"}

# 名字里带这些的不是「纯」纳指100/标普500
NON_PURE = ("等权", "精选", "生物", "科技", "医药", "消费", "信息", "半导体",
            "红利", "增强", "价值", "成长", "低波", "金矿", "油气")


def is_pure_index(name):
    if not ("纳斯达克100" in name or "纳指100" in name or "标普500" in name):
        return False
    if "美元" in name or "美汇" in name or "美钞" in name:
        return False          # 不要美元份额
    return not any(w in name for w in NON_PURE)

STATUS_LABEL = {
    "OPEN": "开放申购",
    "LIMITED": "限大额",
    "SUSPENDED": "暂停申购",
    "CLOSED": "封闭期",
    "SUBSCRIPTION": "认购期",
    "EXCHANGE": "场内交易",
    "UNKNOWN": "未知",
}

BUYABLE = {"OPEN", "LIMITED"}
NOT_BUYABLE = {"SUSPENDED", "CLOSED", "SUBSCRIPTION", "EXCHANGE"}


def now_utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def trade_date():
    """按北京时间给出交易日期。"""
    return datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=8))).date().isoformat()


def company_of(name):
    for c in sorted(COMPANIES, key=len, reverse=True):
        if name.startswith(c):
            return c
    return ""


def share_of(name):
    n = name
    currency = ""
    if "美元" in n:
        currency = "美元"
    elif "港币" in n or "港元" in n:
        currency = "港币"
    m = re.search(r"(?:[（(][^）)]*[）)])?([A-Z])(?:人民币|美元|港币|港元)?$", n)
    share = m.group(1) if m else ""
    if not share:
        m2 = re.search(r"(?:人民币|美元|港币|港元)\s*([A-Z])?$", n)
        share = (m2.group(1) or "") if m2 else ""
    return f"{share}{('·' + currency) if currency else ''}".strip("·")


def load_json(path, default):
    try:
        return json.loads(path.read_text("utf-8"))
    except Exception:
        return default


def get_eastmoney():
    raw = fetch_eastmoney_source(EM_URL)
    rows = extract_datas(raw)
    found = {}
    for item in rows:
        if not isinstance(item, list) or len(item) < 13:
            continue
        name = str(item[1] or "").strip()
        if not is_pure_index(name):
            continue
        rec = normalize(item, {str(item[0]).strip(): {"fund_name": name}})
        if rec and rec["status"] != "EXCHANGE":   # 场内 ETF 单独在场内页
            found[rec["code"]] = rec
    (DATA / "quota_eastmoney.json").write_text(
        json.dumps(
            {"generated_at": now_utc(), "source": "eastmoney", "funds": found},
            ensure_ascii=False, indent=2,
        ) + "\n",
        "utf-8",
    )
    return found


def company_matches(fund_company, adapter_company):
    a = adapter_company.replace("基金", "")
    return fund_company in (a, a + "基金")


def get_official(codes, company_map=None):
    """跑所有已接入的基金公司适配器，只请求属于该公司的基金，并返回每家的状态。"""
    rows = {}
    errors = []
    sources = []
    company_map = company_map or {}
    for adapter in all_adapters():
        subset = {c for c in codes if company_matches(company_map.get(c, ""), adapter.company)}
        if not subset:
            continue
        item = {"company": adapter.company, "requested": len(subset), "matched": 0, "status": "ok", "error": None}
        try:
            if hasattr(adapter, "fetch_with_diagnostics"):
                result, per_fund = adapter.fetch_with_diagnostics(subset)
                stale = [d for d in per_fund.values() if d.get("status") == "stale_source"]
                if stale and not result:
                    item["status"] = "stale"
                    item["error"] = stale[0].get("error")
            else:
                result = adapter.fetch(subset) or {}
            rows.update(result)
            item["matched"] = len(result)
        except Exception as exc:
            item["status"] = "error"
            item["error"] = str(exc)[:200]
            errors.append(f"{adapter.company}: {exc}")
        sources.append(item)
    return rows, errors, sources


def decide(em, official, manual, ann=None):
    """返回 (status, limit, source, note, verified)。

    status：手动 > 基金公司接口 > 东财 > 公告（公告有渠道/份额范围，容易误判）
    limit ：手动 > 官方接口 > 公告 > 东财
    """
    if manual:
        return (
            manual.get("status", "UNKNOWN"),
            manual.get("limit"),
            "manual",
            f"手动录入 {manual.get('updated_at', '')[:16]}",
            True,
        )
    if official:
        limit = official.get("limit")
        note = official.get("note", "")
        if limit is None and ann and ann.get("resolved") is not None:
            limit = ann["resolved"]
            note = (note + f"；额度取自公告 {ann.get('date', '')}").strip("；")
        if limit is None and em and em.get("limit") is not None:
            limit = em["limit"]
            note = (note + f"；额度取东方财富 {em['limit']} 元").strip("；")
        if em and em.get("status") in ("SUSPENDED", "CLOSED"):
            # 东财当日数据显示已暂停，优先于较旧的公告
            return (em["status"], limit, "official", note, True)
        return (official["status"], limit, "official", note, True)
    if em:
        if ann and ann.get("resolved") is not None:
            note = f"额度取自公告 {ann.get('date', '')}；东财显示{em['status_label'] if 'status_label' in em else em['status']}"
            return (em["status"], ann["resolved"], "official", note, True)
        if em["status"] == "LIMITED" and em["limit"] is None:
            note = "第三方显示限大额，但没公布额度；以官方 App 为准"
        elif em["status"] == "OPEN":
            note = "第三方显示开放；以官方 App 为准"
        else:
            note = ""
        return em["status"], em["limit"], "thirdparty", note, False
    return "UNKNOWN", None, "none", "没有数据", False


MANUAL_CHANNELS = {}


def build_channels(em, official, manual, code, ann=None):
    """每个渠道一条：官方（自动）+ 东财（自动）+ 手动录入的渠道。"""
    rows = []
    if official:
        rows.append({
            "id": "official",
            "name": "官方直销（公告）" if official.get("source") == "基金公告" else official.get("source", "基金公司官方"),
            "kind": "official",
            "status": official["status"],
            "status_label": STATUS_LABEL.get(official["status"], official["status"]),
            "limit": official.get("limit"),
            "note": "官方直销",
        })
    elif manual:
        rows.append({
            "id": "official",
            "name": "官方（手动）",
            "kind": "manual",
            "status": manual.get("status", "UNKNOWN"),
            "status_label": STATUS_LABEL.get(manual.get("status", "UNKNOWN"), ""),
            "limit": manual.get("limit"),
            "note": manual.get("updated_at", "")[:16],
        })
    if em:
        rows.append({
            "id": "eastmoney",
            "name": "东方财富",
            "kind": "thirdparty",
            "status": em["status"],
            "status_label": STATUS_LABEL.get(em["status"], em["status"]),
            "limit": em["limit"],
            "note": "",
        })
    if ann:
        direct = ann.get("resolved") if ann.get("resolved") is not None else ann.get("direct")
        if direct is not None and not official and not manual:
            rows.append({"id": "ann-direct", "name": "官方直销（公告）", "kind": "official",
                         "status": "LIMITED", "status_label": "限大额", "limit": direct,
                         "note": ann.get("date", "")})
        if ann.get("agency") is not None:
            rows.append({"id": "ann-agency", "name": "代销（公告）", "kind": "thirdparty",
                         "status": "LIMITED", "status_label": "限大额", "limit": ann["agency"],
                         "note": ann.get("date", "")})
    for name, info in (MANUAL_CHANNELS.get(code) or {}).items():
        rows.append({
            "id": "manual:" + name,
            "name": name,
            "kind": "manual",
            "status": info.get("status", "LIMITED"),
            "status_label": info.get("status_label", "手动"),
            "limit": info.get("limit"),
            "note": str(info.get("updated_at", ""))[:16],
        })
    return rows


def main():
    em_map = get_eastmoney()
    if not em_map:
        raise SystemExit("东方财富没有返回任何基金")

    # 基金清单直接来自全市场结果；名字、指数分类都以行情源为准
    candidates = []
    for code, rec in em_map.items():
        name = rec["name"]
        idx = "SP500" if "标普500" in name else "NASDAQ100"
        candidates.append({"fund_code": code, "fund_name": name, "index_type": idx})
    codes = {c["fund_code"] for c in candidates}
    company_map = {c["fund_code"]: company_of(c["fund_name"]) for c in candidates}
    official_map, official_errors, official_sources = get_official(codes, company_map)

    # 官方公告解析：补额度金额、补渠道
    share_letters = {c["fund_code"]: (share_of(c["fund_name"])[:1] or "") for c in candidates}
    ann_mod.SHARE_MAP = dict(share_letters)
    try:
        ann_map = ann_mod.collect(codes)
    except Exception as exc:
        ann_map = {}
        official_errors.append(f"公告解析: {exc}")
    filled = sum(1 for a in ann_map.values() if a.get("resolved") is not None)
    official_sources.append({"company": "基金公告", "requested": len(codes), "matched": filled, "status": "ok", "error": None})
    manual_map = load_json(DATA / "official_manual.json", {}).get("funds", {})
    global MANUAL_CHANNELS
    MANUAL_CHANNELS = load_json(DATA / "channels_manual.json", {}).get("funds", {})

    prev = load_json(DATA / "latest.json", {})
    prev_by_code = {f["code"]: f for f in prev.get("funds", [])}

    funds = []
    changes = []
    for c in candidates:
        code = c["fund_code"]
        name = c["fund_name"]
        if not is_pure_index(name):
            continue
        em = em_map.get(code)
        official = official_map.get(code)
        manual = manual_map.get(code)

        status, limit, source, note, verified = decide(em, official, manual, ann_map.get(code))

        buyable = None
        if status in BUYABLE:
            buyable = True
        elif status in NOT_BUYABLE:
            buyable = False

        record = {
            "code": code,
            "name": name,
            "index": c.get("index_type", ""),
            "index_label": INDEX_LABEL.get(c.get("index_type", ""), ""),
            "company": company_of(name),
            "share": share_of(name),
            "status": status,
            "status_label": STATUS_LABEL.get(status, status),
            "buyable": buyable,
            "limit": limit,
            "limit_source": source,
            "verified": verified,
            "note": note,
            "thirdparty": None if not em else {
                "status": em["status"],
                "status_label": STATUS_LABEL.get(em["status"], em["status"]),
                "limit": em["limit"],
            },
            "channels": build_channels(em, official, manual, code, ann_map.get(code)),
            "official": None if not official else {
                "status": official["status"],
                "status_label": STATUS_LABEL.get(official["status"], official["status"]),
                "limit": official.get("limit"),
                "source": official.get("source", ""),
                "url": official.get("source_url", ""),
            },
            "nav": c.get("nav"),
            "nav_date": c.get("nav_date"),
        }
        funds.append(record)

        old = prev_by_code.get(code)
        if old:
            if old.get("status") != status:
                if status == "SUSPENDED":
                    kind = "暂停申购"
                elif status in BUYABLE and old.get("status") in NOT_BUYABLE:
                    kind = "恢复申购"
                else:
                    kind = f"状态变为{record['status_label']}"
                changes.append({"code": code, "name": name, "kind": kind,
                                "from": old.get("status_label"), "to": record["status_label"]})
            elif old.get("limit") != limit:
                try:
                    up = float(limit or 0) > float(old.get("limit") or 0)
                except ValueError:
                    up = True
                changes.append({"code": code, "name": name,
                                "kind": "额度上调" if up else "额度下调",
                                "from": old.get("limit"), "to": limit})

    funds.sort(key=lambda f: (f["index"], f["code"]))

    official_companies = sorted({f["official"]["source"] for f in funds if f.get("official")})
    summary = {
        "total": len(funds),
        "buyable": sum(1 for f in funds if f["buyable"] is True),
        "suspended": sum(1 for f in funds if f["status"] == "SUSPENDED"),
        "unknown": sum(1 for f in funds if f["buyable"] is None),
        "thirdparty_covered": sum(1 for f in funds if f["thirdparty"]),
        "official_covered": sum(
            1 for f in funds if f["official"] or f["limit_source"] in ("manual", "official")
        ),
        "official_companies": official_companies,
    }

    try:
        etf_payload = collect_etf()
    except Exception as exc:
        etf_payload = {"etfs": [], "error": str(exc)}

    etfs = etf_payload.get("etfs") or []
    summary["etf_total"] = len(etfs)
    summary["etf_with_premium"] = sum(1 for e in etfs if e.get("premium_pct") is not None)
    summary["etf_min_premium"] = min(
        (e["premium_pct"] for e in etfs if e.get("premium_pct") is not None), default=None
    )

    payload = {
        "generated_at": now_utc(),
        "trade_date": trade_date(),
        "summary": summary,
        "changes": changes,
        "errors": official_errors,
        "official_sources": official_sources,
        "funds": funds,
        "etfs": etfs,
        "etf_note": etf_payload.get("note", ""),
    }
    (DATA / "latest.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", "utf-8"
    )
    # 同时写一份 JS 版，页面直接用 file:// 打开也能显示数据
    (DATA / "latest.js").write_text(
        "window.QDII_DATA = " + json.dumps(payload, ensure_ascii=False) + ";\n", "utf-8"
    )

    history = load_json(DATA / "history.json", {"runs": []})
    history["runs"] = (history.get("runs", []) + [{
        "date": payload["trade_date"],
        "generated_at": payload["generated_at"],
        "changes": changes,
    }])[-120:]
    (DATA / "history.json").write_text(
        json.dumps(history, ensure_ascii=False, indent=2) + "\n", "utf-8"
    )

    (DATA / "quota_etf.json").write_text(
        json.dumps(etf_payload, ensure_ascii=False, indent=2) + "\n", "utf-8"
    )
    print(
        f"可买 {summary['buyable']} / 暂停 {summary['suspended']} / 未知 {summary['unknown']}，"
        f"场内 {summary['etf_total']} 只，"
        f"官方覆盖 {summary['official_covered']} 只（{', '.join(official_companies) or '无'}），"
        f"本次变化 {len(changes)} 条"
    )
    if official_errors:
        print("官方源错误:", official_errors)


if __name__ == "__main__":
    main()
