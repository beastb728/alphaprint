"""The crypto backtest report: strategy vs ablations vs buy-and-hold, plus checks of the two
signals' evidence on our own data. Written to data/reports/crypto/."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from alphaprint.core.store import Store
from alphaprint.crypto.backtest import BacktestConfig, Result, load_prices, run_backtest, variants
from alphaprint.crypto.features import build_features
from alphaprint.crypto.signals import S7Params, S8Params, run_s7, run_s8, s8_frame, unlock_windows
from alphaprint.crypto.unlocks import coverage as unlock_coverage
from alphaprint.crypto.unlocks import load_unlocks

Log = Callable[[str], None]


def _pct(x: float) -> str:
    return "n/a" if x is None or not np.isfinite(x) else f"{x:+.1%}"


def _money(x: float) -> str:
    return f"{x:,.0f}"


def _md_table(df: pd.DataFrame) -> str:
    cols = list(df.columns)
    lines = ["| " + " | ".join(str(c) for c in cols) + " |",
             "|" + "|".join("---" for _ in cols) + "|"]
    for _, r in df.iterrows():
        lines.append("| " + " | ".join(str(r[c]) for c in cols) + " |")
    return "\n".join(lines)


def summary_table(results: list[Result], initial: float) -> pd.DataFrame:
    rows = []
    for r in results:
        s = r.summary
        rows.append({
            "variant": s["name"],
            "CAGR of equity": _pct(s["cagr"]),
            "final equity": _money(s["final_equity"]),
            "after-tax value": _money(s["after_tax_value"]),
            "CAGR after tax": _pct(s["after_tax_cagr"]),
            "vol": f"{s['vol']:.0%}",
            "Sharpe": f"{s['sharpe']:.2f}",
            "max DD": f"{s['max_drawdown']:.0%}",
            "avg gross": f"{s['avg_gross']:.0%}",
            "turnover/yr": f"{s['turnover_per_year']:.1f}x",
            "fees": _money(s["fees"]),
            "tax paid": _money(s["tax_paid"]),
            "TDS": _money(s["tds_withheld"]),
            "trades": s["n_trades"],
            "losses not set off": _money(s["untaxed_losses"]),
        })
    return pd.DataFrame(rows)


def _effect_line(name: str, results: list[Result], notax: dict[str, dict]) -> str:
    """One bullet: what a signal alone did against the rules-only baseline."""
    sig = next(r.summary for r in results if r.name == name)
    base = next(r.summary for r in results if r.name.startswith("rules only"))
    nt_sig = notax.get(name, {}).get("cagr", float("nan"))
    nt_base = next((v["cagr"] for k, v in notax.items() if k.startswith("rules only")),
                   float("nan"))
    return (f"- {name.split()[0]} alone: after-tax CAGR {_pct(base['after_tax_cagr'])} -> "
            f"{_pct(sig['after_tax_cagr'])}; with no tax {_pct(nt_base)} -> {_pct(nt_sig)}; "
            f"max drawdown {base['max_drawdown']:.0%} -> {sig['max_drawdown']:.0%}; trades "
            f"{base['n_trades']} -> {sig['n_trades']}.")


def _yearly(results: list[Result]) -> pd.DataFrame:
    eq = pd.concat([r.daily.set_index("day")["equity"].rename(r.name) for r in results], axis=1)
    eq.index = pd.to_datetime(eq.index)
    ye = pd.concat([eq.iloc[[0]], eq.resample("YE").last()])
    ret = ye.pct_change().iloc[1:]
    ret.index = ret.index.year
    out = ret.map(_pct).T.reset_index().rename(columns={"index": "variant"})
    out.columns = [str(c) for c in out.columns]
    return out


def s8_evidence(prices: pd.DataFrame, fr: pd.DataFrame, horizon: int = 30) -> pd.DataFrame:
    """Forward BTC returns and drawdowns from each daily close, grouped by S8 strength."""
    btc = prices[prices["asset"] == "BTC"].set_index("day")["close"].sort_index()
    btc.index = pd.to_datetime(btc.index)
    fwd = btc.shift(-horizon) / btc - 1
    fut_min = btc[::-1].rolling(horizon, min_periods=horizon).min()[::-1].shift(-1)
    mdd = fut_min / btc - 1
    df = pd.DataFrame({"fwd": fwd, "mdd": mdd}).join(fr[["strength", "carry", "funding",
                                                         "skew"]], how="left")
    df = df.dropna(subset=["fwd", "mdd"])

    def bucket(s: float) -> str:
        if not np.isfinite(s):
            return "no data"
        if s >= 0.999:
            return "1.00 (none)"
        if s >= 0.75:
            return "0.75-1.00"
        if s >= 0.5:
            return "0.50-0.75"
        return "<0.50"

    rows = []
    for period, sub in (("2020-2023", df[df.index < "2024-01-01"]),
                        ("2024-2026", df[df.index >= "2024-01-01"]), ("all", df)):
        for b, g in sub.groupby(sub["strength"].map(bucket)):
            rows.append({"period": period, "S8 strength": b, "days": len(g),
                         f"mean {horizon}d BTC return": _pct(g["fwd"].mean()),
                         f"median {horizon}d return": _pct(g["fwd"].median()),
                         f"mean worst {horizon}d drawdown": _pct(g["mdd"].mean()),
                         "P(drawdown < -20%)": f"{(g['mdd'] < -0.2).mean():.0%}"})
    return pd.DataFrame(rows)


def carry_buckets(prices: pd.DataFrame, fr: pd.DataFrame, horizon: int = 30) -> pd.DataFrame:
    btc = prices[prices["asset"] == "BTC"].set_index("day")["close"].sort_index()
    btc.index = pd.to_datetime(btc.index)
    fut_min = btc[::-1].rolling(horizon, min_periods=horizon).min()[::-1].shift(-1)
    df = pd.DataFrame({"fwd": btc.shift(-horizon) / btc - 1, "mdd": fut_min / btc - 1}).join(
        fr[["carry"]], how="left").dropna()
    bins = [-np.inf, 0.05, 0.10, 0.15, 0.25, 0.40, np.inf]
    labels = ["<5%", "5-10%", "10-15%", "15-25%", "25-40%", ">40%"]
    df["bucket"] = pd.cut(df["carry"], bins=bins, labels=labels)
    rows = []
    for b, g in df.groupby("bucket", observed=True):
        rows.append({"annualised basis (7d mean)": b, "days": len(g),
                     f"mean {horizon}d BTC return": _pct(g["fwd"].mean()),
                     f"mean worst {horizon}d drawdown": _pct(g["mdd"].mean()),
                     "P(drawdown < -20%)": f"{(g['mdd'] < -0.2).mean():.0%}"})
    return pd.DataFrame(rows)


def s7_event_study(prices: pd.DataFrame, unlocks: pd.DataFrame,
                   params: S7Params) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Token return minus BTC return before (-30..0) and after (0..+14) qualifying unlocks."""
    close = prices.pivot_table(index="day", columns="asset", values="close")
    close.index = pd.to_datetime(close.index)
    close = close.asfreq("D")
    w = unlock_windows(unlocks, params)
    w = w[w["end"] > w["start"]]
    live = unlocks[unlocks["superseded_on"].isna()]
    w = w[w.apply(lambda r: ((live["token"] == r["token"]) & (live["date"] == r["date"])).any(),
                  axis=1)]
    rows = []
    for r in w.itertuples(index=False):
        if r.token not in close.columns:
            continue
        t0 = pd.Timestamp(r.date)

        def rel(a: pd.Timestamp, b: pd.Timestamp, tok: str = r.token) -> float:
            try:
                return float(close.at[b, tok] / close.at[a, tok]
                             - close.at[b, "BTC"] / close.at[a, "BTC"])
            except KeyError:
                return np.nan
        rows.append({"token": r.token, "date": r.date, "pct": r.pct,
                     "pre": rel(t0 - pd.Timedelta(days=30), t0),
                     "post": rel(t0, t0 + pd.Timedelta(days=14))})
    ev = pd.DataFrame(rows).dropna(subset=["pre"]) if rows else pd.DataFrame(
        columns=["token", "date", "pct", "pre", "post"])
    # baseline: all 30-day windows of the same tokens, relative to BTC
    toks = sorted(set(ev["token"])) if not ev.empty else []
    base = []
    for tok in toks:
        r30 = close[tok] / close[tok].shift(30) - close["BTC"] / close["BTC"].shift(30)
        base.append(r30.dropna())
    base_s = pd.concat(base) if base else pd.Series(dtype=float)
    summ = pd.DataFrame([{
        "set": "qualifying unlocks", "n": len(ev),
        "mean rel. return -30d..0": _pct(ev["pre"].mean()) if len(ev) else "n/a",
        "median -30d..0": _pct(ev["pre"].median()) if len(ev) else "n/a",
        "share negative": f"{(ev['pre'] < 0).mean():.0%}" if len(ev) else "n/a",
        "mean rel. return 0..+14d": _pct(ev["post"].mean()) if len(ev) else "n/a",
    }, {
        "set": "all 30-day windows, same tokens", "n": len(base_s),
        "mean rel. return -30d..0": _pct(base_s.mean()) if len(base_s) else "n/a",
        "median -30d..0": _pct(base_s.median()) if len(base_s) else "n/a",
        "share negative": f"{(base_s < 0).mean():.0%}" if len(base_s) else "n/a",
        "mean rel. return 0..+14d": "",
    }])
    return summ, ev


