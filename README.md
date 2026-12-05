# QDII 额度监控 · 今天能买吗

每天自动抓一次「纳斯达克 100 / 标普 500」相关 QDII 基金的申购状态和额度，生成一个手机能看的页面。

- **官方额度优先**：目前已接入南方基金官网，其余基金显示东方财富第三方额度，并明确标注来源。
- **自选**：页面点 ★ 加入自选，存浏览器本地，换设备可重新加。
- **每天一次**：GitHub Actions 每天北京时间 10:00 跑，结果写回仓库。

## 页面怎么看

| 显示 | 含义 |
|---|---|
| 限购 ¥200 | 当天单日累计可买 200 元（官方或第三方，看右侧来源） |
| 限大额（额度未公布） | 状态是限购，但数据源没给具体额度，需要看官方 App |
| 开放申购 | 没有限额 |
| 暂停申购 / 封闭期 / 认购期 | 今天买不了 |
| 右侧「官方 ¥200 / 第三方 ¥0」 | 两个渠道各自的额度，官方可信度更高 |

东方财富的限额字段里 **0 有两种含义**：开放申购时的 0 是「未设限额」，限大额时的 0 是「没公布额度」。本工具不会把 0 显示成「只能买 0 元」。真实例子：南方纳斯达克 100 I 类（021000），东财显示 0，官方是 200 元。

## 文件说明

```
index.html                      页面（GitHub Pages 根目录直接打开）
data/latest.json                每天生成的快照
data/latest.js                  同一份数据的 JS 版（file:// 打开也能用）
data/history.json               最近 120 天的变化记录
data/quota_eastmoney.json       东方财富原始结果
data/official_manual.json       手动录入的官方额度（可选，优先级最高）
collector/fetch_eastmoney.py    抓东方财富
collector/build.py              合并、判断可买性、生成快照
collector/official/             基金公司官方适配器
.github/workflows/daily.yml     每天 10:00 跑的定时任务
```

优先级：**手动录入 > 基金公司官方 > 东方财富第三方**。

## 启用步骤

1. 把上面这些文件传到仓库（保持目录结构）。
2. 仓库 **Settings → Pages** → Source 选 `Deploy from a branch`，分支 `main`，目录 `/ (root)`，保存。
3. **Actions → QDII 每日额度 → Run workflow** 手动跑一次，确认 `data/latest.json` 更新。
4. 手机打开 `https://1huangpei.github.io/qdii-fund-monitor/`，点 ★ 把常买的基金加进自选。

## 加一家基金公司官方额度

在 `collector/official/` 下新建一个适配器，实现 `fetch(codes)`，然后在 `collector/official/__init__.py` 里 import 一行即可。返回格式：

```python
{
  "016452": {
    "status": "LIMITED",      # OPEN / LIMITED / SUSPENDED / CLOSED / SUBSCRIPTION
    "limit": 10,              # 单日累计申购上限（元），未知填 None
    "note": "官网原文备注",
    "source": "南方基金",
    "source_url": "https://...",
    "fetched_at": "2026-12-05T03:00:00+00:00",
  }
}
```

接口挂掉时不影响其他公司：`build.py` 会把错误写进 `latest.json` 的 `errors` 字段，页面照常显示第三方数据。

## 手动补官方额度

在 `data/official_manual.json` 里按下面格式写，页面会优先显示，并标成「手动录入」：

```json
{
  "funds": {
    "021000": {"status": "LIMITED", "limit": 200, "updated_at": "2026-12-05T14:00:00+08:00"}
  }
}
```

## 已知边界

- 只覆盖场外 QDII 基金（可以定投的那种）。场内 ETF 的「买不到」通常是溢价，不是额度，不在本工具范围。
- 官方额度靠各基金公司官网页面，格式变动会导致某一家失败，页面会显示第三方值并标注。
- 数据每天更新一次，盘中额度变化不实时。定投前以官方 App 最终确认为准。
