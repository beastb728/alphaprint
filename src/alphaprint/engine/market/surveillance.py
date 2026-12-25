"""Exchange surveillance lists (short- and long-term ASM, ESM, GSM): daily snapshots in
`mkt_surveillance_snapshot` and `surveillance_change` events from diffing them.

Sources
- Surveillance circulars (2020 onwards, one zip a day per list). Listing:
    https://www.nseindia.com/api/circulars?fromDate=DD-MM-YYYY&toDate=DD-MM-YYYY&dept=SURV
  "Applicability of Short-Term Additional Surveillance Measure (ST-ASM)" -> asm_st,
  "Applicability of Additional Surveillance Measure (ASM)" -> asm_lt,
  "Applicability of Enhanced Surveillance Measure (ESM)" -> esm (from mid-2023).
  Each zip holds an xlsx whose "Consolidated" sheet is the full list with stages, effective
  from the date in the sheet titles ("w.e.f. June 12, 2023").
- Regulatory indicator file, one per trading day from late January 2024:
    https://nsearchives.nseindia.com/content/cm/REG_IND{DDMMYY}.csv
  columns GSM, long-term ASM, short-term ASM, ESM (100 = not on the list, else the stage).
  Generated about 19:15-20:00 IST on the file date and in force from the next session.
- Live lists (current session only): /api/reportASM, /api/reportGSM, /api/reportESM.

Events: asm_st, asm_lt and esm come from the circular snapshots (published around 18:00, the
earliest public source); gsm from REG_IND (2024 onwards). The first snapshot of each series
only sets the baseline: no entry events for stocks already on a list then.
"""

from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from datetime import date, datetime, time, timedelta
from email.utils import parsedate_to_datetime

import pandas as pd

from alphaprint.core.config import IST
from alphaprint.core.models import Event, EventType
from alphaprint.core.timeutil import at_ist
from alphaprint.engine.market import calendar as market_calendar
from alphaprint.engine.market.common import (
    NSE_ARCHIVES,
    NSE_WWW,
    clean_text,
    month_chunks,
    parse_date,
)
from alphaprint.engine.market.xlsx import read_xlsx

SRC_CIRC_LIST = "nse_surv_circular_list"
SRC_CIRC = "nse_surv_circulars"
SRC_REG = "nse_reg_ind"
SRC_API = "nse_surv_api"
EVENT_SOURCE = "nse_surveillance"
REG_IND_START = date(2024, 1, 15)  # first REG_IND file is between 15 Jan and 1 Feb 2024
LISTS = ("asm_st", "asm_lt", "esm", "gsm")
# Each list's event series: circular snapshots before REG_IND exists, REG_IND from its first
# snapshot on (the two agree name for name where both exist). GSM had no circular list.
SERIES_SOURCES = {"asm_st": ("circular", "reg_ind"), "asm_lt": ("circular", "reg_ind"),
                  "esm": ("circular", "reg_ind"), "gsm": ("reg_ind",)}
CIRCULAR_OVERLAP_DAYS = 45  # circulars are still fetched this long after REG_IND starts
ROMAN = {0: "0", 1: "I", 2: "II", 3: "III", 4: "IV", 5: "V", 6: "VI"}
_ROMAN_BACK = {v: k for k, v in ROMAN.items()}

SNAPSHOT_SCHEMA = """
CREATE TABLE IF NOT EXISTS mkt_surveillance_snapshot (
    effective_date DATE NOT NULL,      -- first session the list applies to
    list_name VARCHAR NOT NULL,        -- asm_st, asm_lt, esm, gsm, asm_ibc
    symbol VARCHAR NOT NULL,
    isin VARCHAR,
    stage VARCHAR,                     -- I, II, ... ('0' for GSM stage 0)
    source VARCHAR NOT NULL,           -- circular, reg_ind, api
    published_at TIMESTAMPTZ,          -- when this snapshot was public
    pit_estimated BOOLEAN,
    doc VARCHAR,                       -- circular number or file name
    PRIMARY KEY (effective_date, list_name, symbol, source)
);
-- GSM changes announced by circular (before REG_IND exists there is no full GSM list)
CREATE TABLE IF NOT EXISTS mkt_surveillance_changes (
    effective_date DATE NOT NULL,
    list_name VARCHAR NOT NULL,
    symbol VARCHAR NOT NULL,
    isin VARCHAR,
    action VARCHAR NOT NULL,
    stage VARCHAR,
    prev_stage VARCHAR,
    published_at TIMESTAMPTZ,
    pit_estimated BOOLEAN,
    doc VARCHAR,
    PRIMARY KEY (effective_date, list_name, symbol, action, doc)
);
ALTER TABLE mkt_surveillance_snapshot ADD COLUMN IF NOT EXISTS carried BOOLEAN;
-- one row per snapshot taken, so an empty list is distinguishable from a missing day
CREATE TABLE IF NOT EXISTS mkt_surveillance_snapshot_log (
    effective_date DATE NOT NULL,
    list_name VARCHAR NOT NULL,
    source VARCHAR NOT NULL,
    published_at TIMESTAMPTZ,
    pit_estimated BOOLEAN,
    doc VARCHAR,
    members INTEGER,
    PRIMARY KEY (effective_date, list_name, source)
);
"""


