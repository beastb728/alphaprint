"""Reference data for mapping filings to securities.

- BSE scrip master (active, suspended, delisted) -> `fil_bse_scrips`: BSE code, BSE ticker, ISIN.
- NSE equity list (EQUITY_L.csv) -> `fil_nse_equity`: NSE symbol, ISIN, name.

`Resolver` maps a BSE scrip code, an NSE symbol or a company name to (isin, nse_symbol).
The NSE list holds current symbols only, so a symbol renamed before today maps through the
filing's own ISIN where the filing has one (new PIT XBRL, BSE master), and otherwise stays
unresolved (documented gap).
"""

from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass, field

from alphaprint.core.http import FetchError
from alphaprint.engine.filings.common import (
    BSE_HEADERS,
    BSE_REFERER,
    FilingsFetcher,
    LockedStore,
    clean,
    fetch_raw,
    find_raw,
    log,
)

BSE_SCRIPS_URL = ("https://api.bseindia.com/BseIndiaAPI/api/ListofScripData/w?Group=&Scripcode="
                  "&industry=&segment=Equity&status={status}")
NSE_EQUITY_URL = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
NSE_SME_URL = "https://nsearchives.nseindia.com/emerge/corporates/content/SME_EQUITY_L.csv"

SOURCE = "filings_refdata"

DDL = """
CREATE TABLE IF NOT EXISTS fil_bse_scrips (
    scrip_cd VARCHAR PRIMARY KEY,
    bse_symbol VARCHAR,
    scrip_name VARCHAR,
    issuer_name VARCHAR,
    status VARCHAR,
    grp VARCHAR,
    isin VARCHAR,
    face_value DOUBLE,
    mktcap_cr DOUBLE
);
CREATE TABLE IF NOT EXISTS fil_nse_equity (
    symbol VARCHAR PRIMARY KEY,
    name VARCHAR,
    series VARCHAR,
    listed_on VARCHAR,
    isin VARCHAR,
    face_value DOUBLE
);
"""


def ensure_tables(store: LockedStore) -> None:
    for stmt in DDL.split(";"):
        if stmt.strip():
            store.execute(stmt)


# -- parsing ---------------------------------------------------------------------------------

def parse_bse_scrips(content: bytes) -> list[dict]:
    rows = json.loads(content)
    out = []
    for r in rows:
        code = clean(r.get("SCRIP_CD"))
        if not code:
            continue
        out.append({
            "scrip_cd": code,
            "bse_symbol": clean(r.get("scrip_id")),
            "scrip_name": clean(r.get("Scrip_Name")),
            "issuer_name": clean(r.get("Issuer_Name")),
            "status": clean(r.get("Status")),
            "grp": clean(r.get("GROUP")),
            "isin": clean(r.get("ISIN_NUMBER")),
            "face_value": _float(r.get("FACE_VALUE")),
            "mktcap_cr": _float(r.get("Mktcap")),
        })
    return out


def parse_nse_equity(content: bytes) -> list[dict]:
    text = content.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    out = []
    for r in reader:
        r = {k.strip().upper(): (v or "").strip() for k, v in r.items() if k}
        sym = r.get("SYMBOL")
        if not sym:
            continue
        out.append({
            "symbol": sym,
            "name": r.get("NAME OF COMPANY") or r.get("NAME_OF_COMPANY"),
            "series": r.get("SERIES"),
            "listed_on": r.get("DATE OF LISTING") or r.get("DATE_OF_LISTING"),
            "isin": r.get("ISIN NUMBER") or r.get("ISIN_NUMBER"),
            "face_value": _float(r.get("FACE VALUE") or r.get("FACE_VALUE")),
        })
    return out


def _float(v: object) -> float | None:
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None


# -- collection ------------------------------------------------------------------------------

def refresh(store: LockedStore, fetcher: FilingsFetcher, use_cache: bool = False) -> dict:
    """Download the BSE master (all statuses) and the NSE equity lists into fil_ tables."""
    ensure_tables(store)
    counts = {}
    bse_rows: dict[str, dict] = {}
    # Delisted first so an active row for the same code wins.
    for status in ("Delisted", "Suspended", "Active"):
        key = f"bse_scrips_{status.lower()}"
        content = _cached(key, "json") if use_cache else None
        if content is None:
            content = fetch_raw(store, fetcher, SOURCE, key, BSE_SCRIPS_URL.format(status=status),
                                "json", headers=BSE_HEADERS, referer=BSE_REFERER).content
        for r in parse_bse_scrips(content):
            bse_rows[r["scrip_cd"]] = r
        counts[status] = len(bse_rows)
    nse_rows: dict[str, dict] = {}
    for key, url in (("nse_sme_equity", NSE_SME_URL), ("nse_equity", NSE_EQUITY_URL)):
        content = _cached(key, "csv") if use_cache else None
        if content is None:
            try:
                content = fetch_raw(store, fetcher, SOURCE, key, url, "csv").content
            except FetchError as exc:  # the SME list is optional
                log.warning("refdata %s failed: %s", key, exc)
                continue
        for r in parse_nse_equity(content):
            nse_rows[r["symbol"]] = r
    counts["nse"] = len(nse_rows)
    with store.lock:
        con = store.store.con
        if bse_rows:
            con.execute("DELETE FROM fil_bse_scrips")
            con.executemany(
                "INSERT INTO fil_bse_scrips VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [[r[k] for k in ("scrip_cd", "bse_symbol", "scrip_name", "issuer_name", "status",
                                 "grp", "isin", "face_value", "mktcap_cr")]
                 for r in bse_rows.values()])
        if nse_rows:
            con.execute("DELETE FROM fil_nse_equity")
            con.executemany(
                "INSERT INTO fil_nse_equity VALUES (?, ?, ?, ?, ?, ?)",
                [[r[k] for k in ("symbol", "name", "series", "listed_on", "isin", "face_value")]
                 for r in nse_rows.values()])
    return counts


