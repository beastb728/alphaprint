from datetime import date
from pathlib import Path

from alphaprint.core.timeutil import ist
from alphaprint.engine.market import surveillance as sv
from alphaprint.engine.market.xlsx import excel_date, read_xlsx

FIX = Path(__file__).parents[2] / "fixtures" / "engine" / "market"


def test_classify_circular_subjects():
    assert sv.classify_circular(
        "Applicability of Short-Term Additional Surveillance Measure (ST-ASM)") == "asm_st"
    assert sv.classify_circular(
        "Applicability of Short Term Additional Surveillance Measure (ST-ASM)") == "asm_st"
    assert sv.classify_circular("Applicability of Additional Surveillance Measure (ASM)") == \
        "asm_lt"
    assert sv.classify_circular("Applicability of Additional Surveillance Measure under IBC") \
        is None
    assert sv.classify_circular("Applicability of Enhanced Surveillance Measure (ESM)") == "esm"
    assert sv.classify_circular("SEBI Order in the matter of X") is None


def test_parse_circular_listing_rewrites_host():
    items = sv.parse_circular_list((FIX / "circulars_surv_sample.json").read_bytes())
    kinds = {i["list_name"] for i in items}
    assert {"asm_st", "asm_lt", "esm"} <= kinds <= {"asm_st", "asm_lt", "esm", "gsm_move",
                                                     "gsm_relax"}
    assert "gsm_relax" in kinds  # SURV57035, periodic relaxation
    st = next(i for i in items if i["number"] == "57031")
    assert st["date"] == date(2023, 6, 9)
    assert st["url"] == "https://nsearchives.nseindia.com/content/circulars/SURV57031.zip"


def test_xlsx_reader_reads_shared_strings():
    import zipfile

    z = zipfile.ZipFile(FIX / "SURV57031_st_asm.zip")
    sheets = read_xlsx(z.read(z.namelist()[0]))
    assert "Consolidated - ST ASM" in sheets
    assert sheets["Annexure I"][2][:2] == ["Sr. No.", "Symbol"]
    assert excel_date("45089") == date(2023, 6, 12)


def test_parse_st_asm_circular():
    eff, lists, newest = sv.parse_circular_zip(
        (FIX / "SURV57031_st_asm.zip").read_bytes(), "asm_st", date(2023, 6, 9))
    assert eff == date(2023, 6, 12)
    members = lists["asm_st"]
    assert len(members) == 32
    assert members[0] == {"symbol": "EMUDHRA", "isin": "INE01QM01018", "stage": "I"}
    assert newest.date() == date(2023, 6, 9) and newest.hour == 17


def test_parse_2020_lt_asm_circular_with_ibc_sheet():
    eff, lists, _ = sv.parse_circular_zip(
        (FIX / "SURV43391_lt_asm.zip").read_bytes(), "asm_lt", date(2020, 1, 31))
    assert eff == date(2020, 2, 1)  # budget-day Saturday session
    assert {"asm_lt", "asm_ibc"} <= set(lists)
    assert lists["asm_lt"][0]["symbol"] == "RELCAPITAL"
    assert {m["stage"] for m in lists["asm_lt"]} <= {"I", "II", "III", "IV"}
    assert any(m["symbol"] == "ALOKTEXT" for m in lists["asm_ibc"])


def test_parse_esm_circular():
    eff, lists, _ = sv.parse_circular_zip(
        (FIX / "SURV57028_esm.zip").read_bytes(), "esm", date(2023, 6, 9))
    assert eff == date(2023, 6, 12)
    assert len(lists["esm"]) > 50
    assert {m["stage"] for m in lists["esm"]} <= {"I", "II"}


def test_parse_reg_ind_both_layouts():
    old = sv.parse_reg_ind((FIX / "REG_IND241224.csv").read_bytes())  # 24 Dec 2024, 27 cols
    assert {m["symbol"]: m["stage"] for m in old["asm_lt"]} == {"HUBTOWN": "IV"}
    assert {m["symbol"] for m in old["esm"]} == {"20MICRONS", "WINNY"}
    assert old["asm_st"] == [] and old["gsm"] == []
    new = sv.parse_reg_ind((FIX / "REG1_IND241226.csv").read_bytes())  # 2026, 63 cols
    lt = {m["symbol"]: m["stage"] for m in new["asm_lt"]}
    assert lt == {"AAATECH": "I", "HUBTOWN": "I"}  # RELIANCE (100 everywhere) absent
    assert [m["symbol"] for m in new["asm_st"]] == ["ACSTECH"]
    assert {m["symbol"]: m["stage"] for m in new["gsm"]} == {"AGSTRA": "0", "WINNY": "0"}
    assert {m["symbol"]: m["stage"] for m in new["esm"]} == {"21STCENMGM": "I"}