# -- circulars --------------------------------------------------------------------------------
def circular_list_url(start: date, end: date) -> str:
    return (f"{NSE_WWW}/api/circulars?fromDate={start:%d-%m-%Y}&toDate={end:%d-%m-%Y}"
            f"&dept=SURV")


def classify_circular(subject: str) -> str | None:
    s = clean_text(subject).lower()
    if "applicability" in s and "short" in s and "additional surveillance" in s:
        return "asm_st"
    if "applicability of additional surveillance measure" in s and "ibc" not in s:
        return "asm_lt"
    if "applicability" in s and "enhanced surveillance" in s:
        return "esm"
    if "graded surveillance" in s and "moving to stage" in s:
        return "gsm_move"
    if "graded surveillance" in s and "relaxation" in s:
        return "gsm_relax"
    return None


def parse_circular_list(raw: bytes) -> list[dict]:
    """Circular listing JSON -> [{list_name, number, date, url, subject}] for list circulars."""
    data = json.loads(raw)
    out = []
    for r in data.get("data", []) if isinstance(data, dict) else data:
        kind = classify_circular(r.get("sub", ""))
        if kind is None:
            continue
        link = (r.get("circFilelink") or "").replace("nsearchives.nseindia.in",
                                                     "nsearchives.nseindia.com")
        d = datetime.strptime(r["cirDate"], "%Y%m%d").date()
        out.append({"list_name": kind, "number": str(r.get("circNumber")), "date": d,
                    "url": link, "subject": clean_text(r.get("sub")),
                    "file": r.get("circFilename")})
    return out


_WEF = re.compile(r"w\.?\s*e\.?\s*f\.?\s*:?\s*([A-Za-z]+\s*\d{1,2}\s*,?\s*\d{4})", re.IGNORECASE)


def _wef(text: str) -> date | None:
    m = _WEF.search(text)
    if not m:
        return None
    s = re.sub(r"\s+", " ", m.group(1).replace(",", ", ")).replace(" ,", ",").strip()
    s = re.sub(r"(\d)\s*,?\s*(\d{4})$", r"\1, \2", s)
    return parse_date(s)


def _sheet_rows(rows: list[list[str]]) -> list[dict]:
    """Rows under a 'Symbol ... ISIN [Stage]' header."""
    out, cols = [], None
    for r in rows:
        low = [c.strip().lower() for c in r]
        if "symbol" in low:
            cols = {name: low.index(name) for name in ("symbol", "isin", "stage") if name in low}
            continue
        if cols is None:
            continue
        sym = r[cols["symbol"]].strip() if len(r) > cols["symbol"] else ""
        if not sym or sym.lower() in ("nil", "symbol") or " " in sym:
            continue
        isin = r[cols["isin"]].strip() if "isin" in cols and len(r) > cols["isin"] else None
        stage = r[cols["stage"]].strip() if "stage" in cols and len(r) > cols["stage"] else None
        out.append({"symbol": sym.upper(), "isin": isin or None, "stage": stage or None})
    return out


def parse_circular_zip(content: bytes, list_name: str, circ_date: date
                       ) -> tuple[date, dict[str, list[dict]], datetime | None]:
    """-> (effective date, {list_name: members}, newest file time in the zip as IST).
    The consolidated sheet gives the full list; the IBC sheet (LT circulars) is 'asm_ibc'."""
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        newest = max((datetime(*i.date_time, tzinfo=IST) for i in infos), default=None)
        xlsx = [i for i in infos if i.filename.lower().endswith(".xlsx")]
        if not xlsx:
            raise ValueError(f"no xlsx in circular zip: {[i.filename for i in infos]}")
        sheets = read_xlsx(zf.read(xlsx[0]))
    effective = None
    for rows in sheets.values():
        for r in rows[:3]:
            effective = effective or _wef(" ".join(r))
    if effective is None:
        effective = circ_date + timedelta(days=1)
    lists: dict[str, list[dict]] = {}
    for name, rows in sheets.items():
        n = name.lower()
        title = " ".join(rows[0]).lower() if rows else ""
        if not (n.startswith("consolidated") or title.startswith("consolidated")):
            continue
        if "ibc" in n or "insolvency" in title:
            target = "asm_ibc"
        elif "ica" in re.findall(r"[a-z]+", n) or "inter creditor" in title:
            target = "asm_ica"  # ASM for companies under an Inter-Creditor Agreement
        else:
            target = list_name
        lists[target] = _sheet_rows(rows)
    if not lists:
        raise ValueError(f"no consolidated sheet for {list_name}: {list(sheets)}")
    return effective, lists, newest


