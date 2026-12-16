"""Return and risk calculations for Nepali mutual funds.

All series are lists of (date_string, value) pairs sorted by date.
Conventions (see the Methodology page):
  * Cash dividend per unit = cash % / 10 (NRs. 10 par). Bonus multiplies units.
  * A dividend goes ex on the first NAV (or price) date on or after book closure.
  * Total return index reinvests the cash dividend at the ex-date NAV.
  * 1w, 1m, 3m, 6m and YTD (Nepali fiscal year from 1 Shrawan) are absolute.
    1y, 2y, 3y, 5y and since inception are annualised (CAGR) when at least a year long.
"""
from __future__ import annotations

import bisect
import math
from datetime import date, timedelta

import numpy as np
import pandas as pd

DAY = 365.0

# 1 Shrawan (start of the Nepali fiscal year) in AD, by BS year.
SHRAWAN_1 = {
    2060: "2003-07-17", 2061: "2004-07-16", 2062: "2005-07-16", 2063: "2006-07-17", 2064: "2007-07-17",
    2065: "2008-07-16", 2066: "2009-07-16", 2067: "2010-07-17", 2068: "2011-07-17", 2069: "2012-07-16",
    2070: "2013-07-16", 2071: "2014-07-17", 2072: "2015-07-17", 2073: "2016-07-16", 2074: "2017-07-16",
    2075: "2018-07-17", 2076: "2019-07-17", 2077: "2020-07-16", 2078: "2021-07-16", 2079: "2022-07-17",
    2080: "2023-07-17", 2081: "2024-07-16", 2082: "2025-07-17", 2083: "2026-07-17", 2084: "2027-07-17",
    2085: "2028-07-16", 2086: "2029-07-16", 2087: "2030-07-17", 2088: "2031-07-17", 2089: "2032-07-16",
    2090: "2033-07-16",
}

PERIODS = ["1w", "1m", "3m", "6m", "ytd", "1y", "2y", "3y", "5y", "inception"]
ANNUAL = {"1y", "2y", "3y", "5y", "inception"}
PERIOD_DAYS = {"1w": 7, "1m": 30, "3m": 91, "6m": 182, "1y": 365, "2y": 730, "3y": 1095, "5y": 1826}


# ---------------------------------------------------------------- dates
def d(s: str) -> date:
    return date.fromisoformat(s[:10])


def years_between(a: str, b: str) -> float:
    return (d(b) - d(a)).days / DAY


def add_months(x: date, n: int, day: int | None = None) -> date:
    m = x.month - 1 + n
    y, m = x.year + m // 12, m % 12 + 1
    last = (date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)).day
    return date(y, m, min(day or x.day, last))


def fiscal_year_of(s: str) -> int:
    ks = sorted(SHRAWAN_1)
    y = ks[0]
    for k in ks:
        if SHRAWAN_1[k] <= s:
            y = k
    return y


def fy_label(y: int) -> str:
    return f"{y}/{str(y + 1)[-2:]}"


# ---------------------------------------------------------------- lookups
class Series:
    """Sorted (date, value) series with on-or-before / on-or-after lookups."""

    def __init__(self, pairs):
        pairs = sorted((str(a)[:10], float(b)) for a, b in pairs if b is not None and not _nan(b))
        dedup = {}
        for a, b in pairs:
            dedup[a] = b
        self.dates = list(dedup.keys())
        self.values = list(dedup.values())

    def __len__(self):
        return len(self.dates)

    def pairs(self):
        return list(zip(self.dates, self.values))

    @property
    def first(self):
        return self.dates[0] if self.dates else None

    @property
    def last(self):
        return self.dates[-1] if self.dates else None

    def on_or_before(self, s: str):
        i = bisect.bisect_right(self.dates, s) - 1
        return (self.dates[i], self.values[i]) if i >= 0 else None

    def on_or_after(self, s: str):
        i = bisect.bisect_left(self.dates, s)
        return (self.dates[i], self.values[i]) if i < len(self.dates) else None


def _nan(x) -> bool:
    try:
        return math.isnan(float(x))
    except (TypeError, ValueError):
        return True


def rnd(x, n=6):
    if x is None or _nan(x) or (isinstance(x, float) and math.isinf(x)):
        return None
    return round(float(x), n)


