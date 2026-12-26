"""Group the sell-day table and print mean returns with date-clustered t, side by side for the
discovery (2020-23) and holdout (2024-26) periods.

  mar_h: against characteristic-matched peers (same cap band x prior-return band, same day)
  ar_h:  against the equal-weight universe

Usage: python analyse.py sells.parquet [mar|ar] [col,col,...]
"""

import sys

import numpy as np
import pandas as pd

from alphaprint.backtest.event_study import clustered_mean

df = pd.read_parquet(sys.argv[1])
PRE = sys.argv[2] if len(sys.argv) > 2 else "mar"
COLS = sys.argv[3].split(",") if len(sys.argv) > 3 else None
H = (5, 20, 60)
df["t0"] = pd.to_datetime(df["t0"])


def esop_kind(r):
    if r.n_core == 0:
        return "ESOP only"
    return "core + ESOP" if r.n_esop > 0 else "core only"


df["esop_kind"] = df.apply(esop_kind, axis=1)
everything = df
# main sample: days with a non-ESOP market sell and no insider market buy the same day
df = df[(df.n_core > 0) & ~df.buy_same_day.fillna(False).astype(bool)].copy()


def who(r):
    if r.has_promoter:
        return "1 promoter/group"
    if r.has_director:
        return "2 director"
    if r.has_kmp:
        return "3 KMP"
    if r.has_designated:
        return "4 designated person"
    return "5 other/relative"


df["who"] = df.apply(who, axis=1)
cut = lambda s, b, l: pd.cut(s, b, labels=l)
df["value_b"] = cut(df["value"], [-1, 1e6, 1e7, 1e8, np.inf], ["<10L", "10L-1Cr", "1-10Cr",
                                                               ">10Cr"])
df["pct_mcap_b"] = cut(df["value_pct_mcap"], [-1, 0.01, 0.05, 0.2, np.inf],
                       ["<0.01%", "0.01-0.05%", "0.05-0.2%", ">0.2%"])
df["frac_b"] = cut(df["frac_sold"], [-1, 0.1, 0.5, 0.99, np.inf],
                   ["<10% of own", "10-50%", "50-99%", "all"])
df["stake_b"] = cut(df["stake_sold_pp"], [-1, 0.005, 0.05, 0.25, np.inf],
                    ["~0pp", "0-0.05pp", "0.05-0.25pp", ">0.25pp"])
df["mcap_b"] = cut(df["market_cap_cr"], [0, 500, 2000, 10000, 50000, np.inf],
                   ["<500Cr", "500-2kCr", "2k-10kCr", "10k-50kCr", ">50kCr"])
df["prior_b"] = cut(df["ret63"], [-np.inf, -0.3, -0.1, 0.1, 0.3, 0.6, np.inf],
                    ["<-30%", "-30..-10%", "-10..+10%", "+10..+30%", "+30..+60%", ">+60%"])
df["people_b"] = cut(df["n_people"], [0, 1, 2, np.inf], ["1", "2", "3+"])
df["wave_b"] = cut(df["prior_sell_days_30"], [-1, 0, 2, np.inf],
                   ["first in 30d", "1-2 earlier", "3+ earlier"])
df["liq_b"] = cut(df["median_value"], [0, 1e6, 1e7, 1e8, np.inf],
                  ["<10L/day", "10L-1Cr", "1-10Cr", ">10Cr/day"])
df["all"] = "all core sell-days"


def cell(g, col):
    m = g[[col, "t0"]].dropna()
    if len(m) < 10:
        return ""
    c = clustered_mean(m[col].tolist(), m["t0"].tolist())
    return f"{c['mean'] * 100:+.2f} ({c['t']:+.1f})"


def table(frame, col):
    rows = []
    disc, hold = frame[frame.t0 < "2024"], frame[frame.t0 >= "2024"]
    for k in frame[col].dropna().unique():
        row = {col: k}
        for name, part in (("20-23", disc), ("24-26", hold)):
            g = part[part[col] == k]
            row[f"n {name}"] = len(g)
            for h in H:
                row[f"{h}d {name}"] = cell(g, f"{PRE}_{h}")
        rows.append(row)
    return pd.DataFrame(rows).sort_values(col)


pd.set_option("display.width", 250)
print(f"=== {PRE}: % (t, clustered by entry date); {len(df)} core sell-days ===")
for col in ["all", "who", "value_b", "pct_mcap_b", "frac_b", "stake_b", "people_b", "wave_b",
            "prior_b", "mcap_b", "liq_b", "year"]:
    if COLS and col not in COLS:
        continue
    print(table(df, col).to_string(index=False))
    print()
if not COLS or "esop_kind" in COLS:
    print(table(everything, "esop_kind").to_string(index=False))
