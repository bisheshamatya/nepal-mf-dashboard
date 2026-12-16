# Nepal mutual fund performance dashboard

A free website that tracks every NEPSE mutual fund, open end and closed end. It shows period returns, TWRR (time weighted return with dividends reinvested), SIP returns with XIRR, risk figures, the closed-end discount to NAV, and how each fund did against NEPSE.

The site updates itself on GitHub every day. Nothing needs to be installed on your computer.

## What runs and when

All times are Nepal time.

| When | What it fetches |
|---|---|
| 9:27 AM and 7:57 PM, every day | Weekly and monthly NAVs |
| Every 30 minutes from 11:00 AM to 3:00 PM, Sunday to Thursday | Live prices |
| 3:32 PM, Sunday to Thursday | Closing prices and the NEPSE index |

GitHub sometimes starts a scheduled run a few minutes late. That is normal.

Data comes from NepseAlpha, ShareSansar, nepalstock.com and Merolagani. If one source fails, the others are tried, and the site keeps the last good data. The "Data health" table on the Methodology page shows when each source last worked.

## Running an update by hand

1. Open the **Actions** tab of this repository.
2. Click **Update data and publish** on the left.
3. Click **Run workflow**, pick what to fetch (all is fine), and click the green **Run workflow** button.

The site updates about two minutes after the run finishes.

## Files you may want to edit

You can edit any of these directly on GitHub: open the file, click the pencil icon, make the change, then click **Commit changes**. The site rebuilds on its own after each commit.

- `data/dividends.csv`: cash and bonus dividends. One row per dividend: symbol, fiscal year, cash %, bonus %, announcement date, book closure date (dates as YYYY-MM-DD). Add new dividends here. Returns treat the dividend as reinvested on the first NAV on or after book closure.
- `data/funds.csv`: one row per fund, with its name, type, manager, inception date and maturity date. New funds are added on their own when a source lists them, so you only need this to fix a detail.
- `data/config.json`: settings such as the risk free rate used for Sharpe ratio and alpha (0.03 means 3%), the monthly SIP amount and the SIP day of the month.
- `data/quarantine_nav.csv`: NAVs that moved more than 25% in one step are held here instead of being used, because that is usually a data error. If one is genuine, move the row into `data/nav_history.csv`.

## How the numbers are worked out

The Methodology page on the site explains each figure in plain words. In short:

- Returns for 1 year and longer are annualised. Shorter periods are simple returns.
- YTD runs from 1 Shrawan, the start of Nepal's fiscal year.
- SIP buys on the 15th of each month at the price on or before that day. XIRR is shown once a SIP is at least one year old.
- Risk figures use weekly data over the last 3 years.

## For anyone changing the code

- `scripts/update.py` fetches new data and adds it to the files in `data/`.
- `scripts/build_site_data.py` turns `data/` into the JSON files the site reads.
- `scripts/metrics.py` holds all the return and risk calculations.
- `site/` is the website itself.
- `tests/` checks the calculations. Run `python -m pytest tests`.
