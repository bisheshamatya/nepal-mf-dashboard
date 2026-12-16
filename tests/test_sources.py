"""Parsers against saved pages, and an offline run of the updater."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures"
sys.path.insert(0, str(ROOT / "scripts"))
import sources as S  # noqa: E402


def test_nepsealpha_navs():
    out = S.parse_nepsealpha_navs((FIX / "nepsealpha_mutual_fund_navs.html").read_text())
    assert out["SEF"]["type"] == "Closed End" and out["SSIS"]["type"] == "Open End"
    assert ("2026-12-07", 11.11) in out["SSIS"]["navs"]  # 18:15 UTC is midnight in Nepal
    assert out["SEF"]["units"] == 150_000_000


def test_sharesansar_navs():
    out = S.parse_sharesansar_navs((FIX / "sharesansar_mf_navs.json").read_text())
    assert ("2026-11-27", 10.87) in out["SEF"]["navs"]


def test_live_pages():
    ss = S.parse_sharesansar_live((FIX / "sharesansar_live_trading.html").read_text())
    assert ss["as_of"].startswith("2026-12-10") and ss["prices"]["SEF"]["ltp"] > 0
    na = S.parse_nepsealpha_live((FIX / "nepsealpha_live_prices.json").read_text())
    assert na["prices"]["RSY2"]["ltp"] == 9.3


def test_merolagani_dates_are_nepal_dates():
    # 2026-12-10 00:00 NPT = 2026-12-09 18:15 UTC
    js = json.dumps({"s": "ok", "t": [1796840100], "c": [2601.35]})
    assert S.parse_merolagani_chart(js) == [("2026-12-10", 2601.35)]


def test_offline_update_and_build(tmp_path):
    data = tmp_path / "data"
    shutil.copytree(ROOT / "data", data)
    py = sys.executable
    subprocess.run([py, str(ROOT / "scripts/update.py"), "--mode", "all", "--data", str(data),
                    "--offline", str(FIX), "--now", "2026-12-10 15:30"], check=True)
    st = json.loads((data / "source_status.json").read_text())
    assert st["nepsealpha_nav"]["ok"] and st["sharesansar_live"]["ok"]
    out = tmp_path / "site"
    subprocess.run([py, str(ROOT / "scripts/build_site_data.py"), "--data", str(data), "--out", str(out),
                    "--today", "2026-12-10 15:30"], check=True, cwd=ROOT / "scripts")
    summ = json.loads((out / "summary.json").read_text())
    assert len(summ["funds"]) >= 77
    sef = json.loads((out / "funds" / "SEF.json").read_text())
    assert sef["fund"]["discount"] is not None and sef["sip"]["xirr"] is not None
