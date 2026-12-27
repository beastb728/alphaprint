"""Fetch NSE index closes for 2018-01..2019-12 (warm-up for 200-day and 52-week rules) into
data/research/crash_brake/index_pre2020.parquet. Uses the project's raw cache (nse_index_history),
so reruns are offline. Does not touch any DuckDB store."""
from datetime import date
from pathlib import Path

import pandas as pd

from alphaprint.core.http import Fetcher
from alphaprint.engine.market.common import RawCache, fetch_raw, month_chunks
from alphaprint.engine.market.indices import INDICES, SRC, parse, url

OUT = Path("data/research/crash_brake/index_pre2020.parquet")
cache, fetcher, frames = RawCache(SRC), Fetcher(), []
for name in INDICES:
    for a, b in month_chunks(date(2018, 1, 1), date(2019, 12, 31)):
        key = f"{name.replace(' ', '_')}_{a:%Y%m}"
        res = fetch_raw(fetcher, SRC, key, url(name, a, b), "json", cache)
        df = parse(res.content) if res.content else pd.DataFrame()
        print(key, len(df), flush=True)
        frames.append(df)
out = pd.concat(frames)[["trade_date", "symbol", "close"]]
OUT.parent.mkdir(parents=True, exist_ok=True)
out.to_parquet(OUT)
print(out.groupby("symbol").trade_date.agg(["min", "max", "count"]))
