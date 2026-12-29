import pandas as pd
import pytest

from jc_taxes.assessed import annotate, bill_ratios, exempt_terms, is_taxable, load, unit_key
from jc_taxes.modiv import norm_part
from jc_taxes.modiv import exempt_records


def test_norm_part():
    assert norm_part("00012") == "12"
    assert norm_part("00001  01") == "1.01"
    assert norm_part("00001 001") == "1.001"
    assert norm_part("07301  01") == "7301.01"
    assert norm_part("00000") == "0"
    assert unit_key("07301  01", "00044  02", "C0002 ") == "7301.01-44.02-C0002"
    assert unit_key("00101", "00006", "HM") == "101-6-HM"


def test_is_taxable():
    assert is_taxable("2") and is_taxable("4A") and not is_taxable("15F") and not is_taxable("15c")


@pytest.fixture
def records(tmp_path):
    rows = [
        # county_district, block, lot, qualifier, class, net, improvement, land, year
        ("0906", "00010", "00001  01", "", "4A", 1_000_000, 800_000, 200_000, "2022"),
        ("0906", "00010", "00002", "C0001", "2", 300_000, 250_000, 50_000, ""),
        ("0906", "00010", "00002", "C0002", "2", 400_000, 350_000, 50_000, "2019"),
        ("0906", "00010", "00002", "C0003", "15F", 900_000, 800_000, 100_000, "2021"),
        ("0906", "00010", "00003", "", "15C", 50_000, 0, 50_000, ""),
        ("0901", "00010", "00001  01", "", "2", 7, 7, 0, "1999"),  # another town: ignored
    ]
    cols = ["county_district", "block", "lot", "qualifier", "property_class",
            "net_value", "improvement_value", "land_value", "year_constructed"]
    p = tmp_path / "2026.parquet"
    pd.DataFrame(rows, columns=cols).to_parquet(p)
    return load(p)


def feat(block, lot, qual=None, **pr):
    return {"type": "Feature", "geometry": None, "properties": {"block": block, "lot": lot, **({"qual": qual} if qual is not None else {}), **pr}}


def test_annotate_units(records):
    fs = [
        feat("10", "1.01", ""),
        feat("10", "2", "C0001", yr_built=1990),
        feat("10", "2", "C0002"),
        feat("10", "2", "C0003"),
        feat("10", "9", ""),  # no MOD-IV record
    ]
    st = annotate("unit", fs, records)
    assert st == {"features": 5, "matched": 4, "yr_filled": 3, "folded": 0, "off_list": 0}
    pr = [f["properties"] for f in fs]
    assert pr[0]["av"] == 1_000_000 and "av_x" not in pr[0] and pr[0]["yr_built"] == 2022
    assert pr[1]["av"] == 300_000 and pr[1]["yr_built"] == 1990  # existing year kept
    assert pr[2]["yr_built"] == 2019
    assert pr[3]["av_x"] == 900_000 and "av" not in pr[3] and pr[3]["yr_built"] == 2021
    assert "av" not in pr[4] and "yr_built" not in pr[4]


def test_annotate_lots_sum_units(records):
    fs = [feat("10", "1.01"), feat("10", "2"), feat("10", "3")]
    st = annotate("lot", fs, records)
    assert st["matched"] == 3
    a, b, c = (f["properties"] for f in fs)
    assert a == {"block": "10", "lot": "1.01", "av": 1_000_000, "yr_built": 2022}
    # Condo lot: taxable units summed, the 15F unit apart; no base record → earliest unit year.
    assert b == {"block": "10", "lot": "2", "av": 700_000, "av_x": 900_000, "yr_built": 2019}
    assert c == {"block": "10", "lot": "3", "av_x": 50_000}


def test_annotate_lots_fold(records):
    # The map lags the list: 10-1.01 (list) folds into 10-1 (its whole-numbered
    # lot); 10-2 (list) into 10-2.01, the map's only 10-2.x lot. 10-9 is on the
    # map in the latest year with no list lot; 10-8 isn't in the latest year.
    fs = [feat("10", "1"), feat("10", "2.01"), feat("10", "3"), feat("10", "9"), feat("10", "8")]
    st = annotate("lot", fs, records, present={"10-1", "10-2.01", "10-3", "10-9"})
    assert st == {"features": 5, "matched": 3, "yr_filled": 2, "folded": 2, "off_list": 1}
    assert [f["properties"] for f in fs] == [
        {"block": "10", "lot": "1", "tax_lots": ["10-1.01"], "av": 1_000_000, "yr_built": 2022},
        {"block": "10", "lot": "2.01", "tax_lots": ["10-2"], "av": 700_000, "av_x": 900_000, "yr_built": 2019},
        {"block": "10", "lot": "3", "av_x": 50_000},
        {"block": "10", "lot": "9", "off_list": True},
        {"block": "10", "lot": "8"},
    ]


