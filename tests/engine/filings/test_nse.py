import json
from datetime import date, timedelta

import pytest

from alphaprint.core.models import REQUIRED_PAYLOAD_KEYS, EventType
from alphaprint.core.timeutil import ist
from alphaprint.engine.filings import nse
from alphaprint.engine.filings.common import done_keys
from tests.engine.filings.conftest import FakeFetcher, fx

FETCHED = ist(2026, 12, 25, 10, 0)

PERSON = {"promoter", "promoter_group", "director", "kmp", "designated_person",
          "immediate_relative", "employee", "other"}
TXN = {"buy", "sell", "pledge", "pledge_release", "pledge_invoke", "other"}
MODE = {"market", "off_market", "preferential", "esop", "inter_se", "gift", "rights", "bonus",
        "conversion", "other"}


@pytest.mark.parametrize(("raw", "expected"), [
    ("Promoters", "promoter"), ("Promoter Group", "promoter_group"), ("Director", "director"),
    ("Key Managerial Personnel", "kmp"), ("Employees/Designated Employees", "designated_person"),
    ("Immediate relative", "immediate_relative"), ("Other", "other"), ("-", "other"),
    ("Member of the Promoter Group", "promoter_group"), ("Employee", "employee"),
])
def test_person_category(raw, expected):
    assert nse.norm_person_category(raw) == expected


@pytest.mark.parametrize(("txn", "mode", "expected"), [
    ("Buy", "Market Purchase", "buy"), ("Sell", "Market Sale", "sell"),
    ("Pledge", "Pledge Creation", "pledge"), ("Pledge Revoke", "Revokation of Pledge",
                                               "pledge_release"),
    ("Pledge Invoke", "Invocation of pledge", "pledge_invoke"), ("-", "-", "other"),
])
def test_txn_type(txn, mode, expected):
    assert nse.norm_txn_type(txn, mode) == expected


@pytest.mark.parametrize(("raw", "expected"), [
    ("Market Purchase", "market"), ("Market Sale", "market"), ("Off Market", "off_market"),
    ("Preferential Offer", "preferential"), ("ESOP", "esop"), ("Inter-se-Transfer", "inter_se"),
    ("Gift", "gift"), ("Public Right", "rights"), ("Conversion of security", "conversion"),
    ("Pledge Creation", "other"), ("Scheme of Amalgamation/Merger", "other"), ("-", "other"),
])
def test_mode(raw, expected):
    assert nse.norm_mode(raw) == expected


def test_pit_legacy_events(resolver):
    events = nse.parse_pit_legacy(fx("nse_pit_legacy.json"), FETCHED, resolver)
    rows = json.loads(fx("nse_pit_legacy.json"))["data"]
    assert len(events) == len(rows)
    for ev in events:
        assert ev.event_type is EventType.INSIDER_TRADE
        assert set(REQUIRED_PAYLOAD_KEYS[EventType.INSIDER_TRADE]) <= set(ev.payload)
        assert ev.payload["person_category"] in PERSON
        assert ev.payload["txn_type"] in TXN
        assert ev.payload["mode"] in MODE
        assert ev.payload["raw"]["acqName"] == ev.payload["person_name"]
        assert not ev.pit_estimated and ev.exchange == "NSE"
    first = events[0]
    raw = rows[0]
    # first_public_at is NSE's broadcast time, not the trade or intimation date
    assert first.first_public_at == nse.parse_nse_dt(raw["date"])
    assert first.natural_key == raw["did"]
    assert first.payload["quantity"] == float(raw["secAcq"])
    assert first.payload["txn_to"] == "2019-10-14" and first.event_date == date(2019, 10, 14)
    assert {e.payload["txn_type"] for e in events} >= {"buy", "sell", "pledge", "pledge_release",
                                                       "pledge_invoke"}


def test_pit_xbrl_three_disclosures(resolver):
    item = next(i for i in json.loads(fx("nse_pit_gg_list.json"))["data"]
                if i["xmlFileName"].endswith("IT_2320_WebXMLFile_20261206_172450434.xml"))
    xbrl = nse.parse_pit_xbrl(fx("IT_2320_WebXMLFile_20261206_172450434.xml"))
    assert len(xbrl["disclosures"]) == 3
    events = nse.pit_gg_events(item, xbrl, FETCHED, resolver)
    assert len(events) == 3
    assert len({e.event_id for e in events}) == 3
    ev = events[0]
    assert ev.first_public_at == nse.parse_nse_dt(item["broadcastDateTime"])
    assert ev.isin == xbrl["main"]["ISINCode"]
    for e in events:
        p = e.payload
        assert p["person_category"] in PERSON and p["txn_type"] in TXN and p["mode"] in MODE
        assert p["quantity"] is not None and p["value_inr"] is not None
        # XBRL holds fractions (0.0435); payload is in percent like the legacy feed
        if p["post_pct"] is not None:
            assert 0 <= p["post_pct"] <= 100


