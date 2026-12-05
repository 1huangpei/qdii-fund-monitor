#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""博时基金官方适配器：只拿「申购状态」，拿不到额度金额。

博时官网基金详情页是服务端渲染的，状态直接写在页面里：
    博时标普500ETF联接A（人民币） 050025 暂停申购 ...
额度金额只出现在公告 PDF 和 App 里，网页端没有，所以 limit 固定为 None。
"""

import re
import time
import urllib.request
from datetime import datetime, timezone

from . import register


def now_utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class BoseraAdapter:
    company = "博时"
    url_tpl = "https://www.bosera.com/fund/{}.html"
    source_url = "https://www.bosera.com/"

    WORDS = [
        ("暂停大额", "LIMITED"),
        ("限大额", "LIMITED"),
        ("暂停申购", "SUSPENDED"),
        ("开放申购", "OPEN"),
        ("封闭期", "CLOSED"),
    ]

    @staticmethod
    def _text(html):
        t = re.sub(r"<script.*?</script>", "", html, flags=re.S)
        t = re.sub(r"<style.*?</style>", "", t, flags=re.S)
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", t))

    def fetch(self, codes):
        rows = {}
        for code in sorted(codes):
            try:
                req = urllib.request.Request(
                    self.url_tpl.format(code),
                    headers={
                        "User-Agent": "Mozilla/5.0 (Linux; Android 12) AppleWebKit/537.36 Chrome/120 Mobile",
                        "Accept-Encoding": "gzip",
                    },
                )
                resp = urllib.request.urlopen(req, timeout=20)
                raw = resp.read()
                if raw[:2] == b"\x1f\x8b":
                    import gzip
                    raw = gzip.decompress(raw)
                text = self._text(raw.decode("utf-8", "replace"))
            except Exception:
                continue

            status, word = None, ""
            for w, st in self.WORDS:
                if w in text:
                    status, word = st, w
                    break
            if not status:
                continue

            rows[code] = {
                "status": status,
                "limit": None,          # 官网不公布额度金额
                "note": f"博时官网详情页：{word}",
                "source": self.company,
                "source_url": self.url_tpl.format(code),
                "fetched_at": now_utc(),
            }
            time.sleep(0.3)
        return rows


register(BoseraAdapter)
