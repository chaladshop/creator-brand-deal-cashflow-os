# creator-brand-deal-cashflow-os (`brandcash`)

[![creator-brand-deal-cashflow-os 33s narrated HD demo](https://www.chaladshop.store/demos/media/demo-creator-brand-deal-cashflow-os.gif)](https://www.chaladshop.store/demos/media/demo-creator-brand-deal-cashflow-os.mp4)

> **[Watch the 33s Narrated 1280×720 HD Demo (MP4 with Audio) ↗](https://www.chaladshop.store/demos/media/demo-creator-brand-deal-cashflow-os.mp4)** · **[Cover Overview ↗](https://www.chaladshop.store/demos/media/cover-creator-brand-deal-cashflow-os.png)** · **[Storefront](https://www.chaladshop.store)**

**Open-Core Brand Deal Cashflow, Invoice Late-Fee Calculator & Usage-Rights Expiration CLI for YouTube, TikTok & UGC Creators** — plus the **$39 Pro Creator Finance OS Pack** (5-sheet Excel/Google Sheets workbook with live formulas, Notion-ready import pack, `n8n` automated deadline reminders, and 5 escalation/renewal email templates).

- **Zero runtime dependencies** (Python `>= 3.11` standard library only, exact `Decimal` USD accounting)
- **MIT Open-Core CLI (`brandcash`)** — audit CSV or JSON sponsorship/UGC/affiliate ledgers locally in milliseconds
- **Automated Late-Fee Engine** — supports `flat`, `simple_monthly` (prorated), `compound_monthly`, and `daily_simple` contractual clauses with configurable grace periods and caps
- **Usage-Rights & Paid-Ads Whitelisting Radar** — flags `EXPIRED`, `<=7d`, and `<=30d` rights windows and estimates 90-day extension revenue
- **90-Day Cashflow Forecast & Tax Reserve** — buckets receivables into Overdue, D0–D30, D31–D60, and D61–D90 with configurable quarterly tax set-aside

---

## Quick Start (Open-Core CLI — Free / MIT)

```bash
git clone https://github.com/chaladshop/creator-brand-deal-cashflow-os.git
cd creator-brand-deal-cashflow-os
pip install -e .
```

Or run directly with zero install:

```bash
PYTHONPATH=src python3 -m brandcash audit examples/sample_brand_deals.csv --as-of 2026-12-26
```

### Example Output

```text
BRANDCASH CREATOR FINANCE AUDIT  |  As-Of: 2026-12-26  |  Deals: 20
============================================================================================
  Collected Cash        :     $45,525.00   |  Tax Reserve (25%) :   $11,381.25
  Outstanding Invoices  :     $53,130.00   |  Net Take-Home    :   $34,143.75
  Overdue ( 4 deals)    :     $20,105.00   |  Accrued Late Fees:    $1,443.56
  Rights Alerts         : 3 EXPIRED / 2 <=7D / 4 <=30D  |  Renewal Pipeline: $18,120.00
--------------------------------------------------------------------------------------------
90-DAY CASHFLOW FORECAST
  Window                           Deals       Invoices    Late Fees       Expected
  Overdue (Collect Now)                4     $20,105.00    $1,443.56     $21,548.56
  Next 30 Days (D0-D30)                3     $20,475.00        $0.00     $20,475.00
  Days 31-60 (D31-D60)                 2      $7,150.00        $0.00      $7,150.00
  Days 61-90 (D61-D90)                 1      $5,400.00        $0.00      $5,400.00
```

---

## CLI Commands

### 1. Audit a Full Brand Deal Ledger (`audit`)

```bash
# Terminal summary table
brandcash audit examples/sample_brand_deals.csv --as-of 2026-12-26

# Export Markdown, JSON, or enriched CSV report
brandcash audit examples/sample_brand_deals.csv --as-of 2026-12-26 --format md --out cashflow_audit.md
brandcash audit examples/sample_brand_deals.json --as-of 2026-12-26 --format json --out cashflow_audit.json
brandcash audit examples/sample_brand_deals.csv --as-of 2026-12-26 --format csv --out cashflow_audit.csv

# Fail-closed gates for cron / GitHub Actions alerts (exit 2 on overdue, exit 3 on expired rights)
brandcash audit deals.csv --fail-on-overdue --fail-on-expired-rights
```

### 2. Calculate Single-Invoice Contractual Late Fees (`late-fee`)

```bash
# Compounding monthly 5% late fee with 5-day grace period and 25% cap
brandcash late-fee \
  --amount 7225 \
  --due 2026-11-04 \
  --as-of 2026-12-26 \
  --mode compound_monthly \
  --rate 0.05 \
  --grace-days 5 \
  --cap-pct 0.25

# Flat late fee
brandcash late-fee --amount 3240 --due 2026-12-07 --as-of 2026-12-26 --mode flat --flat-fee 200 --json
```

Supported modes:
- `flat` — one-time flat penalty after `grace_days`
- `simple_monthly` — prorated monthly percentage (`principal * rate * billable_days / 30`)
- `compound_monthly` — compounding per started 30-day billing period (`principal * ((1 + rate)^ceil(billable_days / 30) - 1)`)
- `daily_simple` — daily accrual (`principal * rate * billable_days`)

### 3. Usage Rights & Whitelisting Expiration Alerts (`rights`)

```bash
brandcash rights examples/sample_brand_deals.csv --as-of 2026-12-26 --within-days 30
brandcash rights examples/sample_brand_deals.csv --as-of 2026-12-26 --format md --out rights_alerts.md
```

### 4. 90-Day Cashflow Forecast (`forecast`)

```bash
brandcash forecast examples/sample_brand_deals.csv --as-of 2026-12-26 --tax-reserve 0.25
```

### 5. Generate a Starter 20-Deal Ledger (`init-sample`) & Self-Test (`self-test`)

```bash
brandcash init-sample --out my_deals.csv --format csv
brandcash init-sample --out my_deals.json --format json
brandcash self-test
```

---

## Ledger Schema (CSV / JSON)

| Column | Required | Description |
| --- | :---: | --- |
| `deal_id` | Yes | Unique deal reference (e.g. `DEAL-001`) |
| `brand` | Yes | Sponsor or agency brand name |
| `channel` | No | `YouTube Integration`, `TikTok Dedicated`, `UGC Whitelisting`, `Affiliate Payout`, `Newsletter/Podcast` |
| `deliverable` | No | Deliverable summary (e.g. `90s Mid-Roll + Pinned Comment`) |
| `gross_usd` | Yes | Gross contracted fee in USD |
| `agency_fee_pct` | No | Talent manager/agency commission as decimal (`0.15` for 15%) |
| `invoice_date` | No | ISO date `YYYY-MM-DD` |
| `due_date` | No | ISO date `YYYY-MM-DD` |
| `paid_date` | No | ISO date `YYYY-MM-DD` (leave blank if unpaid) |
| `payment_status` | No | `paid`, `invoiced`, `scheduled`, or `draft` |
| `late_fee_mode` | No | `flat`, `simple_monthly`, `compound_monthly`, or `daily_simple` |
| `late_fee_rate` | No | Monthly/daily rate as decimal (default `0.05`) |
| `late_fee_flat_usd` | No | Flat fee amount in USD (default `150.00`) |
| `grace_days` | No | Grace period after due date before fees accrue (default `5`) |
| `late_fee_cap_pct` | No | Maximum late fee cap as fraction of net invoice (default `0.25`) |
| `usage_rights_scope` | No | Scope of paid/organic rights (e.g. `TikTok Spark Ads Whitelisting`) |
| `usage_rights_end` | No | ISO date `YYYY-MM-DD` or `Perpetual` |
| `renewal_rate_usd` | No | Target 90-day extension quote (defaults to 30% of gross fee) |

---

## Pro Creator Finance OS Pack ($39 One-Time)

Want the complete plug-and-play creator operations kit ready for Excel, Google Sheets, Notion, and `n8n`?

**[Get the Pro Creator Finance OS Pack ($39 one-time)](https://buy.stripe.com/dRm3cugPH0Hu3Qe0hWcjS0i)** *(Use promo code `LAUNCH20` at checkout for 20% off)*

What is included in `creator-brand-deal-cashflow-os-pro-v1.0.0.zip`:
1. **Multi-Sheet Excel & Google Sheets Workbook (`Creator_Brand_Deal_Cashflow_OS_v1.0.xlsx`)** — 5 interlinked sheets (`Executive_Dashboard`, `Brand_Deal_Ledger_20_Samples`, `Invoice_Late_Fee_Calculator`, `Usage_Rights_Expiry_Tracker`, `Affiliate_and_UGC_Payouts`) with working `SUM`, `SUMIFS`, `COUNTIFS`, `IF`, `MAX`, `ROUNDUP`, and `POWER` formulas plus 20 realistic pre-loaded sample brand deals.
2. **Notion-Ready Import Pack (`notion_import/`)** — 3 clean CSV databases + full Notion schema and Formula 2.0 snippets for drag-and-drop setup.
3. **`n8n` Deadline & Usage-Rights Reminder Workflow (`n8n/brand_deal_deadline_reminders.json`)** — importable workflow that checks invoices and rights daily and dispatches 14-day, 7-day, 1-day, and overdue alerts to Email, Telegram, or Slack.
4. **15-Minute Quickstart Setup Guide (`SETUP_GUIDE_15MIN.md` & `SETUP_GUIDE_15MIN.pdf`)** — step-by-step setup for Sheets, Excel, Notion, `n8n`, and CLI automation.
5. **5 Ready-to-Send Email Templates (`templates/`)** — Day-3 friendly reminder, Day-15 late-fee notice, Day-30 final demand + rights pause, 30-day usage-rights renewal pitch, and expired whitelisting compliance notice.
6. **Commercial License (`COMMERCIAL_LICENSE.txt`)** — valid for solo creators and boutique talent managers.

---

## Development & Tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 -m brandcash self-test
```

## License

The open-core `brandcash` CLI and example ledger in this repository are released under the **MIT License** (`LICENSE`).