def test_pit_xbrl_percent_scaling():
    xbrl = nse.parse_pit_xbrl(fx("IT_2132_WebXMLFile_20261207_143253947.xml"))
    d = next(iter(xbrl["disclosures"].values()))
    frac = float(d["SecuritiesHeldPostAcquistionOrDisposalPercentageOfShareholding"])
    item = json.loads(fx("nse_pit_gg_list.json"))["data"][0]
    from alphaprint.engine.filings.refdata import Resolver
    events = nse.pit_gg_events(item, xbrl, FETCHED, Resolver())
    assert events[0].payload["post_pct"] == pytest.approx(frac * 100)


def test_sast29_pre_post(resolver):
    events = nse.parse_sast29(fx("nse_sast29.json"), FETCHED, resolver)
    by_type = {}
    for e in events:
        assert set(REQUIRED_PAYLOAD_KEYS[EventType.SAST_DISCLOSURE]) <= set(e.payload)
        by_type.setdefault(e.payload["txn_type"], []).append(e)
    assert set(by_type) == {"acquisition", "disposal", "other"}
    sale = by_type["disposal"][0].payload
    assert sale["post_pct"] == pytest.approx(0.99) and sale["pre_pct"] == pytest.approx(2.63)
    acq = next(e.payload for e in by_type["acquisition"] if e.payload["change_pct"])
    assert acq["pre_pct"] == pytest.approx(acq["post_pct"] - acq["change_pct"])
    # Vidya Wires reported its stake only in the diluted column
    vidya = next(e for e in events if e.symbol == "VIDYAWIRES")
    assert vidya.payload["post_pct"] == pytest.approx(3.39)
    assert vidya.first_public_at == ist(2026, 12, 1, 19, 42)


def test_sast31_pledges(resolver):
    events = nse.parse_sast31(fx("nse_sast31.json"), FETCHED, resolver)
    assert {e.payload["action"] for e in events} == {"creation", "release", "invocation"}
    for e in events:
        assert set(REQUIRED_PAYLOAD_KEYS[EventType.PLEDGE]) <= set(e.payload)
        assert e.first_public_at.second is not None
    inv = next(e for e in events if e.payload["action"] == "invocation"
               and e.payload["encumbrance_type"] == "pledge")
    p = inv.payload
    assert p["pct_of_promoter_holding"] == pytest.approx(p["shares"] / p["promoter_shares"] * 100,
                                                          rel=1e-3)


def test_events_respect_point_in_time(lstore, resolver):
    events = nse.parse_pit_legacy(fx("nse_pit_legacy.json"), FETCHED, resolver)
    lstore.upsert_events(events)
    first = min(e.first_public_at for e in events)
    before = lstore.store.events(as_of=first - timedelta(seconds=1), types=["insider_trade"])
    at = lstore.store.events(as_of=first, types=["insider_trade"])
    assert before.empty and len(at) >= 1


def test_collect_simple_is_resumable(lstore, resolver, tmp_raw):
    fake = FakeFetcher({"corporate-sast-reg29": fx("nse_sast29.json")})
    n1 = nse.collect_simple(lstore, fake, resolver, nse.SRC_SAST29, date(2020, 1, 1),
                            date(2020, 1, 31), indexes=["equities"])
    assert n1 == 5 and len(fake.calls) == 1
    assert done_keys(lstore, nse.SRC_SAST29) == {"equities_20200101_20200131"}
    assert list(tmp_raw.glob("nse_sast29/*/*/*/*.json"))
    nse.collect_simple(lstore, fake, resolver, nse.SRC_SAST29, date(2020, 1, 1),
                       date(2020, 1, 31), indexes=["equities"])
    assert len(fake.calls) == 1  # done window skipped
    logged = lstore.execute("SELECT count(*) FROM fetch_log WHERE source = 'nse_sast29'")
    assert logged[0][0] == 1


def test_collect_pit_gg_fetches_each_xbrl_once(lstore, resolver):
    fake = FakeFetcher({
        "corporates-pit-gg": fx("nse_pit_gg_list.json"),
        "IT_2320_WebXMLFile": fx("IT_2320_WebXMLFile_20261206_172450434.xml"),
        "IT_2132_WebXMLFile": fx("IT_2132_WebXMLFile_20261207_143253947.xml"),
    })
    n = nse.collect_pit_gg(lstore, fake, resolver, date(2026, 12, 1), date(2026, 12, 7),
                           indexes=["equities"])
    assert n == 4
    assert sum("WebXMLFile" in c for c in fake.calls) == 2
    nse.collect_pit_gg(lstore, fake, resolver, date(2026, 12, 1), date(2026, 12, 7),
                       indexes=["equities"], force=True)
    assert sum("WebXMLFile" in c for c in fake.calls) == 2  # XBRL re-read from raw


def test_reparse_from_raw(lstore, resolver):
    fake = FakeFetcher({"corporate-pledgedata-sast3132": fx("nse_sast31.json")})
    nse.collect_simple(lstore, fake, resolver, nse.SRC_SAST31, date(2020, 1, 1),
                       date(2020, 1, 31), indexes=["equities"])
    lstore.execute("DELETE FROM events")
    out = nse.reparse(lstore, resolver, [nse.SRC_SAST31])
    assert out[nse.SRC_SAST31] == 5
    assert lstore.execute("SELECT count(*) FROM events")[0][0] == 5
