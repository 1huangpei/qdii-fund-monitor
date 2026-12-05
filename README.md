# QDII 额度监控 · 今天能买吗

每天自动抓一次「纳斯达克 100 / 标普 500」相关产品，分成**场外申购**和**场内 ETF** 两类，生成一个手机能看的页面。

- **场外优先**：基金公司官方额度 > 东方财富第三方额度，来源在卡片右侧标清。
- **场内只作替补**：按「现价 ÷ 最新净值 − 1」算溢价，超过你设的上限直接标「禁止买入」。
- **自选**：页面点 ★ 加进自选，存在浏览器本地。
- **每天一次**：GitHub Actions 每天北京时间 10:00 跑，结果写回仓库。

## 页面怎么看

场外：

| 显示 | 含义 |
|---|---|
| 限购 ¥200 | 当天单日累计可买 200 元（官方或第三方，看右侧来源） |
| 限大额（未公布） | 限购但数据源没给额度，看官方 App |
| 开放申购 | 没有限额 |
| 暂停申购 / 封闭期 / 认购期 | 今天买不了 |

场内：

| 显示 | 含义 |
|---|---|
| 溢价 +15.9% | 现价比最新净值贵 15.9% |
| 超过上限，禁止买入 | 溢价大于你选的阈值（默认 3%） |
| 可作替补 | 溢价在阈值内，场外买不到时可以考虑 |

东方财富的限额字段里 **0 有两种含义**：开放申购时的 0 是「未设限额」，限大额时的 0 是「没公布额度」。本工具不会把 0 显示成「只能买 0 元」。例子：南方纳指 100 I 类（021000），东财显示 0，官方是 200 元。

## 数据口径

- 场外状态/额度：东方财富 `Fund_JJJZ_Data.aspx`（全市场约 30000 条，筛出 117 只）。
- 场外官方额度：南方基金（额度+状态）、博时基金（只有状态，官网不公布额度）。
- 场内价格：新浪行情 `hq.sinajs.cn` 批量；净值：东方财富 F10 `api.fund.eastmoney.com/f10/lsjz`。
- 场内溢价是相对**最新公布净值**（通常 T-1），不是交易所实时 IOPV，偏保守；远端市场大涨时可能高估溢价。

## 文件说明

```
index.html                      页面
data/latest.json                每天生成的快照（场外 funds + 场内 etfs）
data/latest.js                  同一份数据的 JS 版（file:// 也能打开）
data/history.json               最近 120 天变化
data/quota_eastmoney.json       场外第三方原始结果
data/quota_etf.json             场内溢价原始结果
data/official_manual.json       手动录入的官方额度（可选，优先级最高）
collector/fetch_eastmoney.py    抓场外第三方
collector/fetch_etf.py          抓场内价格与净值
collector/build.py              合并、判断可买性、生成快照
collector/official/             基金公司官方适配器
.github/workflows/daily.yml     每天 10:00 的定时任务
```

优先级：**手动录入 > 基金公司官方 > 东方财富第三方**。

## 官方额度的现状

| 公司 | 能自动拿到的 |
|---|---|
| 南方 | 状态 + 额度金额 |
| 博时 | 只有状态（官网详情页） |
| 天弘 | 官网有阿里云 WAF，抓不到 |
| 广发/华夏/汇添富/招商/国泰/华宝/易方达 | 网页端没有额度数字，多数也没有状态 |

所以额度金额目前主要靠两种来源：南方自动、其余「页面录入官方额度」手动。录入的值存在浏览器本地，底部可导出 `channels_manual.json`，并入 `data/channels_manual.json` 后每天自动带出。

## 加一家基金公司官方额度

在 `collector/official/` 下新建适配器，实现 `fetch(codes)`，在 `collector/official/__init__.py` 里 import 一行：

```python
{
  "016452": {
    "status": "LIMITED",   # OPEN / LIMITED / SUSPENDED / CLOSED / SUBSCRIPTION
    "limit": 10,
    "note": "官网原文备注",
    "source": "南方基金",
    "source_url": "https://...",
    "fetched_at": "2026-12-05T03:00:00+00:00",
  }
}
```

一家挂掉不影响其他家，错误会写进 `latest.json` 的 `errors` 字段。

## 加场内 ETF

`collector/fetch_etf.py` 里的 `SEED` 列表手写常见品种，`discover()` 会用东方财富搜索接口补充新上市的，两边合并去重。新发现的代码会出现在 `data/quota_etf.json`。

## 手动补官方额度

`data/official_manual.json`：

```json
{"funds": {"021000": {"status": "LIMITED", "limit": 200, "updated_at": "2026-12-05T14:00:00+08:00"}}}
```

## 已知边界

- 场外只覆盖能从东方财富拿到申购状态的 QDII 基金；极端新发的可能漏，可在 `data/candidates.json` 里补。
- 场内溢价用 T-1 净值，遇到美股大涨会显得偏高，宁严勿松。
- 数据每天一次，盘中变化不实时，下单前以官方 App 为准。