# ---------------------------------------------------------------- dividends
def dividend_events(dividends: list[dict], series: Series, estimate: bool = True) -> list[dict]:
    """Turn dividend declarations into ex-date events on the given series.

    A declaration with no book closure date is placed on the largest one-step
    NAV fall within 120 days after announcement (or after the fiscal year ends).
    """
    out = []
    for x in dividends:
        cash = float(x.get("cash_pct") or 0) / 10.0
        bonus = float(x.get("bonus_pct") or 0) / 100.0
        if cash <= 0 and bonus <= 0:
            continue
        bc = x.get("book_closure")
        if bc:
            p = series.on_or_after(bc)
            if p:
                out.append({"ex_date": p[0], "cash": rnd(cash, 6), "bonus": rnd(bonus, 6), "source": "book_closure"})
            continue
        if not estimate:
            continue
        start = x.get("announced")
        if not start:
            try:
                start = SHRAWAN_1[int(str(x.get("fy", "")).split("/")[0]) + 1]
            except (ValueError, KeyError):
                continue
        end = (d(start) + timedelta(days=120)).isoformat()
        best, best_fall = None, 0.0
        for i in range(1, len(series)):
            dt = series.dates[i]
            if dt < start or dt > end:
                continue
            fall = series.values[i] / series.values[i - 1] - 1
            if fall < best_fall:
                best, best_fall = dt, fall
        if best:
            out.append({"ex_date": best, "cash": rnd(cash, 6), "bonus": rnd(bonus, 6), "source": "estimated"})
    out.sort(key=lambda e: e["ex_date"])
    return out


def total_return_index(series: Series, events: list[dict]) -> Series:
    """Value index with cash dividends reinvested on the ex date."""
    if not len(series):
        return Series([])
    ev = {}
    for e in events:
        c, b = ev.get(e["ex_date"], (0.0, 0.0))
        ev[e["ex_date"]] = (c + e["cash"], (1 + b) * (1 + e["bonus"]) - 1)
    idx = series.values[0]
    out = [(series.dates[0], idx)]
    for i in range(1, len(series)):
        r = series.values[i] / series.values[i - 1]
        if series.dates[i] in ev:
            c, b = ev[series.dates[i]]
            r = (series.values[i] * (1 + b) + c) / series.values[i - 1]
        idx *= r
        out.append((series.dates[i], idx))
    return Series(out)


# ---------------------------------------------------------------- period returns
def period_start_target(key: str, end: str, first: str) -> str | None:
    if key in PERIOD_DAYS:
        return (d(end) - timedelta(days=PERIOD_DAYS[key])).isoformat()
    if key == "ytd":
        return SHRAWAN_1[fiscal_year_of(end)]
    return first


def period_return(tr: Series, key: str, end: str | None = None, bench: Series | None = None):
    if not len(tr):
        return None
    end = end or tr.last
    target = period_start_target(key, end, tr.first)
    if target is None or target < tr.first:
        return None
    s = tr.on_or_before(target)
    e = tr.on_or_before(end)
    if not s or not e or (s[0] >= e[0] and key not in ("ytd", "inception")):
        return None
    start_label = s[0]
    years = years_between(start_label, e[0])
    total = e[1] / s[1] - 1
    ann = key in ANNUAL and years >= 1
    ret = (1 + total) ** (1 / years) - 1 if ann else total
    out = {"ret": rnd(ret), "total": rnd(total), "annualised": ann, "start": start_label, "years": rnd(years, 3)}
    if bench is not None and len(bench):
        bs, be = bench.on_or_before(s[0]), bench.on_or_before(e[0])
        if bs and be:
            bt = be[1] / bs[1] - 1
            br = (1 + bt) ** (1 / years) - 1 if ann else bt
            out["nepse"], out["alpha"] = rnd(br), rnd(ret - br)
        else:
            out["nepse"] = out["alpha"] = None
    return out


def all_periods(tr: Series, bench: Series | None = None, end: str | None = None):
    return {k: period_return(tr, k, end, bench) for k in PERIODS}


# ---------------------------------------------------------------- weekly / risk
def weekly(series: Series) -> pd.Series:
    if not len(series):
        return pd.Series(dtype=float)
    s = pd.Series(series.values, index=pd.to_datetime(series.dates))
    return s.resample("W-FRI").last().ffill()


