"""Fetching and parsing of the public data sources.

Parsers are pure functions (tested against saved pages in tests/fixtures).
The NAV and live-price parsers come from the Mf-Nav-Monitor project, which has run
on GitHub Actions against these same sites since Dec 2026.
"""
from __future__ import annotations

import html as html_lib
import json
import logging
import math
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

NPT = timezone(timedelta(hours=5, minutes=45))
log = logging.getLogger("mf")

NEPSEALPHA_NAV_URL = "https://nepsealpha.com/mutual-fund-navs"
NEPSEALPHA_LIVE_URL = "https://nepsealpha.com/live-prices?symbols={symbols}"
SHARESANSAR_NAV_URL = "https://www.sharesansar.com/mutual-fund-navs?draw=1&start={start}&length=50&type={type}"
SHARESANSAR_LIVE_URL = "https://www.sharesansar.com/live-trading"
MEROLAGANI_CHART_URL = ("https://merolagani.com/handlers/TechnicalChartHandler.ashx?type=get_advanced_chart"
                        "&symbol={symbol}&resolution=1D&rangeStartDate={start}&rangeEndDate={end}"
                        "&isAdjust=1&currencyCode=NPR")


# ----------------------------------------------------------------- helpers
def to_float(value):
    """'1,234.50', ' 9.4 ', 9.4, None, '--' -> float or None."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return None if (isinstance(value, float) and math.isnan(value)) else float(value)
    text = str(value).replace(",", "").replace("%", "").strip()
    if text in {"", "-", "--", "N/A", "null"}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def utc_iso_to_npt_date(value):
    """NepseAlpha stores dates as '2026-11-26T18:15:00.000000Z' (midnight NPT)."""
    if not value:
        return None
    try:
        text = re.sub(r"\.(\d{6})\d*", r".\1", str(value).replace("Z", "+00:00"))
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(NPT).date().isoformat()
    except ValueError:
        return str(value)[:10]


def norm_type(t):
    t = str(t or "").lower().replace("-", " ").strip()
    if t in ("close end", "closed end", "-1"):
        return "Closed End"
    if t in ("open end", "1"):
        return "Open End"
    return None


# ----------------------------------------------------------------- NAV sources
def parse_nepsealpha_navs(page_html: str) -> dict:
    """NepseAlpha /mutual-fund-navs is an Inertia.js page: the data is JSON in the
    data-page attribute of #nepse_app_content, under props.navs_trends."""
    m = re.search(r'id="nepse_app_content"[^>]*data-page="([^"]*)"', page_html) or \
        re.search(r'data-page="([^"]*)"', page_html)
    if not m:
        raise ValueError("NepseAlpha: data-page attribute not found (layout changed?)")
    props = json.loads(html_lib.unescape(m.group(1))).get("props", {})
    rows = props.get("navs_trends")
    if not isinstance(rows, list):
        rows = next((v for v in props.values()
                     if isinstance(v, list) and v and isinstance(v[0], dict) and "weekly_nav" in v[0]), None)
    if not rows:
        raise ValueError("NepseAlpha: navs_trends list not found")
    out = {}
    for r in rows:
        sym = (r.get("symbol") or "").strip().upper()
        typ = norm_type(r.get("type"))
        if not sym or not typ:
            continue
        paid = to_float(r.get("total_paid_up"))
        navs = []
        if to_float(r.get("weekly_nav")) and r.get("created_at"):
            navs.append((utc_iso_to_npt_date(r["created_at"]), to_float(r["weekly_nav"])))
        if to_float(r.get("monthly_nav")) and r.get("monthly_nav_date"):
            navs.append((utc_iso_to_npt_date(r["monthly_nav_date"]), to_float(r["monthly_nav"])))
        out[sym] = {
            "symbol": sym, "name": (r.get("name") or "").strip(), "type": typ,
            "maturity": utc_iso_to_npt_date(r.get("date_of_maturity")),
            "units": paid / 10 if paid else None, "navs": navs,
            "meta": {"expense_ratio": to_float(r.get("expense_ratio")), "asset_stock": to_float(r.get("asset_stock_market")),
                     "asset_fixed": to_float(r.get("asset_fixed_income")), "asset_cash": to_float(r.get("asset_cash"))},
            "ltp_hint": to_float((r.get("latest_todayprice") or {}).get("today_price")),
        }
    if not out:
        raise ValueError("NepseAlpha: no funds parsed")
    return out


