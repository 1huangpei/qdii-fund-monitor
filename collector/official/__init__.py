#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""基金公司官方适配器注册表。"""

ADAPTERS = []


def register(adapter_cls):
    ADAPTERS.append(adapter_cls)
    return adapter_cls


def all_adapters():
    # 导入即注册；新增公司时在这里加一行 import
    from . import nanfang, bosera, huaxia  # noqa: F401

    return [cls() for cls in ADAPTERS]