def test_reg_ind_publication_time():
    ts, est = sv.reg_ind_published(date(2026, 12, 24),
                                   {"last-modified": "Thu, 24 Dec 2026 14:30:03 GMT"})
    assert ts == ist(2026, 12, 24, 20, 0, 3) and not est
    ts, est = sv.reg_ind_published(date(2026, 12, 24), None)
    assert ts == ist(2026, 12, 24, 20, 0) and est
    assert sv.next_session(date(2026, 12, 24)) == date(2026, 12, 25)  # weekday fallback
    assert sv.next_session(date(2026, 12, 24), [date(2026, 12, 24), date(2026, 12, 28)]) == \
        date(2026, 12, 28)


def test_parse_live_api():
    asm = sv.parse_api("asm", (FIX / "api_reportASM.json").read_bytes())
    assert asm["asm_lt"][0] == {"symbol": "AAATECH", "isin": "INE0D0U01013", "stage": "I"}
    gsm = sv.parse_api("gsm", (FIX / "api_reportGSM.json").read_bytes())["gsm"]
    assert gsm[0]["symbol"] == "AGSTRA" and gsm[0]["stage"] == "0"
    esm = sv.parse_api("esm", (FIX / "api_reportESM.json").read_bytes())["esm"]
    assert esm[0]["stage"] == "I"


def _snap(d, members, hour=18):
    return {"effective_date": d, "published_at": ist(d.year, d.month, d.day - 1, hour),
            "pit_estimated": True, "doc": f"c{d.day}", "members": members}


def test_diff_entry_exit_stage_change_and_baseline():
    s1 = _snap(date(2023, 6, 12), {"A": ("INE1", "I"), "B": ("INE2", "I")})
    s2 = _snap(date(2023, 6, 13), {"A": ("INE1", "II"), "C": ("INE3", "I")})
    changes = sv.diff_snapshots([s2, s1], "asm_st")  # order-independent
    got = {(c["symbol"], c["action"], c["stage"], c["prev_stage"]) for c in changes}
    assert got == {("A", "stage_change", "II", "I"), ("B", "exit", None, "I"),
                   ("C", "entry", "I", None)}
    evs = sv.changes_to_events(changes, ist(2026, 12, 25))
    entry = next(e for e in evs if e.symbol == "C")
    assert entry.payload["list_name"] == "asm_st" and entry.payload["action"] == "entry"
    assert entry.payload["effective_date"] == "2023-06-13"
    assert entry.first_public_at == ist(2023, 6, 12, 18)
    up = next(e for e in evs if e.symbol == "A")
    assert up.payload["stage_direction"] == "up"


def test_snapshots_roundtrip_to_events(store):
    eff1, lists1, _ = sv.parse_circular_zip(
        (FIX / "SURV57031_st_asm.zip").read_bytes(), "asm_st", date(2023, 6, 9))
    members = lists1["asm_st"]
    sv.write_snapshot(store, eff1, "asm_st", "circular", members, ist(2023, 6, 9, 18, 25),
                      True, "NSE/SURV/57031")
    later = members[1:] + [{"symbol": "NEWCO", "isin": "INE999Z01010", "stage": "I"}]
    sv.write_snapshot(store, date(2023, 6, 13), "asm_st", "circular", later,
                      ist(2023, 6, 12, 18, 10), True, "NSE/SURV/57040")
    assert sv.rebuild_events(store, ist(2026, 12, 25)) == 2
    df = store.events(as_of=ist(2023, 6, 12, 18, 10), types=["surveillance_change"])
    assert sorted(p["action"] for p in df.payload) == ["entry", "exit"]
    assert store.events(as_of=ist(2023, 6, 12, 18, 9), types=["surveillance_change"]).empty
    assert sv.rebuild_events(store, ist(2026, 12, 26)) == 2  # idempotent upsert
    assert store.con.execute("SELECT count(*) FROM events").fetchone()[0] == 2


def test_holiday_list_and_next_session(store):
    from alphaprint.engine.market import calendar

    hol = calendar.parse_holidays((FIX / "holidays_2026.json").read_bytes())
    assert hol[date(2026, 12, 25)] == "Christmas" and len(hol) == 20
    assert sv.next_session(date(2026, 12, 24), [date(2026, 12, 24)], set(hol)) == \
        date(2026, 12, 28)


def test_gsm_circular_subjects():
    assert sv.classify_circular(
        "List of Securities moving to Stage II of Graded Surveillance Measure (GSM)") == \
        "gsm_move"
    assert sv.classify_circular(
        "Graded Surveillance Measure (GSM)- Periodic relaxation of Surveillance action") == \
        "gsm_relax"
    assert sv.classify_circular("Graded Surveillance Measure (GSM) Framework - Update") is None