def test_bill_ratios():
    # Rate = median bill / av over billed taxable features = 0.02. Billed in
    # full: two carrying exempt value, and a taxable lot whose in-lieu payments
    # run past the year; one whose ended in 2020 is just taxable.
    props = [
        {"av": 100_000}, {"av": 200_000}, {"av": 300_000}, {"av": 100_000}, {"av": 50_000}, {},
        {"av_x": 100_000}, {"av": 100_000, "av_x": 100_000},
        {"av": 100_000, "pilot_end": "2029-09-30"}, {"av": 100_000, "pilot_end": "2020-08-31"},
    ]
    billed = [2_000.0, 4_000.0, 6_010.0, 500.0, 0.0, 900.0, 2_000.0, 4_000.0, 2_000.0, 2_000.0]
    features = [{"properties": dict(pr)} for pr in props]
    assert bill_ratios(features, billed) == {"rate": 0.02, "taxable": 8, "off": 1, "unbilled": 1, "billed_full": 3}
    assert [{k: v for k, v in f["properties"].items() if k not in ("av", "av_x", "pilot_end")} for f in features] == [
        {}, {}, {}, {"bill_ratio": 0.25}, {"bill_ratio": 0.0}, {},
        {"billed_full": True}, {"billed_full": True}, {"billed_full": True}, {},
    ]


def test_exempt_records():
    rec = lambda lot, qual, cls, statute="", end="": {
        "property_id_blk": "7302", "property_id_lot": lot, "property_id_qualifier": qual, "property_class": cls,
        "statute_number": statute, "facility_name": "URBAN RENEWAL" if statute else "", "initial_date_MMDDYY": "",
        "further_date_MMDDYY": end, "net_taxable_value": "1000", "epl_own_name_of_owner": "X",
    }
    payload = {
        "a": rec("33", "", "4A", "40A:20-1", "2029-09-30"),  # taxable, statute: kept
        "b": rec("1", "", "2"),                              # taxable, no statute: dropped
        "c": rec("2", "HM", "15C", "54:4-3.3"),              # exempt: kept
        "d": rec("4", "", "2", "000000000"),                 # taxable, placeholder statute: dropped
        "e": rec("5", "", "15F", "00000000"),                # exempt, placeholder statute: kept, no statute
    }
    assert exempt_records(payload) == [
        {"key": "7302-33-", "property_class": "4A", "statute": "40A:20-1", "facility": "URBAN RENEWAL", "start": None, "end": "2029-09-30", "net_value": 1000},
        {"key": "7302-2-HM", "property_class": "15C", "statute": "54:4-3.3", "facility": "URBAN RENEWAL", "start": None, "end": None, "net_value": 1000},
        {"key": "7302-5-", "property_class": "15F", "statute": None, "facility": "URBAN RENEWAL", "start": None, "end": None, "net_value": 1000},
    ]


def test_exempt_terms(records, tmp_path):
    rows = [
        # key, class, statute, facility, start, end, net_value
        ("10-2-C0003", "15F", "40A:21-5", "URBAN RENEWAL", "2008-07-01", "2028-06-30", 900_000),
        ("10-2-C0004X", "15F", "40A:21-5", "URBAN RENEWAL", "2010-01-01", "2030-12-31", 100_000),
        ("10-3-", "15C", "54:4-3.3", "VACANT LAND", None, None, 50_000),
        ("10-1.01-", "15D", "54:4-3.6", "CHURCH", None, None, 10),
    ]
    path = tmp_path / "exempt.parquet"
    pd.DataFrame(rows, columns=["key", "property_class", "statute", "facility", "start", "end", "net_value"]).to_parquet(path)
    terms = exempt_terms(path)
    assert terms == {
        "10-2": {"statute": "40A:21-5", "pilot_end": "2030-12-31"},
        "10-3": {"statute": "54:4-3.3"},
        "10-1.01": {"statute": "54:4-3.6"},
    }
    # Folded list lot 10-1.01's terms land on map lot 10-1.
    fs = [feat("10", "1"), feat("10", "2"), feat("10", "3")]
    annotate("lot", fs, records, present={"10-1", "10-2", "10-3"}, terms=terms)
    assert [{k: v for k, v in f["properties"].items() if k in ("statute", "pilot_end", "tax_lots")} for f in fs] == [
        {"tax_lots": ["10-1.01"], "statute": "54:4-3.6"},
        {"statute": "40A:21-5", "pilot_end": "2030-12-31"},
        {"statute": "54:4-3.3"},
    ]
