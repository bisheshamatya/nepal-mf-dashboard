"""Fetch new NAVs, prices and the NEPSE index, and append them to the CSV files in /data.

Usage:
  python scripts/update.py --mode all      # NAVs, closing prices, NEPSE, live prices
  python scripts/update.py --mode nav      # NAVs only
  python scripts/update.py --mode prices   # closing prices and NEPSE (after 15:00 on trading days)
  python scripts/update.py --mode live     # live prices only (during market hours)
  python scripts/update.py --mode all --offline tests/fixtures --now "2026-12-10 15:30"

Every source is optional: if one fails, the others still run, the failure is written to
data/source_status.json and the website keeps showing the last good data.
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sources as S  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
log = logging.getLogger("mf")

TRADING_WEEKDAYS = {6, 0, 1, 2, 3}  # Sunday to Thursday (Python: Monday = 0)
NAV_JUMP_LIMIT = 0.25               # a NAV that moves more than 25% in one step is quarantined


# ----------------------------------------------------------------- CSV helpers
def read_csv(p: Path):
    if not p.exists():
        return []
    with open(p, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write_csv(p: Path, header, rows):
    with open(p, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=header, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


class Status:
    def __init__(self, path: Path, now: str):
        self.path, self.now = path, now
        self.data = json.loads(path.read_text()) if path.exists() else {}

    def record(self, name, ok, note="", rows=0):
        e = self.data.setdefault(name, {})
        e.update(last_attempt=self.now, ok=bool(ok), note=str(note)[:300], rows_added=rows)
        if ok:
            e["last_success"] = self.now
        log.info("%-22s %s %s (%d rows)", name, "ok" if ok else "FAILED", note, rows)

    def save(self):
        self.path.write_text(json.dumps(self.data, indent=2))


def attempt(status, name, fn):
    try:
        return fn()
    except Exception as e:  # noqa: BLE001
        status.record(name, False, e)
        return None


# ----------------------------------------------------------------- NAVs

def fetch_sharesansar_navs(http, typ: str) -> dict:
    """ShareSansar serves at most 50 rows a page (asking for more gets HTTP 202), so page through."""
    out = {}
    for start in range(0, 200, 50):
        page = S.parse_sharesansar_navs(
            http.get(S.SHARESANSAR_NAV_URL.format(type=typ, start=start),
                     headers={"X-Requested-With": "XMLHttpRequest", "Accept": "application/json"},
                     referer="https://www.sharesansar.com/mutual-fund-navs"))
        new = {k: v for k, v in page.items() if k not in out}
        out.update(new)
        if len(page) < 50 or not new:
            break
    return out


def guess_manager(name: str, funds) -> str:
    """A new fund usually shares its first two words with the manager's other funds
    (for example NIC Asia ...). Use that manager only when it is the single match."""
    key = " ".join((name or "").lower().split()[:2])
    if not key:
        return ""
    found = {f["manager"] for f in funds if f.get("manager") and " ".join(f["name"].lower().split()[:2]) == key}
    return found.pop() if len(found) == 1 else ""

def update_navs(http, data: Path, status: Status, today: str):
    na = attempt(status, "nepsealpha_nav", lambda: S.parse_nepsealpha_navs(http.get(S.NEPSEALPHA_NAV_URL)))
    ss = {}
    for typ in ("-1", "1"):
        got = attempt(status, "sharesansar_nav",
                      lambda: fetch_sharesansar_navs(http, typ))
        if got:
            for v in got.values():
                v["type"] = v["type"] or ("Closed End" if typ == "-1" else "Open End")
            ss.update(got)
    if not na and not ss:
        return

    funds = read_csv(data / "funds.csv")
    known = {f["symbol"]: f for f in funds}
    nav_rows = read_csv(data / "nav_history.csv")
    have = {(r["symbol"], r["date"]) for r in nav_rows}
    last = {}
    for r in sorted(nav_rows, key=lambda r: r["date"]):
        last[r["symbol"]] = (r["date"], float(r["nav"]))
    quarantine = read_csv(data / "quarantine_nav.csv")
    added = {"nepsealpha_nav": 0, "sharesansar_nav": 0}

    def add_nav(sym, dt, v, source):
        if not dt or not v or dt > today or (sym, dt) in have:
            return
        prev = last.get(sym)
        if prev and dt > prev[0] and abs(v / prev[1] - 1) > NAV_JUMP_LIMIT:
            quarantine.append({"symbol": sym, "date": dt, "nav": v, "source": source,
                               "reason": f"moved {v / prev[1] - 1:+.0%} from {prev[1]} on {prev[0]}"})
            return
        nav_rows.append({"symbol": sym, "date": dt, "nav": v})
        have.add((sym, dt))
        if not prev or dt > prev[0]:
            last[sym] = (dt, v)
        added["nepsealpha_nav" if source == "NepseAlpha" else "sharesansar_nav"] += 1

    meta = {r["symbol"]: r for r in read_csv(data / "fund_meta.csv")}
    for src_name, src in (("NepseAlpha", na or {}), ("ShareSansar", ss)):
        for sym, r in src.items():
            if sym not in known:
                if not r.get("type"):
                    continue
                # New fund: closed-end schemes run 10 years, so inception = maturity minus 10 years.
                inc = None
                if r["type"] == "Closed End" and r.get("maturity"):
                    m = datetime.fromisoformat(r["maturity"][:10])
                    inc = (m.replace(year=m.year - 10) + timedelta(days=1)).date().isoformat()
                first_nav = min((d for d, _ in r["navs"]), default=today)
                known[sym] = {"symbol": sym, "name": r["name"], "type": r["type"], "manager": guess_manager(r["name"], funds), "website": "",
                              "inception": inc or first_nav, "maturity": (r.get("maturity") or "")[:10], "units": r.get("units") or ""}
                funds.append(known[sym])
                log.info("New fund added: %s %s", sym, r["name"])
            if r.get("units"):
                known[sym]["units"] = round(r["units"], 2)
            if not known[sym].get("maturity") and r.get("maturity"):
                known[sym]["maturity"] = r["maturity"][:10]
            for dt, v in r["navs"]:
                add_nav(sym, dt, v, src_name)
            if r.get("meta") and any(v is not None for v in r["meta"].values()):
                meta[sym] = {"symbol": sym, **r["meta"]}

    nav_rows.sort(key=lambda r: (r["symbol"], r["date"]))
    write_csv(data / "nav_history.csv", ["symbol", "date", "nav"], nav_rows)
    write_csv(data / "funds.csv", ["symbol", "name", "type", "manager", "website", "inception", "maturity", "units"], funds)
    write_csv(data / "fund_meta.csv", ["symbol", "expense_ratio", "asset_stock", "asset_fixed", "asset_cash"], meta.values())
    write_csv(data / "quarantine_nav.csv", ["symbol", "date", "nav", "source", "reason"], quarantine)
    if na:
        status.record("nepsealpha_nav", True, f"{len(na)} funds", added["nepsealpha_nav"])
    if ss:
        status.record("sharesansar_nav", True, f"{len(ss)} funds", added["sharesansar_nav"])


# ----------------------------------------------------------------- prices
def fetch_live(http, status: Status, symbols, offline):
    """Returns [(source_name, parsed)] in priority order."""
    out = []
    ss = attempt(status, "sharesansar_live", lambda: S.parse_sharesansar_live(http.get(S.SHARESANSAR_LIVE_URL)))
    if ss and ss["prices"]:
        status.record("sharesansar_live", True, f"as of {ss['as_of']}", len(ss["prices"]))
        out.append(("ShareSansar", ss))
    na = attempt(status, "nepsealpha_live", lambda: S.parse_nepsealpha_live(http.get(
        S.NEPSEALPHA_LIVE_URL.format(symbols=",".join(sorted(symbols))),
        headers={"X-Requested-With": "XMLHttpRequest"}, referer=S.NEPSEALPHA_NAV_URL)))
    if na and na["prices"]:
        status.record("nepsealpha_live", True, f"as of {na['as_of']}", len(na["prices"]))
        out.append(("NepseAlpha", na))
    if not offline:
        def nepse_live():
            from nepse import Nepse
            n = Nepse()
            n.setTLSVerification(False)  # nepalstock.com serves an incomplete certificate chain
            return S.parse_nepse_live(n.getLiveMarket())
        ns = attempt(status, "nepalstock_live", nepse_live)
        if ns and ns["prices"]:
            status.record("nepalstock_live", True, f"as of {ns['as_of']}", len(ns["prices"]))
            out.append(("nepalstock.com", ns))
    return out


def update_live(live_results, data: Path, symbols, now: str):
    rows = {r["symbol"]: r for r in read_csv(data / "live_prices.csv")}
    n = 0
    for sym in symbols:
        for name, res in live_results:
            rec = res["prices"].get(sym)
            if rec and rec.get("ltp"):
                t = rec.get("time") or res.get("as_of") or now
                rows[sym] = {"symbol": sym, "ltp": rec["ltp"], "time": str(t)[:16], "source": name}
                n += 1
                break
    write_csv(data / "live_prices.csv", ["symbol", "ltp", "time", "source"], sorted(rows.values(), key=lambda r: r["symbol"]))
    return n


def update_closes(http, live_results, data: Path, status: Status, symbols, today: str, backfill_days: int, offline):
    """Daily closes for the funds and the NEPSE index."""
    px = read_csv(data / "prices_daily.csv")
    have = {(r["symbol"], r["date"]) for r in px}
    added = 0

    # 1) The session that just closed, from the live pages (only symbols that traded that day).
    for name, res in live_results:
        session = str(res.get("as_of") or "")[:10]
        if not session or session > today:
            continue
        for sym in symbols:
            rec = res["prices"].get(sym)
            if not rec or not rec.get("ltp"):
                continue
            traded_on = str(rec.get("time") or session)[:10]
            if rec.get("volume") == 0 or traded_on != session or (sym, session) in have:
                continue
            px.append({"symbol": sym, "date": session, "close": rec["ltp"]})
            have.add((sym, session))
            added += 1

    # 2) Merolagani daily history fills any gaps from the last few weeks.
    end = datetime.fromisoformat(today)
    start = end - timedelta(days=backfill_days)
    mero_ok = mero_rows = fails = 0
    last_err = None
    nep = read_csv(data / "nepse_index.csv")
    nep_have = {r["date"] for r in nep}
    for sym in ["NEPSE"] + sorted(symbols):
        if fails >= 3 and not mero_ok:
            break  # the site is not answering; do not hammer it
        url = S.MEROLAGANI_CHART_URL.format(symbol=sym, start=int(start.timestamp()), end=int(end.timestamp()) + 86400)
        try:
            bars = S.parse_merolagani_chart(http.get(url, tries=2, referer="https://merolagani.com/"))
        except Exception as e:  # noqa: BLE001
            fails, last_err = fails + 1, e
            continue
        mero_ok += 1
        for dt, v in bars:
            if dt > today:
                continue
            if sym == "NEPSE":
                if dt not in nep_have:
                    nep.append({"date": dt, "close": v})
                    nep_have.add(dt)
                    mero_rows += 1
            elif (sym, dt) not in have:
                px.append({"symbol": sym, "date": dt, "close": v})
                have.add((sym, dt))
                mero_rows += 1
    if not mero_ok:
        status.record("merolagani_history", False, last_err or "no symbols")
    if mero_ok:
        status.record("merolagani_history", True, f"{mero_ok} symbols", mero_rows)

    # 3) NEPSE index close from nepalstock.com if Merolagani did not have today.
    if today not in nep_have and not offline:
        def nepse_index():
            from nepse import Nepse
            n = Nepse()
            n.setTLSVerification(False)
            return S.parse_nepse_index(n.getNepseIndex())
        got = attempt(status, "nepalstock_index", nepse_index)
        if got and got[1]:
            dt = got[0] or today
            if dt not in nep_have and dt <= today:
                nep.append({"date": dt, "close": got[1]})
                status.record("nepalstock_index", True, f"{dt} {got[1]}", 1)

    px.sort(key=lambda r: (r["symbol"], r["date"]))
    nep.sort(key=lambda r: r["date"])
    write_csv(data / "prices_daily.csv", ["symbol", "date", "close"], px)
    write_csv(data / "nepse_index.csv", ["date", "close"], nep)
    return added + mero_rows


# ----------------------------------------------------------------- main
def run(mode: str, data: Path, offline: str | None, now: datetime, backfill_days: int):
    now_s = now.strftime("%Y-%m-%d %H:%M")
    today = now.date().isoformat()
    http = S.OfflineHttp(offline) if offline else S.Http()
    status = Status(data / "source_status.json", now_s)
    log.info("Update (%s) at %s NPT using %s", mode, now_s, http.kind)

    if mode in ("all", "nav"):
        update_navs(http, data, status, today)

    funds = read_csv(data / "funds.csv")
    active = [f["symbol"] for f in funds if not (f["type"] == "Closed End" and f.get("maturity") and f["maturity"] < today)]
    if mode in ("all", "prices", "live"):
        live = fetch_live(http, status, active, offline)
        if live:
            update_live(live, data, active, now_s)
        if mode in ("all", "prices"):
            update_closes(http, live, data, status, active, today, backfill_days, offline)
    status.save()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="all", choices=["all", "nav", "prices", "live", "none"])
    ap.add_argument("--data", default=str(ROOT / "data"))
    ap.add_argument("--offline", help="folder of saved pages to use instead of the network")
    ap.add_argument("--now", help="pretend Nepal time, e.g. '2026-12-10 15:30'")
    ap.add_argument("--backfill-days", type=int, default=30)
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    now = datetime.fromisoformat(a.now).replace(tzinfo=S.NPT) if a.now else datetime.now(S.NPT)
    if a.mode != "none":
        run(a.mode, Path(a.data), a.offline, now, a.backfill_days)


if __name__ == "__main__":
    main()