_STAGE_IN_SUBJECT = re.compile(r"stage\s+([0IVX]+)\b", re.IGNORECASE)
_EFFECT = re.compile(r"(?:with\s+effect\s+from|w\.?\s*e\.?\s*f\.?)\s*:?\s*([A-Za-z]+\s*\d{1,2}\s*,?"
                     r"\s*\d{4})", re.IGNORECASE)
_GSM_ROW = re.compile(r"^\s*\d{1,3}\s+([A-Z0-9&\-]{2,20})\s+.*?\b(IN[A-Z0-9]{10})\b")
_LOWER = {"I": "0", "II": "I", "III": "II", "IV": "III", "V": "IV", "VI": "V"}


def _effect_date(text: str) -> date | None:
    m = _EFFECT.search(text)
    if not m:
        return None
    s = re.sub(r"\s+", " ", m.group(1)).strip()
    s = re.sub(r"(\d)\s*,?\s*(\d{4})$", r"\1, \2", s)
    return parse_date(s)


def parse_gsm_move_pdf(content: bytes, subject: str, circ_date: date) -> tuple[date, list[dict]]:
    """'List of Securities moving to Stage N of GSM' -> (effective date, changes). Stage I
    is the first active GSM stage, so a move to it counts as an entry."""
    import pdfplumber

    with pdfplumber.open(io.BytesIO(content)) as pdf:
        text = "\n".join(p.extract_text() or "" for p in pdf.pages)
    m = _STAGE_IN_SUBJECT.search(subject) or _STAGE_IN_SUBJECT.search(text)
    stage = m.group(1).upper() if m else None
    eff = _effect_date(text) or next_session(circ_date)
    rows, seen = [], set()
    for line in text.splitlines():
        r = _GSM_ROW.match(line)
        if r and r.group(1) not in seen:
            seen.add(r.group(1))
            rows.append({"symbol": r.group(1), "isin": r.group(2),
                         "action": "entry" if stage == "I" else "stage_change",
                         "stage": stage, "prev_stage": None})
    return eff, rows


def parse_gsm_relax_zip(content: bytes, circ_date: date
                        ) -> tuple[date, list[dict], datetime | None]:
    """'GSM - Periodic relaxation' zip: xlsx of securities moving one stage down. From stage
    I that means leaving the active GSM stages (exit)."""
    import pdfplumber

    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        newest = max((datetime(*i.date_time, tzinfo=IST) for i in infos), default=None)
        sheets: dict[str, list[list[str]]] = {}
        text = ""
        for i in infos:
            name = i.filename.lower()
            if name.endswith(".xlsx"):
                sheets.update(read_xlsx(zf.read(i)))
            elif name.endswith(".pdf"):
                with pdfplumber.open(io.BytesIO(zf.read(i))) as pdf:
                    text += "\n".join(p.extract_text() or "" for p in pdf.pages)
    eff = _effect_date(text) or next_session(circ_date)
    rows = []
    for sheet in sheets.values():
        cols = None
        for r in sheet:
            low = [c.strip().lower() for c in r]
            if "symbol" in low:
                cols = {"symbol": low.index("symbol"),
                        "isin": low.index("isin") if "isin" in low else None,
                        "from": next((i for i, c in enumerate(low) if "stage" in c), None)}
                continue
            if cols is None or len(r) <= cols["symbol"] or not r[cols["symbol"]].strip():
                continue
            frm = r[cols["from"]].strip().upper() if cols["from"] is not None and \
                len(r) > cols["from"] else None
            to = _LOWER.get(frm or "")
            rows.append({"symbol": r[cols["symbol"]].strip().upper(),
                         "isin": r[cols["isin"]].strip() if cols["isin"] is not None and
                         len(r) > cols["isin"] else None,
                         "action": "exit" if frm == "I" else "stage_change",
                         "stage": None if frm == "I" else to, "prev_stage": frm})
    return eff, rows, newest


