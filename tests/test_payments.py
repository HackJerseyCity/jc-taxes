import json

import pyarrow as pa
import pyarrow.parquet as pq

from jc_taxes.hls import SCHEMA
from jc_taxes.payments import TAX_CODES, extract_payments


def row(year: int, code: int, billed: float = 0.0, paid: float = 0.0) -> dict:
    return {"TaxYear": year, "TransCode": code, "Billed": billed, "Paid": paid}


ACCOUNT = {"accountInquiryVM": {"AccountNumber": 344861, "Block": "19501", "Lot": "27", "Qualifier": "", "Details": [
    row(2026, 10, billed=2336.9),
    row(2026, 10, paid=-2336.9),
    row(2026, 11, billed=100.0),  # added assessment
    row(2026, 88, billed=300.0),  # PILOT
    row(2026, 21, billed=50.0),  # SID
    row(2026, 31, billed=15068.11),  # water
    row(2026, 30, billed=4801.12),  # sewer
    row(2026, 32, billed=1066.82),  # solid waste
    row(2026, 110, paid=-400.0),  # hotel tax: payments only
    row(2025, 31, billed=10.0),
]}}


def payments(tmp_path, codes: frozenset[int] | None) -> list[dict]:
    packed = tmp_path / "packed.parquet"
    pq.write_table(pa.table({"account": ["344861"], "json": [json.dumps(ACCOUNT)]}, schema=SCHEMA), packed)
    return extract_payments(packed, tmp_path / "payments.parquet", codes).round(2).to_dict("records")


def test_tax_codes_only(tmp_path):
    key = {"AccountNumber": 344861, "Block": "19501", "Lot": "27", "Qualifier": ""}
    # Property tax (10), added assessment (11) and PILOT (88) rows; not SID, JCMUA or
    # hotel tax. 2025 has only a water charge, so no record.
    assert payments(tmp_path, TAX_CODES["JerseyCity"]) == [
        {**key, "Year": 2026, "Billed": 2736.9, "Paid": 2336.9},
    ]
    # Munis without classified codes: every row counts.
    assert payments(tmp_path, None) == [
        {**key, "Year": 2026, "Billed": 23722.95, "Paid": 2736.9},
        {**key, "Year": 2025, "Billed": 10.0, "Paid": 0.0},
    ]


def test_jc_tax_codes():
    codes = TAX_CODES["JerseyCity"]
    assert sorted(codes - set(range(23, 97))) == [10, 11, 12, 13, 14, 15]
    assert sorted(set(range(23, 97)) - codes) == [30, 31, 32]