def aligned(bench: Series, on: Series) -> Series:
    """Benchmark value on or before each date of `on`."""
    out = []
    for dt in on.dates:
        b = bench.on_or_before(dt)
        if b:
            out.append((dt, b[1]))
    return Series(out)


def _ann_from_weekly(w: pd.Series) -> float:
    yrs = (w.index[-1] - w.index[0]).days / DAY
    return (w.iloc[-1] / w.iloc[0]) ** (1 / yrs) - 1 if yrs > 0 else float("nan")


def risk_stats(tr: Series, bench: Series, rf: float, window_years: float = 3, min_weeks: int = 26):
    out = {k: None for k in ("window_years", "volatility", "sharpe", "beta", "alpha", "tracking_error")}
    wf = weekly(tr)
    if len(wf) > 1:
        last = wf.index[-1]
        wf = wf[wf.index >= last - pd.DateOffset(years=window_years)]
    if len(wf) > min_weeks:
        wb = weekly(bench).reindex(wf.index, method="ffill")
        rf_w = wf.pct_change().dropna()
        rb_w = wb.pct_change().reindex(rf_w.index)
        yrs = (wf.index[-1] - wf.index[0]).days / DAY
        vol = rf_w.std(ddof=1) * math.sqrt(52)
        ann_f = _ann_from_weekly(wf)
        ann_b = _ann_from_weekly(wb)
        ok = rb_w.notna()
        beta = np.cov(rf_w[ok], rb_w[ok], ddof=1)[0, 1] / np.var(rb_w[ok], ddof=1) if ok.sum() > 2 else float("nan")
        te = (rf_w[ok] - rb_w[ok]).std(ddof=1) * math.sqrt(52)
        out.update(window_years=rnd(yrs, 2), volatility=rnd(vol), sharpe=rnd((ann_f - rf) / vol if vol else None),
                   beta=rnd(beta), alpha=rnd(ann_f - (rf + beta * (ann_b - rf))), tracking_error=rnd(te))
    dd = drawdown(tr)
    if len(wf) > min_weeks:
        out.update(dd["summary"])
    else:
        out.update({k: None for k in dd["summary"]})
    return out, dd["series"]


def drawdown(tr: Series):
    peak, peak_d = -1.0, None
    mdd, mp, mt = 0.0, None, None
    ser = []
    for dt, v in tr.pairs():
        if v > peak:
            peak, peak_d = v, dt
        x = v / peak - 1
        ser.append([dt, rnd(x, 5)])
        if x < mdd:
            mdd, mp, mt = x, peak_d, dt
    cur = (tr.values[-1] / peak - 1) if ser else None
    return {"series": ser, "summary": {"max_drawdown": rnd(mdd), "dd_peak": mp, "dd_trough": mt, "current_drawdown": rnd(cur)}}


def rolling(tr: Series, bench: Series, years: int):
    """Rolling returns on the weekly series (52 weeks a year), CAGR for multi-year
    windows. NEPSE is measured over the same calendar span (365 days a year)."""
    empty = {"series": [], "pct_beat": None, "avg": None, "min": None, "max": None}
    wf = weekly(tr)
    n = 52 * years
    if len(wf) <= n:
        return empty
    wb = weekly(aligned(bench, tr)).reindex(wf.index)
    rows = []
    for i in range(n, len(wf)):
        t = wf.index[i]
        ts = t.strftime("%Y-%m-%d")
        st = (t - pd.Timedelta(days=365 * years)).strftime("%Y-%m-%d")
        if st <= tr.first:
            continue
        r = (wf.iloc[i] / wf.iloc[i - n]) ** (1 / years) - 1
        bs, be = wb.iloc[i - n], wb.iloc[i]
        rb = (be / bs) ** (1 / years) - 1 if bs == bs and be == be else None
        rows.append([ts, rnd(r, 5), rnd(rb, 5)])
    if not rows:
        return empty
    f = np.array([r[1] for r in rows])
    beat = [r[1] > r[2] for r in rows if r[2] is not None]
    return {"series": rows, "pct_beat": rnd(sum(beat) / len(beat)) if beat else None,
            "avg": rnd(f.mean()), "min": rnd(f.min()), "max": rnd(f.max())}


