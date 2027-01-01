"""NJ DCA Bureau of Housing Inspection (BHI) registry: dwelling units per building.

BHI registers multiple dwellings (3+ units), condominiums and hotels, with each
building's block, lot, unit count and stories. DCA publishes the registry "for
OPRA purposes" as a public Power BI report (linked from
https://nj.gov/dca/codes/offices/housinginspection.shtml), refreshed daily;
`jct bhi pull` pages one municipality's buildings out of it through Power BI's
public `querydata` endpoint.

Only building-level columns are requested: no owner, agent or manager fields.
"""
import json
import re
from pathlib import Path

import click
import httpx
import pandas as pd
from utz import err

from .paths import DATA, MUNIS, get_muni

HOST = "https://wabi-us-gov-virginia-api.analysis.usgovcloudapi.net"
# Resource key of DCA's "BHI - PI database for OPRA purposes minus redactions" report.
KEY = "fb6321d1-7e06-43ee-bbf8-533111b77c82"
WINDOW = 5_000

# Output column → `Building` entity column.
COLUMNS = {
    "building_id": "Building ID",
    "registration": "BHI Registration Number",
    "address": "Address Line 1",
    "block": "Building Block",
    "lot": "Lot",
    "units": "Unit Count",
    "stories": "# Stories",
    "built": "Month & Year of Construction",
    "status": "Status",
}


def bhi_path(muni: str = "JerseyCity") -> Path:
    return DATA / "bhi" / f"{muni}.parquet"


def decode(ds: dict) -> list[list]:
    """Rows of a DSR data set (`results[0].result.data.dsr.DS[0]`).

    Each row lists only the values that are neither repeated from the previous row
    (bitmask `R`) nor null (bitmask `Ø`); a column with a `DN` holds indices into
    `ValueDicts[DN]`. The first row's `S` describes the columns.
    """
    rows = ds["PH"][0]["DM0"]
    cols = rows[0]["S"]
    dicts = ds.get("ValueDicts", {})
    out, prev = [], [None] * len(cols)
    for r in rows:
        vals = iter(r.get("C", []))
        rep, nul = r.get("R", 0), r.get("Ø", 0)
        row = []
        for i, c in enumerate(cols):
            if rep >> i & 1:
                v = prev[i]
            elif nul >> i & 1:
                v = None
            else:
                v = next(vals)
                if "DN" in c and isinstance(v, int):
                    v = dicts[c["DN"]][v]
            row.append(v)
        out.append(row)
        prev = row
    return out


def query(client: httpx.Client, model: dict, municipality: str) -> list[list]:
    """Every `Building` row of `municipality` (columns in `COLUMNS` order), paging by restart token."""
    def col(prop: str) -> dict:
        return {"Column": {"Expression": {"SourceRef": {"Source": "b"}}, "Property": prop}}

    select = [{**col(p), "Name": f"b.{p}"} for p in COLUMNS.values()]
    where = [{"Condition": {"In": {"Expressions": [col("Municipality")], "Values": [[{"Literal": {"Value": f"'{municipality}'"}}]]}}}]
    rows, restart = [], None
    while True:
        window = {"Count": WINDOW, **({"RestartTokens": restart} if restart else {})}
        body = {
            "version": "1.0.0",
            "queries": [{
                "Query": {"Commands": [{"SemanticQueryDataShapeCommand": {
                    "Query": {"Version": 2, "From": [{"Name": "b", "Entity": "Building", "Type": 0}], "Select": select, "Where": where},
                    "Binding": {
                        "Primary": {"Groupings": [{"Projections": list(range(len(select)))}]},
                        "DataReduction": {"DataVolume": 3, "Primary": {"Window": window}},
                        "Version": 1,
                    },
                }}]},
                "QueryId": "",
                "ApplicationContext": {"DatasetId": model["dataset"], "Sources": [{"ReportId": model["report"]}]},
            }],
            "cancelQueries": [],
            "modelId": model["id"],
        }
        resp = client.post(f"{HOST}/public/reports/querydata?synchronous=true", json=body)
        resp.raise_for_status()
        data = resp.json()["results"][0]["result"]["data"]
        ds = data["dsr"]["DS"][0]
        if "PH" not in ds:
            raise click.ClickException(f"unexpected response: {json.dumps(data)[:500]}")
        page = decode(ds)
        rows += page
        err(f"  {len(rows)} rows")
        restart = ds.get("RT")
        if not restart or not page:
            return rows


@click.group()
def bhi():
    """NJ BHI registry (dwelling units per building)."""