def _records(cur: object) -> list[dict]:
    cols = [d[0] for d in cur.description]  # type: ignore[attr-defined]
    return [dict(zip(cols, row, strict=True)) for row in cur.fetchall()]  # type: ignore[attr-defined]


def _cached(key: str, ext: str) -> bytes | None:
    p = find_raw(SOURCE, f"{key}.{ext}")
    return p.read_bytes() if p else None


# -- resolution ------------------------------------------------------------------------------

_SUFFIXES = re.compile(r"\b(limited|ltd|company|co|corporation|corp|incorporated|inc|the)\b")
_NON_ALNUM = re.compile(r"[^a-z0-9 ]+")


def norm_name(name: str | None) -> str:
    """Normalise a company name for matching: 'Tata Steel Ltd.' == 'TATA STEEL LIMITED'.
    'Private' is kept (as 'pvt') so a private company never matches a listed namesake."""
    if not name:
        return ""
    s = name.lower().replace("&", " and ")
    s = re.sub(r"\(.*?\)", " ", s)  # '(formerly known as ...)'
    s = _NON_ALNUM.sub(" ", s)
    s = re.sub(r"\bprivate\b", "pvt", s)
    s = _SUFFIXES.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


@dataclass
class Resolver:
    by_scrip: dict[str, dict] = field(default_factory=dict)
    isin_to_nse: dict[str, str] = field(default_factory=dict)
    nse_to_isin: dict[str, str] = field(default_factory=dict)
    name_to_isin: dict[str, str] = field(default_factory=dict)
    isin_to_name: dict[str, str] = field(default_factory=dict)
    isin_to_bse: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_rows(cls, bse_rows: list[dict], nse_rows: list[dict]) -> Resolver:
        r = cls()
        # Order: delisted < suspended < active so live listings win name collisions.
        rank = {"Delisted": 0, "Suspended": 1, "Active": 2}
        for row in sorted(bse_rows, key=lambda x: rank.get(x.get("status") or "", 0)):
            r.by_scrip[str(row["scrip_cd"])] = row
            isin = row.get("isin")
            if isin:
                r.isin_to_bse[isin] = str(row["scrip_cd"])
                for nm in (row.get("issuer_name"), row.get("scrip_name")):
                    key = norm_name(nm)
                    if key:
                        r.name_to_isin[key] = isin
                r.isin_to_name.setdefault(isin, row.get("issuer_name") or row.get("scrip_name"))
        for row in nse_rows:
            isin, sym = row.get("isin"), row.get("symbol")
            if isin and sym:
                r.isin_to_nse[isin] = sym
                r.nse_to_isin[sym] = isin
                key = norm_name(row.get("name"))
                if key:
                    r.name_to_isin[key] = isin
                r.isin_to_name[isin] = row.get("name") or r.isin_to_name.get(isin)
        return r

    @classmethod
    def load(cls, store: LockedStore) -> Resolver:
        ensure_tables(store)
        with store.lock:
            con = store.store.con
            bse = _records(con.execute("SELECT * FROM fil_bse_scrips"))
            nse = _records(con.execute("SELECT * FROM fil_nse_equity"))
        return cls.from_rows(bse, nse)

    def __len__(self) -> int:
        return len(self.by_scrip) + len(self.nse_to_isin)

    def from_scrip(self, scrip_cd: object) -> tuple[str | None, str | None]:
        row = self.by_scrip.get(str(scrip_cd).strip())
        if not row:
            return None, None
        isin = row.get("isin")
        return isin, self.isin_to_nse.get(isin) if isin else None

    def from_nse_symbol(self, symbol: str | None) -> tuple[str | None, str | None]:
        if not symbol:
            return None, None
        sym = symbol.strip().upper()
        return self.nse_to_isin.get(sym), sym

    def from_isin(self, isin: str | None) -> tuple[str | None, str | None]:
        if not isin:
            return None, None
        return isin, self.isin_to_nse.get(isin)

    def from_name(self, name: str | None) -> tuple[str | None, str | None]:
        """Exact match on the normalised name only: a wrong company is worse than none."""
        key = norm_name(name)
        if not key or len(key) < 3:
            return None, None
        isin = self.name_to_isin.get(key)
        return (isin, self.isin_to_nse.get(isin)) if isin else (None, None)

    def bse_symbol(self, scrip_cd: object) -> str | None:
        row = self.by_scrip.get(str(scrip_cd).strip())
        return row.get("bse_symbol") if row else None