# ---------------------------------------------------------------- calendar / fiscal
def _span_returns(tr: Series, bench: Series, bounds: list[tuple[str, str, str]], today: str):
    rows = []
    for label, a, b in bounds:
        if b < tr.first or a > tr.last:
            continue
        s = tr.on_or_before(a) if a >= tr.first else (tr.first, tr.values[0])
        e = tr.on_or_before(b)
        if not s or not e or e[0] <= s[0]:
            continue
        partial = a < tr.first or b > tr.last or b >= today
        bs, be = bench.on_or_before(s[0]), bench.on_or_before(e[0])
        rows.append({"period": label, "ret": rnd(e[1] / s[1] - 1),
                     "nepse": rnd(be[1] / bs[1] - 1) if bs and be else None, "partial": partial})
    return rows


def calendar_returns(tr: Series, bench: Series, today: str):
    if not len(tr):
        return []
    y0, y1 = int(tr.first[:4]), int(tr.last[:4])
    bounds = [(str(y), f"{y - 1}-12-31", f"{y}-12-31") for y in range(y0, y1 + 1)]
    return _span_returns(tr, bench, bounds, today)


def fiscal_returns(tr: Series, bench: Series, today: str):
    if not len(tr):
        return []
    y0, y1 = fiscal_year_of(tr.first), fiscal_year_of(tr.last)
    bounds = []
    for y in range(y0, y1 + 1):
        a = (d(SHRAWAN_1[y]) - timedelta(days=1)).isoformat()
        b = (d(SHRAWAN_1[y + 1]) - timedelta(days=1)).isoformat()
        bounds.append((fy_label(y), a, b))
    return _span_returns(tr, bench, bounds, today)


# ---------------------------------------------------------------- SIP and XIRR
def xirr(flows):
    if not any(f[1] > 0 for f in flows) or not any(f[1] < 0 for f in flows):
        return None
    t0 = d(flows[0][0])
    ts = [(d(f[0]) - t0).days / DAY for f in flows]

    def npv(r):
        return sum(f[1] / (1 + r) ** t for f, t in zip(flows, ts))

    lo, hi = -0.99, 10.0
    flo = npv(lo)
    if flo * npv(hi) > 0:
        return None
    for _ in range(200):
        m = (lo + hi) / 2
        fm = npv(m)
        if flo * fm < 0:
            hi = m
        else:
            lo, flo = m, fm
    return (lo + hi) / 2