def write_changes(store, eff: date, list_name: str, rows: list[dict], published_at: datetime,
                  estimated: bool, doc: str) -> int:
    store.con.execute(SNAPSHOT_SCHEMA)
    store.con.execute("DELETE FROM mkt_surveillance_changes WHERE doc = ?", [doc])
    if not rows:
        return 0
    df = pd.DataFrame(rows).drop_duplicates(["symbol", "action"])
    df = df.assign(effective_date=eff, list_name=list_name, published_at=published_at,
                   pit_estimated=estimated, doc=doc)
    store.con.register("_chg", df)
    store.con.execute("INSERT OR REPLACE INTO mkt_surveillance_changes BY NAME "
                      "SELECT * FROM _chg")
    store.con.unregister("_chg")
    return len(df)


# -- REG_IND ----------------------------------------------------------------------------------
REG_COLUMNS = {"gsm": "GSM", "asm_lt": "Long_Term_Additional_Surveillance_Measure",
               "asm_st": "Short_Term_Additional_Surveillance_Measure", "esm": "ESM"}


def reg_ind_url(d: date) -> str:
    return f"{NSE_ARCHIVES}/content/cm/REG_IND{d:%d%m%y}.csv"


def parse_reg_ind(raw: bytes) -> dict[str, list[dict]]:
    """REG_IND csv -> {list_name: [{symbol, series, stage}]}. 100 means not on the list."""
    return parse_reg_ind_full(raw)[0]


def parse_reg_ind_full(raw: bytes) -> tuple[dict[str, list[dict]], set[str]]:
    """-> (lists, universe). The file covers only securities tradable in that session, so a
    stock missing from it (e.g. GSM stage III+, traded once a week) is not an exit."""
    text = raw.decode("utf-8-sig", errors="replace")
    reader = csv.reader(io.StringIO(text))
    header = [h.strip() for h in next(reader)]
    idx = {}
    for name, prefix in REG_COLUMNS.items():
        hits = [i for i, h in enumerate(header) if h == prefix or h.startswith(prefix + " ")]
        if hits:
            idx[name] = hits[0]
    sym_i, ser_i = header.index("Symbol"), header.index("Series")
    out: dict[str, list[dict]] = {k: [] for k in idx}
    universe: set[str] = set()
    for row in reader:
        if len(row) <= max(idx.values()):
            continue
        universe.add(row[sym_i].strip().upper())
        for name, i in idx.items():
            v = row[i].strip()
            if v in ("", "100"):
                continue
            try:
                stage = ROMAN.get(int(float(v)), v)
            except ValueError:
                stage = v
            out[name].append({"symbol": row[sym_i].strip().upper(), "isin": None,
                              "series": row[ser_i].strip(), "stage": stage})
    return out, universe


CARRY_SESSIONS = 10  # a weekly-traded stock reappears within this many sessions


def carry_forward(store, list_name: str, eff: date, members: list[dict],
                  universe: set[str]) -> list[dict]:
    """Add back names that were on the list in recent REG_IND snapshots (seen in the file
    within CARRY_SESSIONS sessions) but are missing from today's file altogether."""
    store.con.execute(SNAPSHOT_SCHEMA)
    recent = [r[0] for r in store.con.execute(
        "SELECT effective_date FROM mkt_surveillance_snapshot_log WHERE list_name = ? AND "
        "source = 'reg_ind' AND effective_date < ? ORDER BY effective_date DESC LIMIT ?",
        [list_name, eff, CARRY_SESSIONS]).fetchall()]
    if not recent:
        return members
    rows = store.con.execute(
        "SELECT effective_date, symbol, isin, stage, coalesce(carried, false) FROM "
        "mkt_surveillance_snapshot WHERE list_name = ? AND source = 'reg_ind' AND "
        "list_contains(?, effective_date)", [list_name, recent]).fetchall()
    latest = {sym: (isin, stage, carried) for d, sym, isin, stage, carried in rows
              if d == recent[0]}
    seen_in_file = {sym for d, sym, isin, stage, carried in rows if not carried}
    have = {m["symbol"] for m in members}
    extra = [{"symbol": sym, "isin": isin, "stage": stage, "carried": True}
             for sym, (isin, stage, _) in latest.items()
             if sym not in have and sym not in universe and sym in seen_in_file]
    return members + extra


def reg_ind_published(file_date: date, headers: dict | None) -> tuple[datetime, bool]:
    """Last-Modified when the server gives one on the file date or the day after, else the
    file date at 20:00 IST (estimated)."""
    lm = (headers or {}).get("last-modified")
    if lm:
        try:
            ts = parsedate_to_datetime(lm).astimezone(IST)
            if file_date <= ts.date() <= file_date + timedelta(days=1):
                return ts, False
        except (TypeError, ValueError):
            pass
    return at_ist(file_date, time(20, 0)), True


