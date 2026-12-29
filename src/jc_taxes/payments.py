#!/usr/bin/env python3
"""Extract yearly payment data from the packed HLS account records."""
from pathlib import Path

import click
import pandas as pd
from utz import err

from .hls import iter_records, packed_path
from .paths import DATA, MUNIS

# Billed charges on a tax account that are neither property tax nor an in-lieu
# (PILOT / abatement) charge, by HLS `TransCode`. JC: special improvement district
# assessments (16-22: Central Ave, Journal Sq, Downtown, McGinley Sq, Jackson Hill,
# Exchange Pl, Westside Ave) and JCMUA sewer / water / solid waste charges (30-32),
# posted each December. Other munis' codes differ, and aren't classified.
NON_TAX_CODES = {
    "JerseyCity": frozenset({16, 17, 18, 19, 20, 21, 22, 30, 31, 32}),
}


def extract_payments(
    packed: Path,
    output: Path,
    non_tax_codes: frozenset[int] = frozenset(),
) -> pd.DataFrame:
    """
    Extract yearly payment totals from the packed HLS records (`jct hls pack`).

    Returns DataFrame with columns:
        AccountNumber, Block, Lot, Qualifier, Year, Billed, Paid, NonTaxBilled

    `Billed` / `Paid` sum every row of the account's history; `NonTaxBilled` is
    the part of `Billed` under `non_tax_codes` (`NON_TAX_CODES`).
    """
    err(f"Processing {packed}...")

    records = []
    for i, data in enumerate(iter_records(packed)):
        if (i + 1) % 10000 == 0:
            err(f"  {i + 1}")

        acct = data.get("accountInquiryVM", {})
        account_number = acct.get("AccountNumber")
        block = str(acct.get("Block", "")).strip()
        lot = str(acct.get("Lot", "")).strip()
        qualifier = str(acct.get("Qualifier", "")).strip()

        details = acct.get("Details", [])
        if not details:
            continue

        # Aggregate by year
        by_year: dict[int, dict] = {}
        for d in details:
            year = d.get("TaxYear")
            if not year:
                continue
            if year not in by_year:
                by_year[year] = {"billed": 0.0, "paid": 0.0, "non_tax": 0.0}
            billed = d.get("Billed", 0) or 0
            by_year[year]["billed"] += billed
            by_year[year]["paid"] += d.get("Paid", 0) or 0
            if d.get("TransCode") in non_tax_codes:
                by_year[year]["non_tax"] += billed

        for year, totals in by_year.items():
            records.append({
                "AccountNumber": account_number,
                "Block": block,
                "Lot": lot,
                "Qualifier": qualifier,
                "Year": year,
                "Billed": totals["billed"],
                "Paid": abs(totals["paid"]),  # Paid is negative in source
                "NonTaxBilled": totals["non_tax"],
            })

    df = pd.DataFrame(records)
    err(f"Extracted {len(df):,} year-account records")

    # Small row groups: the parquet browsers (hyparquet/@rdub/file-tree) fetch a
    # whole row group to render any page, so ~1M-row groups mean an ~11MB fetch
    # per view. 50k rows keeps each group ~0.5MB for snappy browsing.
    df.to_parquet(output, index=False, row_group_size=50_000)
    err(f"Wrote {output}")

    return df


@click.command()
@click.option("-m", "--muni", type=click.Choice(sorted(MUNIS)), default="JerseyCity", show_default=True)
@click.option("-i", "--input", "input_path", default=None, help="Packed HLS records (default: data/hls/{muni}.parquet)")
@click.option("-o", "--output", default=None, help="Output parquet (default: data/payments.{muni}.parquet)")
def main(muni: str, input_path: str, output: str):
    packed = Path(input_path) if input_path else packed_path(muni)
    if output:
        out = Path(output)
    else:
        # JC keeps the legacy unsuffixed path; other munis get muni-suffixed
        out = DATA / "payments.parquet" if muni == "JerseyCity" else DATA / f"payments.{muni}.parquet"
    extract_payments(packed, out, NON_TAX_CODES.get(muni, frozenset()))


if __name__ == "__main__":
    main()