def run_sip(buy: Series, value: Series, events: list[dict], start: str, end: str,
            amount: float = 1000, day: int = 15, step: float = 0.0, reinvest: bool = True):
    """Monthly SIP. Same rules as the browser simulator: first instalment on the start
    date, then on `day` of each later month, at the price on or before that date."""
    if not len(buy):
        return None
    if start < buy.first:
        start = buy.first
    sched = [start]
    s0 = d(start)
    n = 1
    while True:
        x = add_months(date(s0.year, s0.month, 1), n, day).isoformat()
        if x > end:
            break
        sched.append(x)
        n += 1
    units = inv = cash = 0.0
    flows, path = [], []
    evs = sorted(events, key=lambda e: e["ex_date"])
    ei = 0

    def apply_ev(upto):
        nonlocal ei, units, cash
        while ei < len(evs) and evs[ei]["ex_date"] <= upto:
            e = evs[ei]
            ei += 1
            if units > 0:
                c = units * e["cash"]
                units *= 1 + e["bonus"]
                rp = value.on_or_before(e["ex_date"])
                if reinvest and rp:
                    units += c / rp[1]
                else:
                    cash += c
                    flows.append([e["ex_date"], c])

    for k, dt in enumerate(sched):
        apply_ev(dt)
        p = buy.on_or_before(dt)
        if not p:
            continue
        amt = amount * (1 + step) ** (k // 12)
        units += amt / p[1]
        inv += amt
        flows.append([dt, -amt])
        vp = value.on_or_before(dt)
        path.append([dt, round(inv, 2), round(units * (vp[1] if vp else p[1]), 2)])
    apply_ev(end)
    vp = value.on_or_before(end)
    if not vp or not inv:
        return None
    val = units * vp[1]
    flows.append([max(vp[0], flows[-1][0]), val])
    path.append([vp[0], round(inv, 2), round(val, 2)])
    yrs = years_between(start, vp[0])
    return {"instalments": len(sched), "invested": rnd(inv, 2), "units": rnd(units), "value": rnd(val, 6),
            "cash_dividends": rnd(cash, 6), "gain": rnd(val + cash - inv, 6),
            "xirr": rnd(xirr(flows)) if yrs >= 1 else None, "abs": rnd((val + cash) / inv - 1),
            "start": start, "end": vp[0], "years": rnd(yrs, 3), "path": path}


# ---------------------------------------------------------------- discount
def discount_history(price: Series, nav: Series):
    out = []
    for dt, p in price.pairs():
        n = nav.on_or_before(dt)
        if n and n[1]:
            out.append((dt, p / n[1] - 1))
    return out


def price_events(dividends: list[dict], price: Series):
    return dividend_events(dividends, price, estimate=False)


# ----------------------------------------------------------------- industry index
def _month_ends(first: date, last: date):
    out, y, m = [], first.year, first.month
    while True:
        nxt = date(y + (m == 12), m % 12 + 1, 1)
        me = nxt - timedelta(days=1)
        if me >= last:
            break
        if me >= first:
            out.append(me)
        y, m = nxt.year, nxt.month
    return out


def _fridays(first: date, last: date):
    g = first + timedelta(days=(4 - first.weekday()) % 7 or 7)
    out = []
    while g < last:
        out.append(g)
        g += timedelta(days=7)
    return out


def _chain(funds, grid, min_funds, max_week_move):
    """Chain AUM-weighted returns over the grid dates. A fund counts in a step when it has a NAV
    close to both ends (within 14 days on weekly steps, 20 on monthly ones). When fewer than
    `min_funds` count, the step is stretched to the next grid date instead of guessing."""
    def fresh(series, day, lim):
        p = series.on_or_before(day.isoformat())
        return p if p and (day - d(p[0])).days <= lim else None

    level, out, counts = 100.0, [], []
    a = grid[0] if grid else None
    for b in grid[1:]:
        span = (b - a).days
        lim, cap = (14, max_week_move) if span <= 8 else (20, max_week_move * 1.6)
        num_, den, n = 0.0, 0.0, 0
        for tr, nav, units in funds:
            s, e, v = fresh(tr, a, lim), fresh(tr, b, lim), fresh(nav, a, lim)
            if not (s and e and v) or s[0] == e[0]:
                continue
            r = e[1] / s[1] - 1
            if abs(r) > cap:
                continue
            w = units * v[1]
            num_, den, n = num_ + w * r, den + w, n + 1
        if n < min_funds or (n == 0 and min_funds > 0):
            if not out:                    # not started yet: move the start forward
                a = b
            continue
        if not out:
            out.append((a.isoformat(), 100.0))
        if den:
            level *= 1 + num_ / den
        out.append((b.isoformat(), round(level, 4)))
        counts.append((b.isoformat(), n))
        a = b
    return out, counts


def industry_index(funds, min_funds: int = 3, weekly_min_funds: int = 15, max_week_move: float = 0.25):
    """AUM-weighted total return index of a group of funds, rebased to 100.

    funds: list of (tr Series, nav Series, units); weight = units x NAV at the start of each step.
    Older NAV history is mostly monthly, so the index steps month-end to month-end until weekly
    NAVs cover at least `weekly_min_funds` funds every week from then on, and weekly after that.
    Returns (index pairs, fund-count pairs)."""
    funds = [(tr, nav, u) for tr, nav, u in funds if len(tr) and u]
    if not funds:
        return [], []
    first = d(min(tr.first for tr, _, _ in funds))
    last = d(max(tr.last for tr, _, _ in funds))
    # find when weekly coverage becomes dependable
    wk_grid = [first] + _fridays(first, last) + [last]
    _, wk_counts = _chain(funds, wk_grid, 0, max_week_move)
    switch = None
    for dt, n in reversed(wk_counts[:-1]):            # the newest week may still be filling in
        if n < weekly_min_funds:
            break
        switch = d(dt)
    months = _month_ends(first, last)
    if switch is None:
        grid = [first] + months + [last]
    else:
        m0 = max([m for m in months if m <= switch], default=first)
        grid = [first] + [m for m in months if m < m0] + [m0] + _fridays(m0, last) + [last]
    grid = sorted(set(grid))
    idx, cnt = _chain(funds, grid, min_funds, max_week_move)
    # the newest step may hold only the few funds that have reported so far
    if len(cnt) > 1 and cnt[-1][1] < 0.5 * cnt[-2][1]:
        cnt.pop(); idx.pop()
    return idx, cnt
