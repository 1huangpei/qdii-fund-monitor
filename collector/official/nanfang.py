#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""基金公司官方额度适配器。

每家一个适配器，返回结构统一：
    {code: {"status": str, "limit": int|None, "note": str}}
status 取值：OPEN / LIMITED / SUSPENDED / CLOSED / SUBSCRIPTION

新增一家公司时：
1. 在这个目录下新建 <company>.py，实现 fetch(wanted_codes) -> dict
2. 在 build.py 的 ADAPTERS 里注册
"""

import json
import re
import urllib.request
from datetime import datetime, timezone

from . import register


def now_utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class NanfangAdapter:
    """南方基金：官网“产品状态及限额”页的 JSON 接口。"""

    company = "南方基金"
    source_url = "https://www.nffund.com/new/transaction-guide/product-status-and-limits.html"
    api = "https://www.nffund.com/nfwebApi/customer/subscriptionAndRedemptionStatus"

    def _fetch_all(self):
        req = urllib.request.Request(
            self.api,
            data=b"",
            headers={
                "User-Agent": "Mozilla/5.0",
                "Content-Type": "application/json",
                "Referer": self.source_url,
                "Accept-Encoding": "gzip",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read()
            if resp.headers.get("Content-Encoding") == "gzip":
                import gzip

                raw = gzip.decompress(raw)
        obj = json.loads(raw.decode("utf-8", "replace"))
        if obj.get("code") != "ETS-5BP00000":
            raise RuntimeError(f"南方接口返回异常：{obj.get('message')}")
        return obj["data"]

    @staticmethod
    def _parse_limit(remark):
        for pattern in (
            r"限额[^0-9]{0,24}?([\d.]+)\s*(万)?\s*元",
            r"不超过\s*([\d.]+)\s*(万)?\s*元",
            r"超过\s*([\d.]+)\s*(万)?\s*元",
        ):
            m = re.search(pattern, remark)
            if not m:
                continue
            try:
                amount = float(m.group(1))
            except ValueError:
                continue
            if m.group(2):
                amount *= 10000
            return int(amount) if amount.is_integer() else amount
        return None

    def fetch(self, wanted_codes):
        data = self._fetch_all()
        fundlist = data.get("fundlist") or []
        rows = {}
        for f in fundlist:
            code = str(f.get("fundCode") or "").strip()
            if not code or code not in wanted_codes:
                continue
            name = f.get("fundName") or ""
            if not name or str(f.get("transactionState")) == "8":
                continue

            remark = (f.get("remark") or "").strip()
            sg = str(f.get("sgStatus"))

            if sg == "-1":
                status = "SUBSCRIPTION"
            elif sg == "0":
                status = "CLOSED"
            elif "暂停大额" in remark or "限制大额" in remark or "限额" in remark:
                status = "LIMITED"
            elif "暂停申购" in remark:
                status = "SUSPENDED"
            else:
                status = "OPEN"

            limit = self._parse_limit(remark) if status == "LIMITED" else None
            rows[code] = {
                "status": status,
                "limit": limit,
                "note": remark,
                "source": self.company,
                "source_url": self.source_url,
                "fetched_at": now_utc(),
            }
        return rows


register(NanfangAdapter)