def test_gsm_move_pdf():
    eff, rows = sv.parse_gsm_move_pdf(
        (FIX / "SURV56952_gsm_stage2.pdf").read_bytes(),
        "List of Securities moving to Stage II of Graded Surveillance Measure (GSM)",
        date(2023, 6, 5))
    assert eff == date(2023, 6, 6)
    assert rows == [{"symbol": "EUROTEXIND", "isin": "INE022C01012", "action": "stage_change",
                     "stage": "II", "prev_stage": None}]


def test_gsm_relaxation_zip_and_events(store):
    eff, rows, newest = sv.parse_gsm_relax_zip(
        (FIX / "SURV57035_gsm_relax.zip").read_bytes(), date(2023, 6, 9))
    assert eff == date(2023, 6, 12) and newest.date() == date(2023, 6, 9)
    by = {r["symbol"]: r for r in rows}
    assert by["PDPL"]["action"] == "exit" and by["PDPL"]["prev_stage"] == "I"
    assert by["BLUECOAST"]["action"] == "stage_change" and by["BLUECOAST"]["stage"] == "I"
    sv.write_changes(store, eff, "gsm", rows, ist(2023, 6, 9, 18, 18), True, "NSE/SURV/57035")
    n = sv.rebuild_events(store, ist(2026, 12, 25))
    assert n == len(rows)
    df = store.events(as_of=ist(2023, 6, 10), types=["surveillance_change"])
    blue = next(p for p in df.payload if p["prev_stage"] == "II")
    assert blue["stage_direction"] == "down" and blue["from_circular"]


def test_series_switches_from_circulars_to_reg_ind(store):
    a, b, c = ({"symbol": x, "isin": None, "stage": "I"} for x in "ABC")
    sv.write_snapshot(store, date(2024, 1, 29), "asm_st", "circular", [a, b],
                      ist(2024, 1, 26, 18), True, "c1")
    sv.write_snapshot(store, date(2024, 1, 30), "asm_st", "circular", [a, b, c],
                      ist(2024, 1, 29, 18), True, "c2")  # overlaps REG_IND: ignored
    sv.write_snapshot(store, date(2024, 1, 30), "asm_st", "reg_ind", [a, c],
                      ist(2024, 1, 29, 20), False, "REG_IND290124")
    sv.write_snapshot(store, date(2024, 1, 31), "asm_st", "reg_ind", [c],
                      ist(2024, 1, 30, 20), False, "REG_IND300124")
    sv.rebuild_events(store, ist(2026, 12, 25))
    df = store.events(as_of=ist(2026, 1, 1), types=["surveillance_change"])
    got = sorted((p["effective_date"], p["action"], s, p.get("source_switch", False))
                 for p, s in zip(df.payload, df.symbol, strict=True))
    assert got == [("2024-01-30", "entry", "C", True), ("2024-01-30", "exit", "B", True),
                   ("2024-01-31", "exit", "A", True)]  # first REG_IND week: flagged


def test_ica_circular_is_not_long_term_asm():
    """SURV60447 (Jan 2024) is titled like an LT-ASM circular but lists ASM for companies
    under an Inter-Creditor Agreement; it must not replace the LT-ASM snapshot."""
    eff, lists, _ = sv.parse_circular_zip(
        (FIX / "SURV60447_asm_ica.zip").read_bytes(), "asm_lt", date(2024, 1, 29))
    assert eff == date(2024, 1, 30)
    assert set(lists) == {"asm_ica"}


def test_weekly_traded_names_are_carried_not_exited(store):
    """GSM stage III+ trade once a week; REG_IND lists them only on that day."""
    a = {"symbol": "A", "isin": None, "stage": "0"}
    weekly = {"symbol": "W", "isin": None, "stage": "III"}
    sv.write_snapshot(store, date(2024, 2, 5), "gsm", "reg_ind", [a, weekly],
                      ist(2024, 2, 2, 19), False, "f1")
    tue = sv.carry_forward(store, "gsm", date(2024, 2, 6), [a], universe={"A", "X"})
    assert {m["symbol"] for m in tue} == {"A", "W"} and tue[-1]["carried"]
    sv.write_snapshot(store, date(2024, 2, 6), "gsm", "reg_ind", tue, ist(2024, 2, 5, 19),
                      False, "f2")
    # in today's file with flag 100 (universe has it, not on the list): a real exit
    wed = sv.carry_forward(store, "gsm", date(2024, 2, 7), [a], universe={"A", "W"})
    assert {m["symbol"] for m in wed} == {"A"}
    sv.write_snapshot(store, date(2024, 2, 7), "gsm", "reg_ind", wed, ist(2024, 2, 6, 19),
                      False, "f3")
    sv.rebuild_events(store, ist(2026, 1, 1))
    df = store.events(as_of=ist(2026, 1, 1), types=["surveillance_change"])
    assert [(s, p["action"], p["effective_date"]) for s, p in zip(df.symbol, df.payload,
                                                                    strict=True)] == [
        ("W", "exit", "2024-02-07")]