@bhi.command()
@click.option("-m", "--muni", type=click.Choice(sorted(MUNIS)), default="JerseyCity", show_default=True)
def pull(muni: str):
    """Pull a municipality's registered buildings → `data/bhi/{muni}.parquet`."""
    municipality = get_muni(muni).mun_name.rsplit(" ", 1)[0]  # "JERSEY CITY CITY" → "JERSEY CITY"
    with httpx.Client(timeout=120, headers={"X-PowerBI-ResourceKey": KEY}) as client:
        mae = client.get(f"{HOST}/public/reports/{KEY}/modelsAndExploration", params={"preferReadOnlySession": "true"})
        mae.raise_for_status()
        m = mae.json()
        model = {"id": m["models"][0]["id"], "dataset": m["models"][0]["name"], "report": m["exploration"]["report"]["objectId"]}
        rows = query(client, model, municipality)
    df = pd.DataFrame(rows, columns=list(COLUMNS))
    for c in ("building_id", "registration", "address", "block", "lot", "built", "status"):
        df[c] = df[c].astype("string").str.strip()
    for c in ("units", "stories"):
        df[c] = pd.to_numeric(df[c], errors="coerce").astype("Int64")
    df = df.drop_duplicates().sort_values(["block", "lot", "registration", "building_id"], na_position="last").reset_index(drop=True)
    out = bhi_path(muni)
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(out, index=False)
    active = df[df.status.eq("Active")]
    err(f"wrote {out}: {len(df)} buildings ({len(active)} active, {int(active.units.sum())} units)")


def norm_block(s: str) -> str:
    return s.strip().upper().lstrip("0") or "0"


def norm_lot(s: str) -> str:
    """"0015" → "15", "1.1" / "1.10" → "1.10", "51.01" → "51.01", "593A" → "593A"."""
    s = s.strip().upper().replace(" ", "")
    m = re.match(r"^0*(\d+)(?:\.(\d+))?([A-Z]*)$", s)
    if not m:
        return s
    whole, frac, suffix = m.groups()
    frac = frac.rstrip("0").ljust(2, "0") if frac and frac.strip("0") else ""
    return whole + (f".{frac}" if frac else "") + suffix


def norm_addr(s: str) -> str | None:
    """"217-219 M. L. King Drive" → "217 M L KING DR": first house number, street, common suffixes abbreviated."""
    s = re.sub(r"[.,#]", " ", s.upper())
    m = re.match(r"^\s*(\d+)[A-Z]?(?:\s*-\s*\d+[A-Z]?)?\s+(.+?)\s*$", s)
    if not m:
        return None
    words = [ADDR_ABBREV.get(w, w) for w in m.group(2).split()]
    return f"{m.group(1)} {' '.join(words)}"


ADDR_ABBREV = {
    "STREET": "ST", "AVENUE": "AVE", "AV": "AVE", "DRIVE": "DR", "BOULEVARD": "BLVD", "PLACE": "PL",
    "ROAD": "RD", "COURT": "CT", "TERRACE": "TER", "LANE": "LN", "PLAZA": "PLZ", "SQUARE": "SQ",
    "PARKWAY": "PKWY", "HIGHWAY": "HWY", "SAINT": "ST",
}


def lot_units(known: set[str], muni: str = "JerseyCity") -> tuple[dict[str, int], dict[str, int]]:
    """Active registered units summed per map lot ("block-lot" in `known`), and match counts.

    A building's block / lot is tried as written (a multi-lot value like "1 & 2" or
    "12,13" by its first lot), then as a pre-renumbering block / lot through MOD-IV's
    `old_property_id`, then by its address against MOD-IV property locations (a
    unique base lot only). Buildings none of these place are counted, not guessed.
    """
    from .paths import MODIV_JC, MODIV_LATEST_PATH

    b = pd.read_parquet(bhi_path(muni))
    b = b[b.status.eq("Active") & b.units.gt(0)]
    m = pd.read_parquet(MODIV_LATEST_PATH, columns=["county_district", "block", "lot", "qualifier", "old_property_id", "property_location"])
    m = m[m.county_district == MODIV_JC]
    m_key = m.block.map(norm_block) + "-" + m.lot.str.replace(r"\s+", ".", regex=True).map(norm_lot)
    old = m.old_property_id.fillna("").str.split()
    old_key = [f"{norm_block(t[0])}-{norm_lot(t[1])}" if len(t) > 1 else None for t in old]
    old2new: dict[str, set[str]] = {}
    for o, n in zip(old_key, m_key):
        if o and n in known:
            old2new.setdefault(o, set()).add(n)
    base = m.qualifier.fillna("").str.strip().eq("")
    addr2new: dict[str, set[str]] = {}
    for a, n in zip(m.property_location[base], m_key[base]):
        if pd.notna(a) and (k := norm_addr(a)) and n in known:
            addr2new.setdefault(k, set()).add(n)

    units: dict[str, int] = {}
    how = {"direct": 0, "old id": 0, "address": 0, "unplaced": 0}
    for blk, lot, addr, n in zip(b.block, b.lot, b.address, b.units):
        key = None
        if pd.notna(blk) and pd.notna(lot):
            first = re.split(r"\s*(?:&|,|AND)\s*", lot.strip().upper())[0]
            k = f"{norm_block(blk)}-{norm_lot(first)}"
            if k in known:
                key, kind = k, "direct"
            elif len(old2new.get(k, ())) == 1:
                key, kind = next(iter(old2new[k])), "old id"
        if key is None and pd.notna(addr) and len(addr2new.get(norm_addr(addr) or "", ())) == 1:
            key, kind = next(iter(addr2new[norm_addr(addr)])), "address"
        if key is None:
            how["unplaced"] += int(n)
            continue
        units[key] = units.get(key, 0) + int(n)
        how[kind] += int(n)
    return units, how
