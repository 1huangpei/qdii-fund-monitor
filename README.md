# QDII V0.8 Cloud Monitor Starter

This is a **cloud polling scaffold**, not a finished production data feed. It runs on GitHub Actions, fetches only configured public JSON/CSV endpoints, normalizes records, detects changes, and writes `data/latest.json` and `data/events.json`.

## What's included
- scheduled + manual workflow
- JSON and CSV collector adapters
- field normalization and validation
- stale/unknown data treated as non-buyable by consumers
- quota/status event detection
- publishable static JSON output for a front-end

## Setup
1. Create a GitHub repository and upload these files.
2. Ensure the repository's default branch contains `.github/workflows/qdii-monitor.yml`.
3. Edit `sources.json` and configure verified public endpoints.
4. Open **Actions** → **QDII monitor** → **Run workflow** for a test run.
5. After checking outputs, scheduled polling runs daily at 03:17 UTC (11:17 China time). Schedule can be edited in the workflow.
6. Enable GitHub Pages if you want to publish `data/latest.json` for the front end. Consider repository privacy and data exposure before publishing.

## Source config
Each source needs a name, format (`json` or `csv`), URL, enabled flag, and mapping from source columns/keys to normalized fields. **No sources are enabled by default** because endpoint reliability, permissions, and terms need verification first.

Normalized record fields:
- `fund_code` (string, preserve leading zeroes)
- `fund_name`
- `index` (`NASDAQ100` or `SP500`)
- `market` (`OTC` or `ETF`)
- `share_class`
- `channel`
- `quota_yuan` (number or null)
- `status` (`OPEN`, `SUSPENDED`, `UNKNOWN`)
- `premium_pct` (number or null, ETFs only)
- `source_name`
- `collected_at` (UTC ISO timestamp)
- `source_url`

For sources that provide a nested JSON array, set `records_path` (simple dot-separated path, supports `data.items`). Mapping values are field names. CSV mapping refers to column headers.

## Important safety policy
- If quota is missing, status is unknown, source timestamp is stale, or validation/conflict is present, the front end should **not** show "buyable".
- Quotas from different channels or share classes are not summed unless official documentation confirms they are independent.
- ETF premiums use a user-configurable rejection threshold (default 2%). Missing premium data blocks candidate status.
- This scaffold only polls explicit URLs; it does not bypass anti-bot controls, logins, CAPTCHAs, or paywalls.