def feature_coverage(feats: pd.DataFrame) -> pd.DataFrame:
    if feats.empty:
        return pd.DataFrame()
    f = feats.copy()
    f["year"] = pd.to_datetime(f["day"]).dt.year
    cols = ["btc_basis_ann", "btc_funding_ann", "btc_rr25", "btc_dvol", "btc_oi_value"]
    out = f.groupby("year")[cols].count()
    out.columns = ["basis", "funding", "rr25", "dvol", "open interest"]
    return out.reset_index()


def _charts(results: list[Result], fr: pd.DataFrame, prices: pd.DataFrame, out: Path,
            stamp: str) -> list[str]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    names = []
    fig, ax = plt.subplots(figsize=(11, 5.5))
    palette = ["#1f5fbf", "#8a8a8a", "#d9822b", "#2a9d5c", "#7a3fb5", "#c0392b"]
    for k, r in enumerate(results):
        d = r.daily
        ax.plot(pd.to_datetime(d["day"]), d["equity"], label=r.name, lw=1.6 if k == 0 else 1.0,
                color=palette[k % len(palette)])
    ax.set_yscale("log")
    ax.set_title("Account equity, USDT, log scale (rules pay tax yearly; buy-and-hold at the end)")
    ax.grid(alpha=0.3)
    ax.legend(fontsize=8, frameon=False)
    fig.tight_layout()
    name = f"crypto_equity_{stamp}.png"
    fig.savefig(out / name, dpi=110)
    plt.close(fig)
    names.append(name)

    if not fr.empty:
        fig, (a1, a2) = plt.subplots(2, 1, figsize=(11, 6), sharex=True,
                                     gridspec_kw={"height_ratios": [2, 1]})
        btc = prices[prices["asset"] == "BTC"].set_index("day")["close"]
        a1.plot(pd.to_datetime(btc.index), btc.to_numpy(), color="#333", lw=1)
        a1.set_yscale("log")
        a1.set_title("BTC close and S8 throttle")
        a1.grid(alpha=0.3)
        a2.fill_between(fr.index, fr["strength"].fillna(1.0), 1.0, color="#c0392b", alpha=0.5,
                        step="post")
        a2.set_ylim(0, 1.05)
        a2.set_ylabel("allowed exposure")
        a2.grid(alpha=0.3)
        fig.tight_layout()
        name = f"crypto_s8_{stamp}.png"
        fig.savefig(out / name, dpi=110)
        plt.close(fig)
        names.append(name)
    return names


