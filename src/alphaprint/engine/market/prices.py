"""NSE cash-market end-of-day prices with delivery data -> `prices_daily`.

Sources (all on nsearchives.nseindia.com, one file per trading day, 404 on holidays):
- Old bhavcopy, up to 5 July 2024:
  /content/historical/EQUITIES/{YYYY}/{MON}/cm{DD}{MON}{YYYY}bhav.csv.zip
- UDiFF bhavcopy, from 8 July 2024:
  /content/cm/BhavCopy_NSE_CM_0_0_0_{YYYYMMDD}_F_0000.csv.zip
- Delivery ("security-wise full bhavcopy"), every year we need:
  /products/content/sec_bhavdata_full_{DDMMYYYY}.csv  (no ISIN: joined on symbol + series)

Every security is kept, delisted ones included, as long as its series is an equity series.
"""

from __future__ import annotations

import io
from datetime import date

import pandas as pd

from alphaprint.engine.market.common import MONTHS, NSE_ARCHIVES

EXCHANGE = "NSE"
UDIFF_START = date(2024, 7, 8)
SRC_BHAV = "nse_cm_bhavcopy"
SRC_DELIV = "nse_sec_bhavdata_full"

# Equity and equity-like series. EQ rolling, BE/BZ trade-for-trade, BL block window,
# SM/ST/SZ SME (Emerge), IL/IT institutional trading platform, RL/SO restricted / odd,
# IV/RR InvIT and REIT units. Partly-paid shares (IN9 ISINs, series E1.., X1..) and any other
# series carrying an equity-share ISIN are kept by `is_equity`.
EQUITY_SERIES = frozenset({"EQ", "BE", "BZ", "BL", "BT", "SM", "ST", "SZ", "SO", "IL", "IT",
                           "RL", "IV", "RR"})


def bhavcopy_url(d: date) -> str:
    if d >= UDIFF_START:
        return f"{NSE_ARCHIVES}/content/cm/BhavCopy_NSE_CM_0_0_0_{d:%Y%m%d}_F_0000.csv.zip"
    mon = MONTHS[d.month - 1]
    return (f"{NSE_ARCHIVES}/content/historical/EQUITIES/{d.year}/{mon}/"
            f"cm{d:%d}{mon}{d.year}bhav.csv.zip")


def delivery_url(d: date) -> str:
    return f"{NSE_ARCHIVES}/products/content/sec_bhavdata_full_{d:%d%m%Y}.csv"


def is_equity(series: str, isin: str | None) -> bool:
    if series in EQUITY_SERIES:
        return True
    isin = isin or ""
    if isin.startswith("IN9"):  # partly paid equity
        return True
    return isin.startswith("INE") and isin[7:9] == "01"


def _read_csv(raw: bytes) -> pd.DataFrame:
    if raw[:2] == b"PK":  # NSE occasionally serves an .xlsx under the .csv name (8 Aug 2022)
        from alphaprint.engine.market.xlsx import read_xlsx

        rows = next(iter(read_xlsx(raw).values()))
        start = next(i for i, r in enumerate(rows) if "SYMBOL" in [c.strip() for c in r])
        width = len(rows[start])
        body = [r + [""] * (width - len(r)) for r in rows[start + 1:] if any(r)]
        df = pd.DataFrame(body, columns=[c.strip() for c in rows[start]])
        return df.apply(lambda s: s.astype(str).str.strip())
    df = pd.read_csv(io.BytesIO(raw), dtype=str, skipinitialspace=True, keep_default_na=False)
    df.columns = [c.strip() for c in df.columns]
    df = df.loc[:, [c for c in df.columns if c and not c.startswith("Unnamed")]]
    return df.apply(lambda s: s.str.strip())


def _to_num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s.str.replace(",", "", regex=False).replace({"-": None, "": None}),
                         errors="coerce")


def _to_int(s: pd.Series) -> pd.Series:
    return _to_num(s).round().astype("Int64")


def _dates(s: pd.Series) -> pd.Series:
    """02-JAN-2020 normally; a few republished files (e.g. 13 Jul 2020) write 13-Jul-20."""
    out = pd.to_datetime(s, format="%d-%b-%Y", errors="coerce")
    short = out.isna()
    if short.any():
        out[short] = pd.to_datetime(s[short], format="%d-%b-%y", errors="coerce")
    if out.isna().any():
        raise ValueError(f"unparsed dates: {s[out.isna()].unique()[:3]}")
    return out.dt.date


def _filter_equity(df: pd.DataFrame) -> pd.DataFrame:
    mask = [is_equity(s, i) for s, i in zip(df["series"], df["isin"], strict=True)]
    return df.loc[mask].reset_index(drop=True)