def next_session(d: date, trading_days: list[date] | None = None,
                 holidays: set[date] | None = None) -> date:
    """First session after d: from loaded bars when d is inside them, else the next weekday
    that is not a known holiday."""
    if trading_days and d < trading_days[-1]:
        later = [t for t in trading_days if t > d]
        if later:
            return later[0]
    n = d + timedelta(days=1)
    while n.weekday() >= 5 or n in (holidays or set()):
        n += timedelta(days=1)
    return n


# -- live API ---------------------------------------------------------------------------------
API_URLS = {"asm": f"{NSE_WWW}/api/reportASM", "gsm": f"{NSE_WWW}/api/reportGSM",
            "esm": f"{NSE_WWW}/api/reportESM"}
_STAGE_RE = re.compile(r"stage\s*([0IVX]+)", re.IGNORECASE)


def parse_api(kind: str, raw: bytes) -> dict[str, list[dict]]:
    data = json.loads(raw)
    out: dict[str, list[dict]] = {}

    def stage_of(r: dict, field: str) -> str | None:
        v = str(r.get(field) or "")
        m = _STAGE_RE.search(v) or _STAGE_RE.search(str(r.get("survDesc") or ""))
        if m:
            return m.group(1).upper()
        return v.strip() or None

    if kind == "asm":
        for key, name in (("longterm", "asm_lt"), ("shortterm", "asm_st")):
            out[name] = [{"symbol": r["symbol"].strip().upper(), "isin": r.get("isin"),
                          "stage": stage_of(r, "asmSurvIndicator")}
                         for r in (data.get(key) or {}).get("data", [])]
    elif kind == "esm":
        out["esm"] = [{"symbol": r["symbol"].strip().upper(), "isin": r.get("isin"),
                       "stage": stage_of(r, "esmSurvIndicator")} for r in data]
    elif kind == "gsm":
        rows = []
        for r in data:
            m = re.search(r"GSM\s*([0IVX]+)", str(r.get("survCode") or ""), re.IGNORECASE)
            stage = m.group(1).upper() if m else str(r.get("gsmStage") or "").strip() or None
            rows.append({"symbol": r["symbol"].strip().upper(), "isin": r.get("isin"),
                         "stage": stage})
        out["gsm"] = rows
    return out


# -- snapshots -> events ------------------------------------------------------------------------
def diff_snapshots(snaps: list[dict], list_name: str) -> list[dict]:
    """snaps: [{effective_date, published_at, pit_estimated, doc, members: {symbol: (isin,
    stage)}}] for one list and source, any order. -> change dicts (entry, exit,
    stage_change). The first snapshot is the baseline."""
    changes = []
    ordered = sorted(snaps, key=lambda s: (s["effective_date"], s["published_at"]))
    prev = None
    for snap in ordered:
        cur = snap["members"]
        if prev is not None:
            pm = prev["members"]
            gap = (snap["effective_date"] - prev["effective_date"]).days
            for sym in sorted(set(cur) | set(pm)):
                if sym in cur and sym not in pm:
                    action, old, new = "entry", None, cur[sym][1]
                elif sym in pm and sym not in cur:
                    action, old, new = "exit", pm[sym][1], None
                elif cur[sym][1] != pm[sym][1]:
                    action, old, new = "stage_change", pm[sym][1], cur[sym][1]
                else:
                    continue
                isin = (cur.get(sym) or pm.get(sym))[0]
                changes.append({
                    "list_name": list_name, "symbol": sym, "isin": isin, "action": action,
                    "stage": new, "prev_stage": old, "effective_date": snap["effective_date"],
                    "published_at": snap["published_at"],
                    "pit_estimated": snap["pit_estimated"], "doc": snap["doc"],
                    "prev_effective_date": prev["effective_date"], "gap_days": gap,
                })
        prev = snap
    return changes


def changes_to_events(changes: list[dict], fetched_at: datetime) -> list[Event]:
    evs = []
    for c in changes:
        stage_num = _ROMAN_BACK.get(c["stage"] or "", None)
        prev_num = _ROMAN_BACK.get(c["prev_stage"] or "", None)
        payload = {
            "list_name": c["list_name"], "action": c["action"],
            "effective_date": c["effective_date"].isoformat(), "stage": c["stage"],
            "prev_stage": c["prev_stage"],
            "stage_direction": None if stage_num is None or prev_num is None else (
                "up" if stage_num > prev_num else "down"),
            "doc": c["doc"], "gap_days": c["gap_days"],
            "prev_effective_date": c["prev_effective_date"].isoformat(),
        }
        evs.append(Event(
            source=EVENT_SOURCE, event_type=EventType.SURVEILLANCE_CHANGE,
            natural_key=f"{c['list_name']}|{c['symbol']}|{c['effective_date']:%Y-%m-%d}|"
                        f"{c['action']}|{c['stage'] or ''}",
            event_date=c["effective_date"], first_public_at=c["published_at"],
            fetched_at=fetched_at, payload=payload, isin=c["isin"], symbol=c["symbol"],
            exchange="NSE", source_url=None, pit_estimated=bool(c["pit_estimated"]),
        ))
    return evs