def run_report(store: Store, cfg: BacktestConfig, start: date, end: date | None, out: Path,
               log: Log = print) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d")
    prices = load_prices(store)
    if prices.empty:
        raise SystemExit("no spot prices in the store: run `alphaprint crypto backfill` first")
    last_day = max(prices[prices["asset"] == "BTC"]["day"])
    end = min(end or last_day, last_day)
    unlocks = load_unlocks()
    feats = build_features(store)
    s7p = S7Params(min_pct_supply=cfg.s7_min_pct)
    sigs = run_s7(unlocks, start, end, s7p) + run_s8(feats, start, end)
    fr = s8_frame(feats, S8Params())
    log(f"signals: {sum(s.signal_code == 'S7' for s in sigs)} S7 vetoes, "
        f"{sum(s.signal_code == 'S8' for s in sigs)} S8 throttle days")
    results = []
    for v in variants(cfg):
        log(f"  running {v.name}")
        results.append(run_backtest(prices, sigs, v, start, end))
    table = summary_table(results, cfg.initial_cash)

    # sensitivity: fees and S7 threshold, strategy only
    sens = []
    for fee in (0.0005, 0.001, 0.002, 0.005):
        r = run_backtest(prices, sigs, replace(cfg, fee_rate=fee, name=f"fee {fee:.2%}"),
                         start, end)
        sens.append({"case": f"fee {fee:.2%} per side", "CAGR after tax":
                     _pct(r.summary["after_tax_cagr"]), "max DD":
                     f"{r.summary['max_drawdown']:.0%}", "trades": r.summary["n_trades"]})
    for pct in (0.5, 2.0, 5.0):
        s7 = run_s7(unlocks, start, end, S7Params(min_pct_supply=pct))
        r = run_backtest(prices, s7 + [s for s in sigs if s.signal_code == "S8"],
                         replace(cfg, s7_min_pct=pct, name=f"s7 {pct}"), start, end)
        sens.append({"case": f"S7 threshold {pct}% of supply ({len(s7)} vetoes)",
                     "CAGR after tax": _pct(r.summary["after_tax_cagr"]),
                     "max DD": f"{r.summary['max_drawdown']:.0%}",
                     "trades": r.summary["n_trades"]})
    sens_df = pd.DataFrame(sens)

    # timing versus tax: the same variants with no tax and no TDS
    notax, notax_s = [], {}
    for v in variants(cfg)[:4]:
        r = run_backtest(prices, sigs, replace(v, tax_rate=0.0, tds_rate=0.0), start, end)
        notax_s[v.name] = r.summary
        notax.append({"variant": v.name, "CAGR, no tax": _pct(r.summary["cagr"]),
                      "max DD": f"{r.summary['max_drawdown']:.0%}",
                      "avg gross": f"{r.summary['avg_gross']:.0%}",
                      "trades": r.summary["n_trades"]})
    notax_df = pd.DataFrame(notax)
    yearly = _yearly(results)
    ev8 = s8_evidence(prices, fr)
    cb = carry_buckets(prices, fr)
    ev7, ev7_rows = s7_event_study(prices, unlocks, s7p)
    cov = feature_coverage(feats)
    ucov = unlock_coverage(unlocks)
    charts = _charts(results[:1] + results[3:], fr, prices, out, stamp)

    # save machine-readable outputs
    eq = pd.concat([r.daily.set_index("day")["equity"].rename(r.name) for r in results], axis=1)
    eq.to_csv(out / f"crypto_equity_{stamp}.csv")
    if not results[0].trades.empty:
        results[0].trades.to_csv(out / f"crypto_trades_{stamp}.csv", index=False)

    strat = results[0].summary
    bh = next(r.summary for r in results if r.name == "buy & hold BTC/ETH")
    rules = next(r.summary for r in results if r.name.startswith("rules only"))
    s8_days = int((fr["strength"] < 0.999).sum()) if not fr.empty else 0
    lines = [
        f"# Crypto backtest: BTC/ETH core + altcoin sleeve with S7; S8 tested, off ({stamp})",
        "",
        (f"Period {start} to {end} (UTC days). Starting capital {_money(cfg.initial_cash)} USDT. "
         f"Decisions at each daily close, fills at the next daily open. Fees {cfg.fee_rate:.2%} "
         f"per side plus {cfg.slippage:.2%} slippage. India tax: {cfg.tax_rate:.0%} on each "
         f"profitable sell, losses never set off, {cfg.tds_rate:.0%} TDS withheld on sells and "
         "credited at the financial-year end. After-tax value assumes everything is sold on the "
         "last day and all tax is settled."),
        "",
        "## Results",
        "",
        _md_table(table),
        "",
        "Reading it:",
        (f"- Strategy after tax: {_pct(strat['after_tax_cagr'])} a year against "
         f"{_pct(bh['after_tax_cagr'])} for buy-and-hold BTC/ETH and "
         f"{_pct(rules['after_tax_cagr'])} for the same rules without signals. Max drawdown "
         f"{strat['max_drawdown']:.0%} against {bh['max_drawdown']:.0%} and "
         f"{rules['max_drawdown']:.0%}."),
        (f"- Buy-and-hold pays tax once, at the end; the strategy pays every year and cannot "
         f"set off {_money(strat['untaxed_losses'])} USDT of losing sells. "
         "That is the tax wall from the research: judge any rule after tax, trade by trade."),
        *[_effect_line(name, results, notax_s) for name in ("S7 only (strategy)", "S8 only")],
        ("- 'CAGR of equity' is the account as it ran, with each year's tax already paid out of "
         "it; buy-and-hold has paid nothing yet, so compare the after-tax columns."),
        "",
        "Calendar-year returns of the account:",
        "",
        _md_table(yearly),
        "",
        "## Timing or tax? The same rules with no tax",
        "",
        ("If a signal loses here too, the problem is its timing, not the tax:"),
        "",
        _md_table(notax_df),
        "",
        "## Sensitivity (strategy)",
        "",
        _md_table(sens_df),
        "",
        "## S8 evidence on our data",
        "",
        (f"S8 cut exposure on {s8_days} of {len(fr)} days with data. Forward 30-day BTC "
         "outcomes from each daily close, by the throttle in force:"),
        "",
        _md_table(ev8),
        "",
        "By annualised quarterly basis (7-day mean of the larger of BTC and ETH):",
        "",
        _md_table(cb),
        "",
        "## S7 evidence on our data",
        "",
        (f"Token return minus BTC return around team+investor unlocks of at least "
         f"{cfg.s7_min_pct}% of supply in the seeded calendar (superseded dates excluded):"),
        "",
        _md_table(ev7),
        "",
        "Largest events:",
        "",
        _md_table(ev7_rows.sort_values("pct", ascending=False).head(15).assign(
            pct=lambda d: d["pct"].map(lambda x: f"{x:.2f}%"),
            pre=lambda d: d["pre"].map(_pct), post=lambda d: d["post"].map(_pct)))
        if not ev7_rows.empty else "(none)",
        "",
        "## Data coverage",
        "",
        "Days with each BTC feature, by year:",
        "",
        _md_table(cov) if not cov.empty else "(no features)",
        "",
        "Unlock calendar (live rows):",
        "",
        _md_table(ucov.assign(team_investor_pct=lambda d: d["team_investor_pct"].map(
            lambda x: f"{x:.1f}%"))),
        "",
        "## Caveats",
        "",
        ("- Universe fixed by hand in late 2026 (survivorship bias); LUNA, FTT and MATIC are kept "
         "to soften it, and LUNA's reused ticker is split at its gap."),
        ("- USDT accounting. Indian tax is computed in rupees, so rupee depreciation adds taxable "
         "gains not modelled here; the USDT-INR premium (a few percent, 11% at its Nov 2026 "
         "peak) is a further cost for anyone buying with rupees."),
        ("- S8 thresholds were set from the literature before looking at results, but the "
         "evidence tables above are in-sample. Skew history starts only in December 2024 "
         "(Deribit's free archive), so 2020-2024 S8 runs on carry and funding alone."),
        ("- The unlock calendar covers ten tokens plus XRP's escrow; amounts marked 'derived' "
         "in the CSV are computed from allocations and vesting terms."),
        "- Charts: " + ", ".join(charts),
    ]
    path = out / f"crypto_backtest_{stamp}.md"
    path.write_text("\n".join(lines) + "\n")
    return path