def parse_bhavcopy_old(csv_bytes: bytes) -> pd.DataFrame:
    """cm{DD}{MON}{YYYY}bhav.csv: one row per symbol+series, turnover in rupees."""
    df = _read_csv(csv_bytes)
    out = pd.DataFrame({
        "exchange": EXCHANGE,
        "trade_date": _dates(df["TIMESTAMP"]),
        "symbol": df["SYMBOL"],
        "series": df["SERIES"],
        "isin": df["ISIN"].replace("", None),
        "open": _to_num(df["OPEN"]),
        "high": _to_num(df["HIGH"]),
        "low": _to_num(df["LOW"]),
        "close": _to_num(df["CLOSE"]),
        "last": _to_num(df["LAST"]),
        "prev_close": _to_num(df["PREVCLOSE"]),
        "volume": _to_int(df["TOTTRDQTY"]),
        "turnover": _to_num(df["TOTTRDVAL"]),
        "trades": _to_int(df["TOTALTRADES"]),
    })
    return _filter_equity(out)


def parse_bhavcopy_udiff(csv_bytes: bytes) -> pd.DataFrame:
    """BhavCopy_NSE_CM_0_0_0_{YYYYMMDD}_F_0000.csv (UDiFF, ISO-style column names)."""
    df = _read_csv(csv_bytes)
    df = df[(df["Sgmt"] == "CM") & (df["FinInstrmTp"] == "STK")]
    out = pd.DataFrame({
        "exchange": EXCHANGE,
        "trade_date": pd.to_datetime(df["TradDt"], format="%Y-%m-%d").dt.date,
        "symbol": df["TckrSymb"],
        "series": df["SctySrs"],
        "isin": df["ISIN"].replace("", None),
        "open": _to_num(df["OpnPric"]),
        "high": _to_num(df["HghPric"]),
        "low": _to_num(df["LwPric"]),
        "close": _to_num(df["ClsPric"]),
        "last": _to_num(df["LastPric"]),
        "prev_close": _to_num(df["PrvsClsgPric"]),
        "volume": _to_int(df["TtlTradgVol"]),
        "turnover": _to_num(df["TtlTrfVal"]),
        "trades": _to_int(df["TtlNbOfTxsExctd"]),
    })
    return _filter_equity(out.reset_index(drop=True))


def parse_delivery(csv_bytes: bytes) -> pd.DataFrame:
    """sec_bhavdata_full_{DDMMYYYY}.csv: full OHLC plus DELIV_QTY / DELIV_PER. Trade-for-
    trade series (BE, BZ, ST...) publish '-' there: they settle entirely by delivery, but we
    keep the published blank (NULL) rather than inventing 100%."""
    df = _read_csv(csv_bytes)
    turnover_lacs = _to_num(df["TURNOVER_LACS"])
    return pd.DataFrame({
        "exchange": EXCHANGE,
        "trade_date": _dates(df["DATE1"]),
        "symbol": df["SYMBOL"],
        "series": df["SERIES"],
        "open": _to_num(df["OPEN_PRICE"]),
        "high": _to_num(df["HIGH_PRICE"]),
        "low": _to_num(df["LOW_PRICE"]),
        "close": _to_num(df["CLOSE_PRICE"]),
        "last": _to_num(df["LAST_PRICE"]),
        "prev_close": _to_num(df["PREV_CLOSE"]),
        "volume": _to_int(df["TTL_TRD_QNTY"]),
        "turnover": turnover_lacs * 1e5,
        "trades": _to_int(df["NO_OF_TRADES"]),
        "delivery_qty": _to_int(df["DELIV_QTY"]),
        "delivery_pct": _to_num(df["DELIV_PER"]),
    })


def parse_bhavcopy(d: date, csv_bytes: bytes) -> pd.DataFrame:
    if d >= UDIFF_START:
        return parse_bhavcopy_udiff(csv_bytes)
    return parse_bhavcopy_old(csv_bytes)


def merge_prices(bhav: pd.DataFrame | None, deliv: pd.DataFrame | None) -> pd.DataFrame:
    """Join delivery onto the bhavcopy by (trade_date, symbol, series). When the bhavcopy is
    missing for a day, the delivery file's own OHLC rows stand in (ISIN left NULL) for
    equity series."""
    if bhav is None or bhav.empty:
        if deliv is None or deliv.empty:
            return pd.DataFrame()
        rows = deliv[deliv["series"].isin(EQUITY_SERIES)].copy()
        rows["isin"] = None
        return rows.reset_index(drop=True)
    if deliv is None or deliv.empty:
        out = bhav.copy()
        out["delivery_qty"] = pd.array([None] * len(out), dtype="Int64")
        out["delivery_pct"] = None
        return out
    keys = ["trade_date", "symbol", "series"]
    d = deliv[keys + ["delivery_qty", "delivery_pct"]].drop_duplicates(keys)
    return bhav.merge(d, on=keys, how="left")