def parse_sharesansar_navs(json_text: str) -> dict:
    """ShareSansar /mutual-fund-navs DataTables JSON (needs X-Requested-With: XMLHttpRequest).
    type=-1 is closed-end, type=1 open-end. Weekly and daily NAVs carry AD dates."""
    payload = json.loads(json_text)
    rows = payload.get("data") if isinstance(payload, dict) else payload
    if not rows:
        raise ValueError("ShareSansar NAV: empty data")
    out = {}
    for r in rows:
        sym = (r.get("symbol") or "").strip().upper()
        if not sym:
            continue
        navs = []
        for v, dt in (("weekly_nav_price", "weekly_date"), ("daily_nav_price", "daily_date")):
            if to_float(r.get(v)) and r.get(dt) and re.match(r"\d{4}-\d\d-\d\d", str(r[dt])):
                navs.append((str(r[dt])[:10], to_float(r[v])))
        size = to_float(r.get("fund_size"))
        out[sym] = {"symbol": sym, "name": (r.get("companyname") or "").strip(), "type": norm_type(r.get("type")),
                    "maturity": (r.get("maturity_date") or None), "units": size / 10 if size else None,
                    "navs": navs, "ltp_hint": to_float(r.get("close"))}
    return out


# ----------------------------------------------------------------- price sources
def parse_sharesansar_live(page_html: str) -> dict:
    """ShareSansar /live-trading, table#headFixed. After the close it keeps showing the
    last session, with its 'as of' time in #dDate."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(page_html, "lxml")
    table = soup.find("table", id="headFixed")
    if table is None:
        raise ValueError("ShareSansar live: table#headFixed not found (layout changed?)")
    headers = [th.get_text(strip=True).lower() for th in table.select("thead th")]

    def col(*names):
        return next((i for n in names for i, h in enumerate(headers) if h == n), None)

    idx = {"symbol": col("symbol"), "ltp": col("ltp"), "volume": col("volume", "vol"),
           "prev_close": col("prev. close", "prev close")}
    if idx["symbol"] is None or idx["ltp"] is None:
        raise ValueError(f"ShareSansar live: unexpected headers {headers}")
    prices = {}
    for tr in table.select("tbody tr"):
        cells = [td.get_text(strip=True) for td in tr.find_all("td")]
        if len(cells) <= idx["ltp"]:
            continue
        rec = {k: to_float(cells[i]) for k, i in idx.items() if i is not None and k != "symbol" and i < len(cells)}
        if rec.get("ltp") is not None:
            prices[cells[idx["symbol"]].upper()] = rec
    d = soup.find(id="dDate")
    as_of = d.get_text(strip=True) if d else None
    return {"prices": prices, "as_of": as_of or None}


def parse_nepsealpha_live(json_text: str) -> dict:
    """NepseAlpha /live-prices?symbols=A,B -> {"is_live": bool, "prices": {SYM: {...}|null}}"""
    payload = json.loads(json_text)
    prices, times = {}, []
    for sym, rec in (payload.get("prices") or {}).items():
        if not rec or to_float(rec.get("ltp")) is None:
            continue
        prices[sym.upper()] = {"ltp": to_float(rec.get("ltp")), "volume": to_float(rec.get("volume")),
                               "time": rec.get("time")}
        if rec.get("time"):
            times.append(rec["time"])
    return {"prices": prices, "as_of": max(times) if times else None}


def parse_nepse_live(rows) -> dict:
    """Nepse().getLiveMarket() from the `nepse` package (nepalstock.com)."""
    prices, times = {}, []
    for r in rows or []:
        sym = (r.get("symbol") or "").strip().upper()
        ltp = to_float(r.get("lastTradedPrice") or r.get("ltp"))
        if not sym or ltp is None:
            continue
        t = r.get("lastUpdatedDateTime") or r.get("lastTradedTime")
        prices[sym] = {"ltp": ltp, "volume": to_float(r.get("totalTradeQuantity")), "time": t}
        if t:
            times.append(str(t))
    return {"prices": prices, "as_of": max(times) if times else None}


def parse_nepse_index(rows) -> tuple[str | None, float | None]:
    """Nepse().getNepseIndex(): list of index dicts; pick 'NEPSE Index'."""
    for r in rows or []:
        name = str(r.get("index") or r.get("indexName") or "").lower()
        if "nepse" in name and "sensitive" not in name and "float" not in name:
            v = to_float(r.get("currentValue") or r.get("close") or r.get("closingValue"))
            t = r.get("generatedTime") or r.get("businessDate") or r.get("asOf")
            return (str(t)[:10] if t else None), v
    return None, None


def parse_merolagani_chart(json_text: str) -> list[tuple[str, float]]:
    """Merolagani TechnicalChartHandler (TradingView style): {"s":"ok","t":[epoch],"c":[close]}.
    Timestamps are read in Nepal time, so a bar stamped at midnight NPT keeps its own date."""
    p = json.loads(json_text)
    if p.get("s") not in ("ok", None) or not p.get("t"):
        return []
    out = []
    for t, c in zip(p["t"], p.get("c", [])):
        v = to_float(c)
        if v:
            out.append((datetime.fromtimestamp(int(t), NPT).date().isoformat(), v))
    return out


# ----------------------------------------------------------------- HTTP
class Http:
    """curl_cffi impersonates Chrome's TLS fingerprint, which gets past the basic
    Cloudflare checks these sites use. Falls back to plain requests."""

    def __init__(self):
        try:
            from curl_cffi import requests as cr
            self.s, self.kind = cr.Session(impersonate="chrome"), "curl_cffi"
        except Exception:  # pragma: no cover
            import requests
            self.s, self.kind = requests.Session(), "requests"
        self.s.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                                             "(KHTML, like Gecko) Chrome/131.0 Safari/537.36",
                               "Accept-Language": "en-US,en;q=0.9"})

    def get(self, url, *, headers=None, referer=None, tries=3, timeout=30) -> str:
        h = dict(headers or {})
        if referer:
            h["Referer"] = referer
        last = None
        for attempt in range(1, tries + 1):
            try:
                r = self.s.get(url, headers=h, timeout=timeout)
                if r.status_code == 200 and r.text:
                    if "Just a moment" in r.text[:2000] and "cf-" in r.text[:5000]:
                        raise RuntimeError("Cloudflare challenge page")
                    return r.text
                raise RuntimeError(f"HTTP {r.status_code}")
            except Exception as e:  # noqa: BLE001
                last = e
                log.warning("GET %s failed (attempt %d/%d): %s", url, attempt, tries, e)
                time.sleep(2 * attempt)
        raise RuntimeError(f"{url.split('?')[0]}: {last}")


class OfflineHttp:
    """Serves saved pages instead of the network (tests)."""

    MAP = {"nepsealpha.com/mutual-fund-navs": "nepsealpha_mutual_fund_navs.html",
           "nepsealpha.com/live-prices": "nepsealpha_live_prices.json",
           "sharesansar.com/mutual-fund-navs": "sharesansar_mf_navs.json",
           "sharesansar.com/live-trading": "sharesansar_live_trading.html",
           "merolagani.com/handlers": "merolagani_chart.json"}

    def __init__(self, folder):
        self.f, self.kind = Path(folder), "offline"

    def get(self, url, **_):
        for key, name in self.MAP.items():
            if key in url and (self.f / name).exists():
                if key == "sharesansar.com/mutual-fund-navs" and "type=1" in url and "type=-1" not in url:
                    raise RuntimeError("offline: no open-end fixture")
                return (self.f / name).read_text(encoding="utf-8")
        raise RuntimeError(f"offline: no fixture for {url}")
