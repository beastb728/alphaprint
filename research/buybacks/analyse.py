"""Buyback and open-offer event tables: mean return against matched peers (m*) and against all
stocks after costs, date-clustered t in brackets, per period.

Usage: python analyse.py matched.parquet [period]
period: all | disc (2020-23) | hold (2024+) | both (default: prints disc then hold)
"""

import sys

import numpy as np
import pandas as pd

from alphaprint.backtest.event_study import clustered_mean

df0 = pd.read_parquet(sys.argv[1])
which = sys.argv[2] if len(sys.argv) > 2 else "both"
df0["t0"] = pd.to_datetime(df0["t0"])
H = (1, 5, 20, 60)
TRIM = [f"mar_{h}" for h in H] + ["ar_60", "mgap", "mrun20", "mwin_na", "mcap_ex", "mcap_ex20",
                                   "mexgap", "cap_ex", "cap_ex20"]
for c in TRIM:  # 1%/99% of all events: a few broken price chains give +1,000% "returns"
    df0[c] = df0[c].clip(df0[c].quantile(0.01), df0[c].quantile(0.99))
df0["net60"] = df0["ar_60"] - df0["cost"]
df0["mnet60"] = df0["mar_60"] - df0["cost"]
cut = pd.cut
df0["liq_b"] = np.where(df0["median_value"] >= 1e7, ">=1Cr/day", "<1Cr/day")
df0["mcap_b"] = cut(df0["cap_b"], [-1, 0, 1, 2, 3, 4],
                    labels=["<500Cr", "500-2kCr", "2k-10kCr", "10k-50kCr", ">50kCr"])
df0["prem_b"] = cut(df0["premium"], [-np.inf, 0.10, 0.20, 0.30, np.inf],
                    labels=["<10%", "10-20%", "20-30%", ">=30%"])
df0["gap_b"] = cut(df0["mgap"], [-np.inf, 0, 0.03, 0.08, np.inf],
                   labels=["gap<=0", "gap 0-3%", "gap 3-8%", "gap>8%"])
df0["run_b"] = cut(df0["mrun20"], [-np.inf, -0.05, 0.05, np.inf],
                   labels=["fell >5% vs peers", "flat", "rose >5% vs peers"])


def fmt(g, col):
    m = g[[col, "t0"]].dropna()
    if len(m) < 3:
        return ""
    c = clustered_mean(m[col].tolist(), m["t0"].tolist())
    return f"{c['mean'] * 100:+.2f}% ({c['t']:+.1f})"


def table(d, col):
    rows = []
    for k, g in d.groupby(col, observed=True):
        row = {col: k, "n": len(g), "run-up 20": fmt(g, "mrun20"), "gap": fmt(g, "mgap")}
        for h in H:
            row[f"peers{h}"] = fmt(g, f"mar_{h}")
        row["p60 med"] = f"{g['mar_60'].median() * 100:+.1f}%" if g["mar_60"].notna().any() else ""
        row["peers60 net"] = fmt(g, "mnet60")
        row["all60 net"] = fmt(g, "net60")
        row["cost"] = f"{g['cost'].mean() * 100:.2f}%"
        rows.append(row)
    return pd.DataFrame(rows)


def window_table(d, col, wins):
    rows = []
    for k, g in d.groupby(col, observed=True):
        row = {col: k, "n": len(g)}
        for name, c in wins:
            row[name] = fmt(g, c)
        rows.append(row)
    return pd.DataFrame(rows)


pd.set_option("display.width", 260)
pd.set_option("display.max_columns", 30)
periods = {"disc": ("2020-23", df0[df0["t0"] < "2024"]), "hold": ("2024-26", df0[df0["t0"] >= "2024"]),
           "all": ("2020-26", df0)}
run = ["disc", "hold"] if which == "both" else [which]
for p in run:
    label, df = periods[p]
    print(f"\n################ {label}: {len(df)} events ################\n")
    print(table(df, "kind").to_string(index=False), "\n")
    bf = df[df["kind"] == "bb_first"]
    for col in ["bb_type", "first_stage", "liq_b", "mcap_b", "gap_b", "run_b", "prem_b"]:
        print("bb_first by", col)
        print(table(bf, col).to_string(index=False), "\n")
    tl = bf[(bf["bb_type"] == "tender") & (bf["liq_b"] == ">=1Cr/day")]
    print("bb_first, tender, >=1Cr/day by premium")
    print(table(tl, "prem_b").to_string(index=False), "\n")
    print("bb_first, tender, >=1Cr/day by gap")
    print(table(tl, "gap_b").to_string(index=False), "\n")
    no = df[df["kind"] == "bb_notice"]
    print("notice -> approval window (pre-approval drift), by liquidity")
    print(window_table(no.assign(all="all"), "all", [("notice gap", "mgap"),
                                                      ("open->pre-approval", "mwin_na"),
                                                      ("raw", "win_na")]).to_string(index=False))
    print(window_table(no, "liq_b", [("notice gap", "mgap"), ("open->pre-approval", "mwin_na")])
          .to_string(index=False))
    print("sessions notice->approval median", no["na_sessions"].median(), "\n")
    for k in ("bb_first", "bb_approval"):
        tc = df[(df["kind"] == k) & df["mcap_ex"].notna()]
        print(f"tender capture from {k}: entry next open -> ex-date open / ex+20 (price only)")
        wins = [("to ex-date vs peers", "mcap_ex"), ("to ex-date raw", "cap_ex"),
                ("ex-date gap vs peers", "mexgap"), ("to ex+20 vs peers", "mcap_ex20"),
                ("to ex+20 raw", "cap_ex20")]
        print(window_table(tc.assign(all="all"), "all", wins).to_string(index=False))
        print(window_table(tc, "prem_b", wins).to_string(index=False))
        print(window_table(tc, "liq_b", wins).to_string(index=False))
        print("median sessions to ex-date", tc["ex_sessions"].median(), "\n")
    oo = df[df["kind"] == "oo_pa"]
    for col in ["reg", "liq_b", "mcap_b", "gap_b"]:
        print("oo_pa by", col)
        print(table(oo, col).to_string(index=False), "\n")

print("\n######## events per year (bb_first / oo_pa), all vs >=1Cr/day ########")
cnt = df0[df0["kind"].isin(["bb_first", "oo_pa"])].assign(liq=lambda x: x["median_value"] >= 1e7)
print(cnt.pivot_table(index="year", columns=["kind", "liq"], values="event_id", aggfunc="count")
      .fillna(0).astype(int).to_string())
print(cnt[cnt["kind"] == "bb_first"].pivot_table(index="year", columns="bb_type", values="event_id",
                                                 aggfunc="count").fillna(0).astype(int).to_string())
