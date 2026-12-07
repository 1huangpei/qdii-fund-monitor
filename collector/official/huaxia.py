#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""华夏基金官方开放状态表适配器。

官方页面： https://www.chinaamc.com/ProductForWeb/getCalendar
该页面按份额代码列出申购状态与限制说明。页面更新时间必须在 3 天内，
否则只记录 stale_source 诊断，不把旧数据用于主状态判断。
"""

import re
import urllib.request
from datetime import datetime, date, timezone
from html.parser import HTMLParser

from . import register


SOURCE_URL = "https://www.chinaamc.com/ProductForWeb/getCalendar"
MAX_AGE_DAYS = 3


def now_utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class _TableParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.row = None
        self.cell = None
        self.in_cell = False

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag == "tr":
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []
            self.in_cell = True

    def handle_data(self, data):
        if self.in_cell and self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in ("td", "th") and self.in_cell:
            value = re.sub(r"\s+", " ", "".join(self.cell or [])).strip()
            self.row.append(value)
            self.cell = None
            self.in_cell = False
        elif tag == "tr" and self.row is not None:
            if self.row:
                self.rows.append(self.row)
            self.row = None


class HuaxiaAdapter:
    company = "华夏"
    source_url = SOURCE_URL

    @staticmethod
    def _fetch():
        req = urllib.request.Request(
            SOURCE_URL,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Referer": "https://www.chinaamc.com/",
            },
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
            charset = "utf-8"
            content_type = resp.headers.get("Content-Type", "")
            m = re.search(r"charset=([\w-]+)", content_type, re.I)
            if m:
                charset = m.group(1)
        return raw.decode(charset, "replace")

    @staticmethod
    def _date(html):
        text = re.sub(r"<[^>]+>", " ", html)
        text = re.sub(r"\s+", " ", text)
        m = re.search(r"更新日期\s*[:：]?\s*(20\d{2}-\d{2}-\d{2})", text)
        if not m:
            return None
        try:
            return date.fromisoformat(m.group(1))
        except ValueError:
            return None

    @staticmethod
    def _limit(note):
        if not note or note.strip() in ("-", "—"):
            return None
        patterns = [
            r"累计\s*([\d,]+(?:\.\d+)?)\s*万元",
            r"累计\s*([\d,]+(?:\.\d+)?)\s*万\s*人民币",
            r"累计\s*([\d,]+(?:\.\d+)?)\s*元",
            r"累计\s*([\d,]+(?:\.\d+)?)\s*美元",
            r"仅接受单日单账户累计\s*([\d,]+(?:\.\d+)?)\s*万元",
            r"仅接受单日单账户累计\s*([\d,]+(?:\.\d+)?)\s*元",
        ]
        for pattern in patterns:
            m = re.search(pattern, note)
            if m:
                amount = float(m.group(1).replace(",", ""))
                if "万元" in m.group(0):
                    amount *= 10000
                return int(amount) if amount.is_integer() else amount
        return None

    @staticmethod
    def _status(raw):
        raw = (raw or "").strip()
        if raw in ("开放", "开放申购"):
            return "OPEN"
        if "开放-有限制" in raw or "限大额" in raw:
            return "LIMITED"
        if "暂停" in raw or "未开放" in raw:
            return "SUSPENDED"
        if "封闭期" in raw or "封闭" in raw:
            return "CLOSED"
        return "UNKNOWN"

    def fetch_with_diagnostics(self, wanted_codes):
        wanted = {str(c) for c in wanted_codes}
        html = self._fetch()
        updated = self._date(html)
        today = datetime.now(timezone.utc).date()
        rows = {}
        diagnostics = {}

        if updated is None:
            return rows, {c: {"status": "source_date_missing", "error": "官方页面未识别到更新日期"} for c in wanted}

        age = (today - updated).days
        if age < 0 or age > MAX_AGE_DAYS:
            msg = f"官方页面更新日期为 {updated.isoformat()}，距今 {age} 天；超过 {MAX_AGE_DAYS} 天，未用于当前状态判断"
            return rows, {c: {"status": "stale_source", "error": msg, "source_date": updated.isoformat()} for c in wanted}

        parser = _TableParser()
        parser.feed(html)
        found = set()
        for cells in parser.rows:
            if len(cells) < 8:
                continue
            code = cells[0].strip()
            if code not in wanted:
                continue
            found.add(code)
            name, raw_status, note = cells[1], cells[2], cells[7]
            status = self._status(raw_status)
            if status == "UNKNOWN":
                diagnostics[code] = {"status": "status_not_recognized", "error": f"无法识别官方申购状态：{raw_status}", "source_date": updated.isoformat()}
                continue
            rows[code] = {
                "status": status,
                "limit": self._limit(note) if status == "LIMITED" else None,
                "note": note,
                "source": "华夏基金",
                "source_url": SOURCE_URL,
                "source_date": updated.isoformat(),
                "fetched_at": now_utc(),
                "official_name": name,
                "channel_scope": "华夏基金官网公布的适用范围；具体销售渠道以备注为准",
            }
            diagnostics[code] = {"status": "success", "error": None, "source_date": updated.isoformat()}

        for code in wanted - found:
            diagnostics[code] = {"status": "not_found", "error": "华夏官方开放状态表未返回该份额代码", "source_date": updated.isoformat()}
        return rows, diagnostics

    def fetch(self, wanted_codes):
        rows, _ = self.fetch_with_diagnostics(wanted_codes)
        return rows


register(HuaxiaAdapter)
