"""Build the JSON files the website reads, from the CSV files in /data.

Usage: python scripts/build_site_data.py [--data data] [--out site/data] [--today YYYY-MM-DD HH:MM]
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import metrics as M

NPT = timezone(timedelta(hours=5, minutes=45))


def read_csv(path: Path):
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return [{k: (v.strip() if isinstance(v, str) else v) for k, v in r.items()} for r in csv.DictReader(f)]


def num(x):
    try:
        v = float(x)
        return None if math.isnan(v) else v
    except (TypeError, ValueError):
        return None


def blank(x):
    return x if x not in ("", None, "NaT", "nan", "None") else None


def load(data: Path):
    funds = read_csv(data / "funds.csv")
    nav, px = defaultdict(list), defaultdict(list)
    for r in read_csv(data / "nav_history.csv"):
        v = num(r["nav"])
        if v and v > 0:
            nav[r["symbol"]].append((r["date"], v))
    for r in read_csv(data / "prices_daily.csv"):
        v = num(r["close"])
        if v and v > 0:
            px[r["symbol"]].append((r["date"], v))
    divs = defaultdict(list)
    for r in read_csv(data / "dividends.csv"):
        divs[r["symbol"]].append({"fy": r["fy"], "cash_pct": num(r["cash_pct"]), "bonus_pct": num(r["bonus_pct"]),
                                  "announced": blank(r["announced"]), "book_closure": blank(r["book_closure"])})
    live = {r["symbol"]: (num(r["ltp"]), r["time"]) for r in read_csv(data / "live_prices.csv") if num(r["ltp"])}
    nepse = M.Series([(r["date"], num(r["close"])) for r in read_csv(data / "nepse_index.csv") if num(r["close"])])
    meta = {r["symbol"]: {k: num(r[k]) for k in ("expense_ratio", "asset_stock", "asset_fixed", "asset_cash")}
            for r in read_csv(data / "fund_meta.csv")}
    cfg = json.loads((data / "config.json").read_text()) if (data / "config.json").exists() else {}
    status = json.loads((data / "source_status.json").read_text()) if (data / "source_status.json").exists() else {}
    return funds, nav, px, divs, live, nepse, meta, cfg, status


def build_fund(f, nav_pairs, px_pairs, dividends, live, nepse, cfg, today):
    sym = f["symbol"]
    rf = cfg.get("risk_free_rate", 0.03)
    inception, maturity = f["inception"], blank(f.get("maturity"))
    nav = M.Series(nav_pairs)
    # Every fund starts at NRs. 10 on its inception (allotment) date.
    if inception and (not len(nav) or nav.first > inception):
        nav = M.Series([(inception, 10.0)] + nav.pairs())
    price = M.Series(px_pairs)
    today_d = today[:10]
    matured = f["type"] == "Closed End" and maturity is not None and maturity < today_d
    ftype = "Matured" if matured else f["type"]
    closed = f["type"] == "Closed End"

    events = M.dividend_events(dividends, nav)
    tr = M.total_return_index(nav, events)
    end = nav.last
    periods = M.all_periods(tr, nepse, end)
    risk, dd_series = M.risk_stats(tr, nepse, rf, window_years=cfg.get("risk_window_years", 3),
                                   min_weeks=cfg.get("risk_min_weeks", 26))
    if risk.get("window_years") is not None and risk["window_years"] < 1:
        risk["sharpe"] = risk["alpha"] = None

    ltp, ltp_time = (live if live else (None, None))
    if matured or (ltp is None and len(price)):
        ltp, ltp_time = (price.values[-1], price.last) if len(price) else (None, None)

    # closed-end: price total return and discount
    price_periods = None
    price_tr = M.Series([])
    disc_hist = []
    if closed and len(price):
        pev = M.price_events(dividends, price)
        price_tr = M.total_return_index(price, pev)
        price_periods = M.all_periods(price_tr, nepse, price.last)
        price_periods["since_listing_start"] = price.first
        disc_hist = M.discount_history(price, nav)
    nav_latest = nav.values[-1] if len(nav) else None
    discount = disc_avg = disc_z = pull = None
    if closed and not matured and ltp and nav_latest:
        discount = ltp / nav_latest - 1
        if ltp_time and ltp_time[:10] > (disc_hist[-1][0] if disc_hist else ""):
            disc_hist.append((ltp_time[:10], discount))
    if closed and disc_hist:
        last_d = disc_hist[-1][0]
        cut = (M.d(last_d) - timedelta(days=365)).isoformat()
        win = [v for dt, v in disc_hist if dt > cut]
        if len(win) >= 2:
            disc_avg = statistics.mean(win)
            sd = statistics.stdev(win)
            if discount is not None and sd > 0:
                disc_z = (discount - disc_avg) / sd
    years_to_mat = M.years_between(today_d, maturity) if maturity and not matured else None
    if discount is not None and years_to_mat and years_to_mat > 0:
        pull = (nav_latest / ltp) ** (1 / years_to_mat) - 1

    units = num(f.get("units"))
    aum = nav_latest * units if (units and nav_latest and not matured) else None

    # SIPs: NAV based (the headline SIP XIRR), NEPSE, and for closed-end funds at market price
    amt, day = cfg.get("sip_amount", 1000), cfg.get("sip_day", 15)
    sip = M.run_sip(nav, nav, events, inception, end, amt, day) if len(nav) else None
    sip_nepse = M.run_sip(nepse, nepse, [], sip["start"], end, amt, day) if sip else None
    lump = None
    if sip:
        s0, e0 = tr.on_or_before(sip["start"]) or (tr.first, tr.values[0]), tr.on_or_before(end)
        val = sip["invested"] * e0[1] / s0[1]
        lump = {"invested": sip["invested"], "value": M.rnd(val), "total": M.rnd(val / sip["invested"] - 1),
                "cagr": periods["inception"]["ret"] if periods.get("inception") and periods["inception"]["annualised"] else None}
    price_sip = None
    if closed and len(price) > 5:
        price_sip = M.run_sip(price, price, M.price_events(dividends, price), price.first, price.last, amt, day)

    nav_change = nav.values[-1] / nav.values[-2] - 1 if len(nav) > 1 else None
    nav_age = (M.d(today_d) - M.d(end)).days if end else None
    stale_days = cfg.get("stale_days", {}).get("closed" if closed else "open", 21 if closed else 14)
    status = "matured" if matured else ("stale" if nav_age is not None and nav_age > stale_days else "ok")

    def rets(p):
        return {k: (v["ret"] if v else None) for k, v in p.items() if k in M.PERIODS} if p else None

    row = {
        "symbol": sym, "name": f["name"], "type": ftype, "manager": f["manager"], "website": blank(f.get("website")),
        "inception": inception, "maturity": maturity, "years_to_maturity": M.rnd(years_to_mat, 5),
        "age_years": M.rnd(M.years_between(inception, end)) if end else None,
        "nav": nav_latest, "nav_date": end, "nav_change": M.rnd(nav_change), "nav_age_days": nav_age, "status": status,
        "ltp": ltp, "ltp_time": ltp_time, "discount": M.rnd(discount), "discount_avg_1y": M.rnd(disc_avg),
        "discount_z": M.rnd(disc_z), "maturity_pull": M.rnd(pull), "units": None if matured else units, "aum": M.rnd(aum, 2),
        "returns": rets(periods), "alpha": {k: (v.get("alpha") if v else None) for k, v in periods.items()},
        "twrr": periods["inception"]["ret"] if periods.get("inception") else None,
        "twrr_annualised": periods["inception"]["annualised"] if periods.get("inception") else None,
        "sip_xirr": sip["xirr"] if sip else None, "sip_abs": sip["abs"] if sip else None,
        "sip_value": sip["value"] if sip else None, "sip_invested": sip["invested"] if sip else None,
        "volatility": risk.get("volatility"), "sharpe": risk.get("sharpe"), "beta": risk.get("beta"),
        "max_drawdown": risk.get("max_drawdown"),
        "price_returns": rets(price_periods), "dividends_paid": len(events),
    }
    rolling = {f"rolling_{n}y": M.rolling(tr, nepse, n) for n in (1, 3)}
    start_n = nepse.on_or_before((M.d(nav.first) - timedelta(days=7)).isoformat()) if len(nav) else None
    detail = {
        "fund": row, "periods": periods, "price_periods": price_periods, "risk": risk, **rolling,
        "calendar": M.calendar_returns(tr, nepse, today_d), "fiscal": M.fiscal_returns(tr, nepse, today_d),
        "nav": nav.pairs(), "tr_index": [[a, M.rnd(b)] for a, b in tr.pairs()],
        "nepse": [[a, b] for a, b in nepse.pairs() if start_n and a >= start_n[0] and (not matured or a <= end)],
        "price": price.pairs(), "discount_history": [[a, M.rnd(b, 5)] for a, b in disc_hist],
        "dividends": sorted(dividends, key=lambda x: x.get("book_closure") or x.get("announced") or "", reverse=True),
        "div_events": events, "sip": sip, "sip_nepse": sip_nepse, "lump": lump, "price_sip": price_sip,
        "drawdown_series": dd_series,
    }
    return row, detail, (tr, nav)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data")
    ap.add_argument("--out", default="site/data")
    ap.add_argument("--today", default=None, help="override the build time, 'YYYY-MM-DD HH:MM' NPT")
    a = ap.parse_args()
    data, out = Path(a.data), Path(a.out)
    funds, nav, px, divs, live, nepse, meta, cfg, status = load(data)
    today = a.today or datetime.now(NPT).strftime("%Y-%m-%d %H:%M")
    (out / "funds").mkdir(parents=True, exist_ok=True)

    rows, groups = [], defaultdict(list)
    for f in funds:
        row, detail, (tr_f, nav_f) = build_fund(f, nav.get(f["symbol"], []), px.get(f["symbol"], []), divs.get(f["symbol"], []),
                                 live.get(f["symbol"]), nepse, cfg, today)
        rows.append(row)
        units_f = num(f.get("units"))
        if units_f:
            groups["all"].append((tr_f, nav_f, units_f))
            groups["closed" if f["type"] == "Closed End" else "open"].append((tr_f, nav_f, units_f))
        with open(out / "funds" / f"{f['symbol']}.json", "w") as fh:
            json.dump(detail, fh, separators=(",", ":"))

    aum_by = defaultdict(float)
    counts = defaultdict(int)
    for r in rows:
        counts[r["type"]] += 1
        if r["aum"]:
            aum_by[r["type"]] += r["aum"]
    nepse_change = nepse.values[-1] / nepse.values[-2] - 1 if len(nepse) > 1 else None
    latest = {
        "nav_open_end": max((r["nav_date"] for r in rows if r["type"] == "Open End" and r["nav_date"]), default=None),
        "nav_closed_end": max((r["nav_date"] for r in rows if r["type"] == "Closed End" and r["nav_date"]), default=None),
        "price": max((str(r["ltp_time"])[:10] for r in rows if r["type"] != "Matured" and r["ltp_time"]), default=None),
    }
    fy = M.fiscal_year_of(today[:10])
    summary = {
        "generated_at": f"{today} NPT", "fiscal_year": M.fy_label(fy),
        "risk_free_rate": cfg.get("risk_free_rate", 0.03), "dividend_tax_rate": cfg.get("dividend_tax_rate", 0.0),
        "aum": {"by_type": dict(aum_by), "total": sum(aum_by.values())}, "counts": dict(counts),
        "nepse": {"date": nepse.last, "close": nepse.values[-1] if len(nepse) else None, "change": M.rnd(nepse_change)},
        "latest": latest, "sources": status, "funds": rows, "meta": meta,
    }
    with open(out / "summary.json", "w") as fh:
        json.dump(summary, fh, separators=(",", ":"))
    industry = {"note": "AUM-weighted weekly NAV total return of all funds, dividends reinvested", "groups": {}}
    for key in ("all", "closed", "open"):
        idx, cnt = M.industry_index(groups[key], weekly_min_funds=5 if key == "open" else 15)
        ser = M.Series(idx)
        industry["groups"][key] = {
            "index": idx, "funds": cnt,
            "periods": M.all_periods(ser, nepse, ser.last) if len(ser) else {},
            "fiscal": M.fiscal_returns(ser, nepse, today[:10]) if len(ser) else [],
            "calendar": M.calendar_returns(ser, nepse, today[:10]) if len(ser) else [],
        }
    with open(out / "industry.json", "w") as fh:
        json.dump(industry, fh, separators=(",", ":"))
    with open(out / "nepse.json", "w") as fh:
        json.dump(nepse.pairs(), fh, separators=(",", ":"))
    print(f"Built {len(rows)} funds into {out} ({summary['generated_at']})")


if __name__ == "__main__":
    main()
