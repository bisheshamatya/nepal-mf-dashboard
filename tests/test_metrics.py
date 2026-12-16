"""Checks of the return maths against hand-worked figures and the Dec 14 preview."""
import csv
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import metrics as M  # noqa: E402

DATA = ROOT / "data"


def series(symbol, upto):
    rows = [(r["date"], float(r["nav"])) for r in csv.DictReader(open(DATA / "nav_history.csv"))
            if r["symbol"] == symbol and r["date"] <= upto]
    return M.Series(rows)


def dividends(symbol):
    return [{"fy": r["fy"], "cash_pct": float(r["cash_pct"] or 0), "bonus_pct": float(r["bonus_pct"] or 0),
             "announced": r["announced"] or None, "book_closure": r["book_closure"] or None}
            for r in csv.DictReader(open(DATA / "dividends.csv")) if r["symbol"] == symbol]


def nepse(upto):
    return M.Series([(r["date"], float(r["close"])) for r in csv.DictReader(open(DATA / "nepse_index.csv")) if r["date"] <= upto])


def test_xirr_simple():
    # 1000 in, 1100 back exactly one year later = 10%
    assert M.xirr([["2024-01-01", -1000], ["2024-12-31", 1100]]) == pytest.approx(0.10, abs=1e-6)


def test_psis_sip_matches_spec():
    nav = series("PSIS", "2026-12-06")
    s = M.run_sip(nav, nav, [], "2025-07-01", "2026-12-06")
    assert s["instalments"] == 17
    assert s["units"] == pytest.approx(1626.708278, abs=1e-5)
    assert s["xirr"] == pytest.approx(0.2267, abs=1e-4)
    assert s["value"] == pytest.approx(19797.04, abs=0.01)


def test_sef_dividend_20pct_on_book_closure():
    nav = series("SEF", "2026-11-27")
    ev = M.dividend_events(dividends("SEF"), nav)
    e = [x for x in ev if x["ex_date"] == "2025-08-22"]
    assert e and e[0]["cash"] == pytest.approx(2.0)  # 20% of NRs. 10 par
    tr = M.total_return_index(nav, ev)
    before = nav.on_or_before("2025-08-21")
    after = nav.on_or_before("2025-08-22")
    expect = (after[1] + 2.0) / before[1]
    assert tr.on_or_before("2025-08-22")[1] / tr.on_or_before(before[0])[1] == pytest.approx(expect)


def test_sef_periods_match_preview():
    nav = series("SEF", "2026-11-27")
    tr = M.total_return_index(nav, M.dividend_events(dividends("SEF"), nav))
    p = M.all_periods(tr, nepse("2026-12-11"), "2026-11-27")
    assert p["1y"]["ret"] == pytest.approx(0.12083, abs=1e-6)
    assert p["3y"]["ret"] == pytest.approx(0.119466, abs=1e-6)
    assert p["inception"]["ret"] == pytest.approx(0.086113, abs=1e-6)
    assert p["ytd"]["ret"] == pytest.approx(0.028382, abs=1e-6)
    assert not p["6m"]["annualised"] and p["1y"]["annualised"]


def test_under_one_year_not_annualised():
    tr = M.Series([("2026-01-01", 10.0), ("2026-07-01", 11.0)])
    p = M.period_return(tr, "inception")
    assert p["annualised"] is False and p["ret"] == pytest.approx(0.1)
    assert M.period_return(tr, "1y") is None


def test_fiscal_year_start():
    assert M.SHRAWAN_1[2083] == "2026-07-17"
    assert M.fy_label(M.fiscal_year_of("2026-12-16")) == "2083/84"
    assert M.fy_label(M.fiscal_year_of("2026-07-16")) == "2082/83"


def test_estimated_ex_date_uses_largest_nav_fall():
    nav = M.Series([("2024-07-19", 11.2), ("2024-07-26", 11.4), ("2024-08-02", 10.55), ("2024-08-09", 10.53)])
    ev = M.dividend_events([{"fy": "2080/2081", "cash_pct": 10, "bonus_pct": None,
                             "announced": "2024-08-01", "book_closure": None}], nav)
    assert ev == [{"ex_date": "2024-08-02", "cash": 1.0, "bonus": 0.0, "source": "estimated"}]


def test_industry_index_weights_by_aum():
    from metrics import Series, industry_index
    days = ["2026-01-02", "2026-01-09", "2026-01-16"]
    a = Series(list(zip(days, [10.0, 11.0, 11.0])))       # +10% in week 1
    b = Series(list(zip(days, [10.0, 10.0, 12.0])))       # +20% in week 2
    c = Series(list(zip(days, [10.0, 10.0, 10.0])))
    idx, cnt = industry_index([(a, a, 300), (b, b, 100), (c, c, 100)], weekly_min_funds=1)
    assert idx[0] == ("2026-01-02", 100.0)
    # week 1: (300*10% + 0 + 0) / 500 = 6%; week 2: weights 300*11, 100*10, 100*10 -> 200/5300
    assert abs(idx[1][1] - 106.0) < 1e-3
    assert abs(idx[2][1] - 106.0 * (1 + 0.2 * 1000 / 5300)) < 1e-3
    assert [n for _, n in cnt] == [3, 3]