# -- collection -------------------------------------------------------------------------------
def collect_range(start: date, end: date, store_path=None, fetcher=None, offline: bool = False,
                  force: bool = False, progress=print) -> dict[str, int]:
    """Download (or re-read from the raw cache) and load every weekday in [start, end].

    Resumable: a day whose two files are already logged as fetched (or as 404 more than a
    week ago) and whose rows are in the store is skipped. `offline` re-parses raw files only.
    """
    from alphaprint.core.http import Fetcher
    from alphaprint.core.timeutil import now_ist
    from alphaprint.engine.market.common import (
        MISSING,
        OK,
        PARSE_ERRORS,
        RawCache,
        daterange,
        done_keys,
        fetch_raw,
        open_store,
        write_log,
    )

    today = now_ist().date()
    with open_store(store_path) as s:
        done_b = done_keys(s, SRC_BHAV)
        done_d = done_keys(s, SRC_DELIV)
        missing_b = done_keys(s, SRC_BHAV, (MISSING,))
        loaded = {r[0] for r in s.con.execute(
            "SELECT DISTINCT trade_date FROM prices_daily WHERE exchange = ? AND series <> 'IDX' "
            "AND trade_date BETWEEN ? AND ?", [EXCHANGE, start, end]).fetchall()}
        # weekend special sessions (Budget days, Muhurat trading, DR drills) show up in the
        # index history; weekdays alone would miss them
        weekend_sessions = [r[0] for r in s.con.execute(
            "SELECT DISTINCT trade_date FROM prices_daily WHERE series = 'IDX' AND "
            "dayofweek(trade_date) IN (0, 6) AND trade_date BETWEEN ? AND ?",
            [start, end]).fetchall()]
    cache_b, cache_d = RawCache(SRC_BHAV), RawCache(SRC_DELIV)
    fetcher = None if offline else (fetcher or Fetcher())
    stats = {"days": 0, "loaded": 0, "rows": 0, "holidays": 0, "skipped": 0, "errors": 0}
    for d in sorted(set(daterange(start, end)) | set(weekend_sessions)):
        key = d.isoformat()
        stats["days"] += 1
        recent = (today - d).days <= 7
        if not force and key in done_b and key in done_d and (d in loaded or (
                key in missing_b and not recent)):
            stats["skipped"] += 1
            continue
        if offline and cache_b.get(key) is None and cache_d.get(key) is None:
            stats["skipped"] += 1
            continue
        log: list[dict] = []
        fb = fetch_raw(fetcher, SRC_BHAV, key, bhavcopy_url(d), "zip", cache_b, log)
        fd = fetch_raw(fetcher, SRC_DELIV, key, delivery_url(d), "csv", cache_d, log)
        parsed = {}
        for name, res, fn in ((SRC_BHAV, fb, lambda c, d=d: parse_bhavcopy(d, _unzip(c))),
                              (SRC_DELIV, fd, parse_delivery)):
            try:  # each file on its own: a malformed one must not drop the other
                parsed[name] = fn(res.content) if res.content else None
            except PARSE_ERRORS as exc:
                parsed[name] = None
                stats["errors"] += 1
                progress(f"{key}: {name} parse error {exc!r}"[:300])
                for entry in log:
                    if entry["source"] == name and entry["status"] == OK:
                        entry["status"], entry["error"] = "parse_error", repr(exc)[:500]
        df = merge_prices(parsed[SRC_BHAV], parsed[SRC_DELIV])
        if not df.empty:
            df = df[df["trade_date"] == d]
        with open_store(store_path) as s:
            n = s.upsert_prices(df) if not df.empty else 0
            for entry in log:
                entry["rows"] = n
            write_log(s, log)
        if fb.status == ERROR_STATUS or fd.status == ERROR_STATUS:
            stats["errors"] += 1
        if n:
            stats["loaded"] += 1
            stats["rows"] += n
        elif fb.content is None and fd.content is None:
            stats["holidays"] += 1
        if progress and (n or stats["days"] % 20 == 0):
            progress(f"{key}: {n} rows (bhav {fb.status}{' cached' if fb.from_cache else ''}, "
                     f"deliv {fd.status}{' cached' if fd.from_cache else ''})")
    return stats


ERROR_STATUS = "error"


def _unzip(content: bytes) -> bytes:
    from alphaprint.engine.market.common import unzip_first

    return unzip_first(content, ".csv")