def write_snapshot(store, effective: date, list_name: str, source: str, members: list[dict],
                   published_at: datetime, estimated: bool, doc: str) -> int:
    store.con.execute(SNAPSHOT_SCHEMA)
    store.con.execute("DELETE FROM mkt_surveillance_snapshot WHERE effective_date = ? AND "
                      "list_name = ? AND source = ?", [effective, list_name, source])
    if members:
        df = pd.DataFrame(members).drop_duplicates("symbol", keep="last")
        df = df.assign(effective_date=effective, list_name=list_name, source=source,
                       published_at=published_at, pit_estimated=estimated, doc=doc)
        if "carried" not in df.columns:
            df["carried"] = False
        df["carried"] = df["carried"].fillna(False).astype(bool)
        df = df[["effective_date", "list_name", "symbol", "isin", "stage", "source",
                 "published_at", "pit_estimated", "doc", "carried"]]
        store.con.register("_snap", df)
        store.con.execute("INSERT INTO mkt_surveillance_snapshot BY NAME SELECT * FROM _snap")
        store.con.unregister("_snap")
    store.con.execute("INSERT OR REPLACE INTO mkt_surveillance_snapshot_log VALUES "
                      "(?, ?, ?, ?, ?, ?, ?)", [effective, list_name, source, published_at,
                                                estimated, doc, len(members)])
    return len(members)


def rebuild_events(store, fetched_at: datetime) -> int:
    """Diff each list's snapshot series into events: circular snapshots before the first
    REG_IND snapshot of that list, REG_IND from there on. Changes on the switch date carry
    `source_switch: true`."""
    store.con.execute(SNAPSHOT_SCHEMA)
    # events are a pure function of the stored snapshots: rebuild them from scratch so a
    # corrected snapshot cannot leave stale events behind (ids are deterministic)
    store.con.execute("DELETE FROM events WHERE source = ?", [EVENT_SOURCE])
    total = 0
    for list_name, sources in SERIES_SOURCES.items():
        reg_start = store.con.execute(
            "SELECT min(effective_date) FROM mkt_surveillance_snapshot_log WHERE list_name = ? "
            "AND source = 'reg_ind'", [list_name]).fetchall()[0][0]
        logs = store.con.execute(
            "SELECT effective_date, published_at, pit_estimated, doc, source FROM "
            "mkt_surveillance_snapshot_log WHERE list_name = ? AND list_contains(?, source) "
            "ORDER BY effective_date, published_at", [list_name, list(sources)]).fetchall()
        logs = [r for r in logs if reg_start is None or
                (r[4] == "circular" and r[0] < reg_start) or (r[4] == "reg_ind")]
        # REG_IND files for weekend special sessions (Budget days, Muhurat, DR drills) list a
        # different universe; they would add spurious exit/entry pairs
        logs = [r for r in logs if not (r[4] == "reg_ind" and r[0].weekday() >= 5)]
        if not logs:
            continue
        rows = store.con.execute(
            "SELECT effective_date, source, symbol, isin, stage FROM mkt_surveillance_snapshot "
            "WHERE list_name = ? AND list_contains(?, source)",
            [list_name, list(sources)]).fetchall()
        members: dict[tuple, dict[str, tuple]] = {}
        for eff, src, sym, isin, stage in rows:
            members.setdefault((eff, src), {})[sym] = (isin, stage)
        snaps = [{"effective_date": eff, "published_at": pub.astimezone(IST),
                  "pit_estimated": est, "doc": doc, "members": members.get((eff, src), {})}
                 for eff, pub, est, doc, src in logs]
        changes = diff_snapshots(snaps, list_name)
        evs = changes_to_events(changes, fetched_at)
        if reg_start is not None:
            # changes on the switch date, and in the first week of the REG_IND series (weekly-
            # traded names are missing from its first files), are start-up artefacts
            for e, c in zip(evs, changes, strict=True):
                if reg_start <= c["effective_date"] < reg_start + timedelta(days=7):
                    e.payload["source_switch"] = True
        total += store.upsert_events(evs)
    # GSM changes from circulars, only before the REG_IND series starts (no double counting)
    first = store.con.execute(
        "SELECT min(effective_date) FROM mkt_surveillance_snapshot_log WHERE list_name = 'gsm' "
        "AND source = 'reg_ind'").fetchall()[0][0]
    rows = store.con.execute(
        "SELECT effective_date, symbol, isin, action, stage, prev_stage, published_at, "
        "pit_estimated, doc FROM mkt_surveillance_changes WHERE list_name = 'gsm' "
        "AND (? IS NULL OR effective_date < ?) ORDER BY effective_date",
        [first, first]).fetchall()
    changes = [{"list_name": "gsm", "symbol": sym, "isin": isin, "action": action,
                "stage": stage, "prev_stage": prev, "effective_date": eff,
                "published_at": pub.astimezone(IST), "pit_estimated": est, "doc": doc,
                "prev_effective_date": eff, "gap_days": None}
               for eff, sym, isin, action, stage, prev, pub, est, doc in rows]
    for c in changes:
        if c["action"] == "stage_change" and c["prev_stage"] is None:
            c["stage_direction_hint"] = "up"
    evs = changes_to_events(changes, fetched_at)
    for e, c in zip(evs, changes, strict=True):
        e.payload["from_circular"] = True
        if c.get("stage_direction_hint"):
            e.payload["stage_direction"] = c["stage_direction_hint"]
    total += store.upsert_events(evs)
    return total


