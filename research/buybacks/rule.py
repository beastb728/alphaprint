"""Candidate buyback / open-offer rules, picked from 2020-23 cuts (analyse.py), scored on both
periods against matched peers and against all stocks after costs; plus the tender-offer
acceptance-ratio arithmetic.

Usage: python rule.py matched.parquet
"""

import sys

import numpy as np
import pandas as pd

from alphaprint.backtest.event_study import clustered_mean

df = pd.read_parquet(sys.argv[1])
df["t0"] = pd.to_datetime(df["t0"])
for c in ["mar_5", "mar_20", "mar_60", "ar_5", "ar_20", "ar_60", "mwin_na", "win_na", "mgap"]:
    df[c] = df[c].clip(df[c].quantile(0.01), df[c].quantile(0.99))
liq = df["median_value"] >= 1e7
k = df["kind"]
rules = {
    # (mask, horizon column suffix): 5 = 5 sessions, 20, 60, "na" = exit at the close before approval
    "Buyback first news, all (comparison)": (k == "bb_first", "60"),
    "Buyback first news, >=1Cr/day": (liq & (k == "bb_first"), "60"),
    "Buyback first news, >=1Cr/day, 5d": (liq & (k == "bb_first"), "5"),
    "A: board notice, >=1Cr/day, 5d": (liq & (k == "bb_notice"), "5"),
    "B: board notice, >=1Cr/day, exit before approval": (liq & (k == "bb_notice"), "na"),
    "C: board notice, all, exit before approval": ((k == "bb_notice"), "na"),
    "Open offer PA, all (comparison)": (k == "oo_pa", "60"),
    "Open offer PA, >=1Cr/day": (liq & (k == "oo_pa"), "60"),
    "D: open offer PA, control (Reg 4), 5d": ((k == "oo_pa") & (df["reg"] == "control (Reg 4)"), "5"),
    "E: open offer PA, company <500Cr, 60d": ((k == "oo_pa") & (df["cap_b"] == 0), "60"),
    "E': E, entry day not circuit-locked": ((k == "oo_pa") & (df["cap_b"] == 0) & ~df["locked0"],
                                            "60"),
}


def fmt(g, col):
    m = g[[col, "t0"]].dropna()
    if len(m) < 3:
        return ""
    c = clustered_mean(m[col].tolist(), m["t0"].tolist())
    return f"{c['mean'] * 100:+.2f}% ({c['t']:+.1f})"


rows = []
for name, (mask, h) in rules.items():
    for per, pm, months in (("2020-23", df.t0 < "2024", 48), ("2024-26", df.t0 >= "2024", 36)):
        g = df[mask & pm]
        if h == "na":
            # all-stocks benchmark is not stored for this window: report raw minus cost
            mc, ac = "mwin_na", "win_na"
        else:
            mc, ac = f"mar_{h}", f"ar_{h}"
        g = g.assign(mnet=g[mc] - g["cost"], anet=g[ac] - g["cost"])
        rows.append({
            "rule": name, "period": per, "n": len(g), "per_year": round(len(g) / months * 12),
            "hold": h, "gap (missed)": fmt(g, "mgap"), "vs peers": fmt(g, mc),
            "median": f"{g[mc].median() * 100:+.1f}%" if g[mc].notna().any() else "",
            "vs peers net": fmt(g, "mnet"),
            ("raw net" if h == "na" else "vs all net"): fmt(g, "anet"),
            "cost": f"{g['cost'].mean() * 100:.2f}%",
        })
pd.set_option("display.width", 260)
pd.set_option("display.max_columns", 30)
print(pd.DataFrame(rows).fillna("").to_string(index=False))

# ---------- tender offers: what acceptance ratio would make the trade pay? ----------
# Buy at the next open after the first news (price E), tender everything. A fraction a is
# accepted at the buyback price P; the rest is sold at the open 20 sessions after the
# ex-date (X). Return = a*(P/E-1) + (1-a)*(X/E-1). Price only, ignores the ~2-3 week wait
# for settlement of the accepted shares and the Rs 2 lakh small-shareholder cap.
t = df[(k == "bb_first") & (df["bb_type"] == "tender") & df["premium"].notna()
       & df["cap_ex20"].notna()].copy()
t["p_over_e"] = (1 + t["premium"]) / (1 + t["gap"]) - 1  # buyback price over entry price
t["x_over_e"] = t["cap_ex20"]
print("\ntender, first news, price known:", len(t), "events")
for per, pm in (("2020-23", t.t0 < "2024"), ("2024-26", t.t0 >= "2024"), ("all", t.t0.notna())):
    g = t[pm]
    if len(g) < 3:
        continue
    out = {"period": per, "n": len(g), "premium vs pre-close": f"{g['premium'].median()*100:.0f}%",
           "P over entry": f"{g['p_over_e'].median()*100:.0f}%",
           "unsold part to ex+20": fmt(g, "x_over_e"), "cost": f"{g['cost'].mean()*100:.2f}%"}
    for a in (0.1, 0.25, 0.5, 1.0):
        g = g.assign(r=a * g["p_over_e"] + (1 - a) * g["x_over_e"] - g["cost"])
        out[f"a={a:.0%} net"] = fmt(g, "r")
    be = (-(g["x_over_e"] - g["cost"]) / (g["p_over_e"] - g["x_over_e"])).replace(
        [np.inf, -np.inf], np.nan)
    out["break-even a (median)"] = f"{be.median()*100:.0f}%"
    print(pd.Series(out).to_string(), "\n")

# ---------- robustness: buyback first news 60d by year ----------
bf = df[k == "bb_first"]
print("bb_first vs peers by year")
print(pd.DataFrame([{"year": y, "n": len(g), "gap": fmt(g, "mgap"), "5d": fmt(g, "mar_5"),
                     "60d": fmt(g, "mar_60")} for y, g in bf.groupby("year")]).to_string(index=False))
oo = df[(k == "oo_pa") & (df["cap_b"] == 0)]
print("\nopen offer PA <500Cr: events")
print(oo[["symbol", "t0", "reg", "locked0", "median_value", "mgap", "mar_5", "mar_60", "cost"]]
      .sort_values("t0").to_string(index=False))
