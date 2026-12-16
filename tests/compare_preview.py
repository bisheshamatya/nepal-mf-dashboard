"""Compare a fresh build with the Dec 14 preview, field by field."""
import json, sys, collections
A, B = sys.argv[1], sys.argv[2]
sa, sb = json.load(open(A + "/summary.json")), json.load(open(B + "/summary.json"))
mism = collections.Counter(); ex = {}
def cmp(path, x, y, tol=2e-6):
    if isinstance(x, dict) and isinstance(y, dict):
        for k in x:
            if k in ("path", "series", "source"): continue
            cmp(path + "." + k, x[k], y.get(k, "MISSING"), tol)
        return
    if isinstance(x, (int, float)) and isinstance(y, (int, float)) and not isinstance(x, bool):
        ok = abs(x - y) <= tol * max(1, abs(x))
    else:
        ok = x == y
    if not ok:
        key = ".".join(p for p in path.split(".")[1:] if not p.isupper()) ; mism[key] += 1; ex.setdefault(key, (path, x, y))
fb = {f["symbol"]: f for f in sb["funds"]}
for f in sa["funds"]:
    cmp(f["symbol"] + ".row", f, fb[f["symbol"]])
    da = json.load(open(f"{A}/funds/{f['symbol']}.json")); db = json.load(open(f"{B}/funds/{f['symbol']}.json"))
    for k in ("periods", "price_periods", "risk", "sip", "sip_nepse", "lump", "price_sip"):
        cmp(f["symbol"] + "." + k, da[k], db[k])
    for k in ("calendar", "fiscal"):
        for x, y in zip(da[k], db[k]): cmp(f["symbol"] + "." + k, {kk: v for kk, v in x.items() if kk != "partial"}, y)
        if len(da[k]) != len(db[k]): mism[k + ".len"] += 1
    for k in ("rolling_1y", "rolling_3y"):
        ra, rb = {r[0]: r for r in da[k]["series"]}, {r[0]: r for r in db[k]["series"]}
        common = set(ra) & set(rb)
        if set(ra) != set(rb): mism[k + ".dates"] += 1; ex.setdefault(k + ".dates", f["symbol"])
        bad = [d for d in common if abs(ra[d][1] - rb[d][1]) > 1e-5]
        if bad: mism[k + ".fund"] += 1; ex.setdefault(k + ".fund", (f["symbol"], ra[min(bad)], rb[min(bad)]))
    for k in ("tr_index", "nav", "price", "discount_history", "div_events"):
        if k == "div_events":
            if [(e["ex_date"], e["cash"], e["bonus"]) for e in da[k]] != [(e["ex_date"], e["cash"], e["bonus"]) for e in db[k]]: mism[k] += 1; ex.setdefault(k, f["symbol"])
            continue
        xa = dict(map(tuple, da[k])); xb = dict(map(tuple, db[k]))
        if set(xa) - set(xb) or any(abs(xa[d] - xb[d]) > 1e-4 for d in xa if d in xb): mism[k] += 1; ex.setdefault(k, f["symbol"])
for k in ("aum", "counts", "nepse", "latest", "fiscal_year"):
    if json.dumps(sa[k], sort_keys=True) != json.dumps(sb[k], sort_keys=True): print("summary", k, sa[k], sb[k])
for k, n in sorted(mism.items(), key=lambda x: -x[1]): print(f"{n:3d}  {k:35s} {ex.get(k)}")