# -- collection -------------------------------------------------------------------------------
def collect_range(start: date, end: date, store_path=None, offline: bool = False,
                  force: bool = False, fetcher=None, progress=print,
                  keep_recent_circulars: bool = False) -> dict[str, int]:
    from alphaprint.core.http import Fetcher
    from alphaprint.core.timeutil import now_ist
    from alphaprint.engine.market.common import (
        PARSE_ERRORS,
        RawCache,
        daterange,
        done_keys,
        fetch_raw,
        open_store,
        write_log,
    )

    today = now_ist().date()
    fetcher = None if offline else (fetcher or Fetcher())
    stats = {"circulars": 0, "reg_ind": 0, "events": 0, "errors": 0}
    with open_store(store_path) as s:
        s.con.execute(SNAPSHOT_SCHEMA)
        done_list = done_keys(s, SRC_CIRC_LIST)
        done_circ = done_keys(s, SRC_CIRC)
        done_reg = done_keys(s, SRC_REG)
        days = [r[0] for r in s.con.execute(
            "SELECT DISTINCT trade_date FROM prices_daily ORDER BY 1").fetchall()]
        try:
            holidays = market_calendar.refresh(s, fetcher, offline=offline)
        except PARSE_ERRORS as exc:
            progress(f"holiday list: {exc!r}")
            holidays = market_calendar.known(s)
    # 1) circular listings by month, then each list circular
    list_cache, circ_cache = RawCache(SRC_CIRC_LIST), RawCache(SRC_CIRC)
    circulars: list[dict] = []
    for a, b in month_chunks(start, end):
        key = f"{a:%Y%m%d}_{b:%Y%m%d}"
        final = b < today - timedelta(days=3)
        log: list[dict] = []
        if offline and list_cache.get(key) is None:
            continue
        res = fetch_raw(fetcher, SRC_CIRC_LIST, key, circular_list_url(a, b), "json",
                        list_cache, log, refresh=not final and not offline and key in done_list)
        if res.content:
            try:
                circulars += parse_circular_list(res.content)
            except PARSE_ERRORS as exc:
                progress(f"circular list {key}: {exc!r}")
        if log:
            with open_store(store_path) as s:
                write_log(s, log)
    for c in sorted(circulars, key=lambda c: (c["date"], c["number"])):
        if c["date"] > REG_IND_START + timedelta(days=CIRCULAR_OVERLAP_DAYS) and \
                not keep_recent_circulars:
            continue  # REG_IND carries the full lists from here on
        key = f"{c['list_name']}_{c['number']}"
        if key in done_circ and not force:
            continue
        if offline and circ_cache.get(key) is None:
            continue
        log = []
        ext = c["url"].rsplit(".", 1)[-1].lower() if "." in c["url"] else "zip"
        res = fetch_raw(fetcher, SRC_CIRC, key, c["url"], ext, circ_cache, log,
                        keep_headers=True)
        if not res.content:
            with open_store(store_path) as s:
                write_log(s, log)
            continue
        if c["list_name"] in ("gsm_move", "gsm_relax"):
            try:
                if c["list_name"] == "gsm_move":
                    eff, rows = parse_gsm_move_pdf(res.content, c["subject"], c["date"])
                    pub, est = reg_ind_published(c["date"], res.headers)
                else:
                    eff, rows, newest = parse_gsm_relax_zip(res.content, c["date"])
                    pub, est = ((newest + timedelta(minutes=30), True)
                                if newest and newest.date() == c["date"]
                                else (at_ist(c["date"], time(20, 0)), True))
            except (*PARSE_ERRORS, zipfile.BadZipFile) as exc:
                stats["errors"] += 1
                progress(f"circular {key}: {exc!r}")
                for e in log:
                    e["status"], e["error"] = "parse_error", repr(exc)[:500]
                with open_store(store_path) as s:
                    write_log(s, log)
                continue
            with open_store(store_path) as s:
                n = write_changes(s, eff, "gsm", rows, pub, est, f"NSE/SURV/{c['number']}")
                for e in log:
                    e["rows"] = n
                write_log(s, log)
            stats["circulars"] += 1
            continue
        try:
            eff, lists, newest = parse_circular_zip(res.content, c["list_name"], c["date"])
        except (*PARSE_ERRORS, zipfile.BadZipFile) as exc:
            stats["errors"] += 1
            progress(f"circular {key}: {exc!r}")
            for e in log:
                e["status"], e["error"] = "parse_error", repr(exc)[:500]
            with open_store(store_path) as s:
                write_log(s, log)
            continue
        # published: zip files are written ~17:00-18:00 IST; allow 30 minutes to upload
        pub = (newest + timedelta(minutes=30)) if newest and newest.date() == c["date"] \
            else at_ist(c["date"], time(20, 0))
        with open_store(store_path) as s:
            n = 0
            doc = f"NSE/SURV/{c['number']}"
            s.con.execute(SNAPSHOT_SCHEMA)
            for table in ("mkt_surveillance_snapshot", "mkt_surveillance_snapshot_log"):
                s.con.execute(f"DELETE FROM {table} WHERE doc = ?", [doc])  # re-parse cleanly
            for name, members in lists.items():
                n += write_snapshot(s, eff, name, "circular", members, pub, True, doc)
            for e in log:
                e["rows"] = n
            write_log(s, log)
        stats["circulars"] += 1
    # 2) REG_IND daily files
    reg_cache = RawCache(SRC_REG)
    for d in daterange(max(start, REG_IND_START), end):
        key = f"REG_IND_{d:%Y-%m-%d}"
        recent = (today - d).days <= 7
        if key in done_reg and not force and not recent:
            continue
        if offline and reg_cache.get(key) is None:
            continue
        log = []
        res = fetch_raw(fetcher, SRC_REG, key, reg_ind_url(d), "csv", reg_cache, log,
                        keep_headers=True)
        if res.content:
            try:
                lists, universe = parse_reg_ind_full(res.content)
            except PARSE_ERRORS as exc:
                stats["errors"] += 1
                progress(f"{key}: {exc!r}")
                lists, universe = {}, set()
            pub, est = reg_ind_published(d, res.headers)
            eff = next_session(d, days, holidays)
            with open_store(store_path) as s:
                for name, members in lists.items():
                    members = carry_forward(s, name, eff, members, universe)
                    write_snapshot(s, eff, name, "reg_ind", members, pub, est,
                                   f"REG_IND{d:%d%m%y}")
                write_log(s, log)
            stats["reg_ind"] += 1
        elif log:
            with open_store(store_path) as s:
                write_log(s, log)
    with open_store(store_path) as s:
        stats["events"] = rebuild_events(s, now_ist())
    return stats


def collect_live(store_path=None, fetcher=None) -> dict[str, int]:
    """Snapshot the live lists (in force for the current session) into the snapshot table
    with source 'api'. They are kept for cross-checks; events come from circulars/REG_IND."""
    from alphaprint.core.http import Fetcher
    from alphaprint.core.timeutil import now_ist
    from alphaprint.engine.market.common import RawCache, fetch_raw, open_store, write_log

    fetcher = fetcher or Fetcher()
    now = now_ist()
    stats = {}
    for kind, url in API_URLS.items():
        log: list[dict] = []
        res = fetch_raw(fetcher, SRC_API, f"{kind}_{now:%Y%m%dT%H%M}", url, "json",
                        RawCache(SRC_API), log)
        lists = parse_api(kind, res.content) if res.content else {}
        with open_store(store_path) as s:
            for name, members in lists.items():
                stats[name] = write_snapshot(s, now.date(), name, "api", members, now, False,
                                             url)
            write_log(s, log)
    return stats
