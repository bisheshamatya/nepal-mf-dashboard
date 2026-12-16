"""One-time import: rebuild the raw CSV data from the Dec 14 preview's JSON files.

Usage: python tools/import_preview.py <preview_site_data_dir> <repo_data_dir>
"""
import csv, json, sys, pathlib

src, dst = map(pathlib.Path, sys.argv[1:3])
dst.mkdir(parents=True, exist_ok=True)
s = json.loads((src / "summary.json").read_text())

def clean(v):
    return "" if v in (None, "NaT", "nan") else v

def w(name, header, rows):
    with open(dst / name, "w", newline="") as f:
        cw = csv.writer(f); cw.writerow(header); cw.writerows(rows)

funds, nav, px, divs, live = [], [], [], [], []
for f in s["funds"]:
    sym = f["symbol"]
    d = json.loads((src / "funds" / f"{sym}.json").read_text())
    typ = "Open End" if f["type"] == "Open End" else "Closed End"
    funds.append([sym, f["name"], typ, f["manager"], clean(f["website"]), f["inception"], clean(f["maturity"]), clean(f["units"])])
    nav += [[sym, dt, v] for dt, v in d["nav"]]
    px += [[sym, dt, v] for dt, v in d["price"]]
    for x in d["dividends"]:
        divs.append([sym, x["fy"], clean(x["cash_pct"]), clean(x["bonus_pct"]), clean(x["announced"]), clean(x["book_closure"])])
    if f.get("ltp") is not None and f["type"] != "Matured":
        live.append([sym, f["ltp"], f["ltp_time"]])

w("funds.csv", ["symbol", "name", "type", "manager", "website", "inception", "maturity", "units"], funds)
w("nav_history.csv", ["symbol", "date", "nav"], sorted(nav))
w("prices_daily.csv", ["symbol", "date", "close"], sorted(px))
w("dividends.csv", ["symbol", "fy", "cash_pct", "bonus_pct", "announced", "book_closure"], divs)
w("live_prices.csv", ["symbol", "ltp", "time"], live)
w("nepse_index.csv", ["date", "close"], json.loads((src / "nepse.json").read_text()))
w("fund_meta.csv", ["symbol", "expense_ratio", "asset_stock", "asset_fixed", "asset_cash"],
  [[k, v["expense_ratio"], v["asset_stock"], v["asset_fixed"], v["asset_cash"]] for k, v in s["meta"].items()])
print(len(funds), "funds,", len(nav), "NAV rows,", len(px), "price rows,", len(divs), "dividends")
