"""Assessed values (latest MOD-IV year) on lot / unit features.

`jct bundle` calls `annotate` on the lot and unit geometry, adding fixed
properties from the latest Treasury MOD-IV file (`data/modiv/treasury/{year}.parquet`):

- `av`: taxable net assessed value (whole dollars; omitted when 0).
- `av_x`: net assessed value of exempt / PILOT records (class 15*; omitted when 0).
  Kept apart from `av` so a sum of `av` compares to the ratable base in budget
  figures.
- `yr_built`, only where the feature has none: MOD-IV `year_constructed` (it
  agrees with the tax-record "Yr. Built" ~97% where both exist).

A lot's values sum its MOD-IV records (all qualifiers: condo units, `HM`, …).

The map's lot outlines lag the tax list: a lot split or renumbered since they
were drawn (`11606-1` → `11606-1.01`, `11606-1.02`) is on the list but not the
map. On the lot view, such a list lot's values fold into the latest-year map lot
it came from (`fold`), which gets `tax_lots` (the list lots it carries, when
they aren't just its own); a latest-year map lot with no list lot and nothing
folded in gets `off_list`.

Exempt terms (`jct modiv exempt`, Rutgers' per-record MOD-IV detail) add, on
the lot view: `statute` (the statute of the lot's largest record carrying one,
e.g. `40A:20-1` for a long-term PILOT, `40A:21-5` for a 5-year abatement,
`54:4-3.6` for a charity) and `pilot_end` (the latest in-lieu-payment end date
among its records).

File-year Y holds tax-year Y assessments: parcels whose `net_value` changed
between files Y-1 and Y are billed (HLS) at Y's rate × file Y's value in tax
year Y, not Y-1 (checked for Y = 2025, 2026). (`last_year_tax` in the same file
is tax year Y-1; see `modiv crossval`.)
"""
from pathlib import Path

import click
from utz import err

from .paths import MODIV_JC as JC, MODIV_LATEST as LATEST, MODIV_LATEST_PATH as LATEST_PATH, MODIV_TREASURY as TREASURY
MIN_YEAR = 1700


def norm_part(s: str) -> str:
    """MOD-IV block / lot (`00001  01`, `07301  01`, `00012`) → HLS form
    (`1.01`, `7301.01`, `12`): unpad the base, keep the suffix after the space."""
    parts = str(s).split()
    if not parts:
        return "0"
    base = parts[0].lstrip("0") or "0"
    return f"{base}.{parts[1]}" if len(parts) > 1 else base


def unit_key(block: str, lot: str, qual: str) -> str:
    """`block-lot-qual`, as `featureIdOf` builds it for unit features."""
    return f"{norm_part(block)}-{norm_part(lot)}-{str(qual).strip()}"


def is_taxable(property_class: str | None) -> bool:
    """Class 15* (15A–15F: schools, public, charitable, PILOT / other) is exempt."""
    return not str(property_class or "").strip().upper().startswith("15")


def load(path: Path = LATEST_PATH, mun: str = JC):
    """JC records: `key`, `lot_key`, `net_value`, `improvement_value`,
    `land_value`, `property_class`, `taxable`, `year_constructed` (int or NA)."""
    import pandas as pd

    t = pd.read_parquet(path, columns=[
        "county_district", "block", "lot", "qualifier", "property_class",
        "net_value", "improvement_value", "land_value", "year_constructed",
    ])
    t = t[t.county_district == mun].copy()
    t["key"] = [unit_key(b, l, q) for b, l, q in zip(t.block, t.lot, t.qualifier)]
    t["lot_key"] = [k.rsplit("-", 1)[0] for k in t.key]
    t["qual"] = t.qualifier.str.strip()
    for c in ("net_value", "improvement_value", "land_value"):
        t[c] = t[c].fillna(0).astype("int64")
    t["taxable"] = t.property_class.map(is_taxable)
    yc = pd.to_numeric(t.year_constructed, errors="coerce")
    t["year_constructed"] = yc.where(yc >= MIN_YEAR).astype("Int64")
    return t.drop(columns=["county_district", "block", "lot", "qualifier"]).reset_index(drop=True)


def _values(rows) -> dict:
    """{av, av_x} for a group of records (zeros omitted)."""
    tax = int(rows.net_value[rows.taxable].sum())
    exempt = int(rows.net_value[~rows.taxable].sum())
    return {k: v for k, v in (("av", tax), ("av_x", exempt)) if v}


def _lot_year(rows) -> int | None:
    """A lot's fallback year: its base record's (no qualifier), else the earliest."""
    base = rows.year_constructed[rows.qual == ""].dropna()
    if len(base):
        return int(base.iloc[0])
    ys = rows.year_constructed.dropna()
    return int(ys.min()) if len(ys) else None


def tables(records) -> tuple[dict[str, dict], dict[str, dict]]:
    """(by unit key, by lot key) → `{av?, av_x?, year?}`."""
    import pandas as pd

    units = {}
    for k, tax, nv, y in zip(records.key, records.taxable, records.net_value, records.year_constructed):
        e = {("av" if tax else "av_x"): int(nv)} if nv else {}
        if not pd.isna(y):
            e["year"] = int(y)
        units[k] = e
    lots = {}
    for k, rows in records.groupby("lot_key", sort=False):
        e = _values(rows)
        y = _lot_year(rows)
        if y:
            e["year"] = y
        lots[k] = e
    return units, lots


def whole_lot(key: str) -> str:
    """`11606-1.01` → `11606-1`."""
    block, lot = key.split("-", 1)
    return f"{block}-{lot.split('.')[0]}"


def fold(lots: dict[str, dict], present: set[str]) -> dict[str, list[str]]:
    """Fold list lots missing from the map (`present`: latest-year map lot keys)
    into the map lot each came from, in place: its whole-numbered lot
    (`11606-1.01` → `11606-1`), else the map's only lot sharing that whole
    number (`11603-47.04` → `11603-47.02`). Values add; `year` is the
    earliest. Returns map lot → the list lots folded into it. Lots neither rule
    places (re-platted blocks, river / "VARIOUS" records) are left out."""
    siblings: dict[str, list[str]] = {}
    for k in present:
        siblings.setdefault(whole_lot(k), []).append(k)
    carried: dict[str, list[str]] = {}
    for k in sorted(set(lots) - present):
        w = whole_lot(k)
        target = w if w in present else siblings[w][0] if len(siblings.get(w, ())) == 1 else None
        if target is None:
            continue
        e, t = lots.pop(k), lots.setdefault(target, {})
        for c in ("av", "av_x"):
            if c in e:
                t[c] = t.get(c, 0) + e[c]
        if "year" in e:
            t["year"] = min(t.get("year", e["year"]), e["year"])
        carried.setdefault(target, []).append(k)
    return carried


def annotate(
    view: str,
    features: list[dict],
    records,
    present: set[str] | None = None,
    terms: dict[str, dict] | None = None,
) -> dict:
    """Add `av` / `av_x` (and missing `yr_built`) to lot / unit features, in
    place; on the lot view with `present` (latest-year lot keys), also fold
    unmapped list lots in (`tax_lots`) and flag map lots off the list
    (`off_list`), and with `terms` (`exempt_terms`), add `statute` /
    `pilot_end`. Returns match counts."""
    units, lots = tables(records)
    carried, folded = {}, 0
    if view == "lot" and present is not None:
        listed = set(lots)
        carried = fold(lots, present)
        folded = sum(len(ks) for ks in carried.values())
        carried = {t: ([t] if t in listed else []) + ks for t, ks in carried.items()}
    table = units if view == "unit" else lots
    stats = {"features": len(features), "matched": 0, "yr_filled": 0, "folded": folded, "off_list": 0}
    for f in features:
        pr = f["properties"]
        k = f"{pr['block']}-{pr['lot']}"
        e = table.get(f"{k}-{pr.get('qual') or ''}" if view == "unit" else k)
        if k in carried:
            pr["tax_lots"] = carried[k]
        if e is None:
            if view == "lot" and present is not None and k in present:
                pr["off_list"] = True
                stats["off_list"] += 1
            continue
        stats["matched"] += 1
        pr.update({c: e[c] for c in ("av", "av_x") if c in e})
        if view == "lot" and terms:
            for src in carried.get(k, [k]):
                for c, v in terms.get(src, {}).items():
                    pr[c] = max(pr[c], v) if c == "pilot_end" and c in pr else pr.get(c, v)
        if not pr.get("yr_built"):
            y = e.get("year") or (lots.get(k, {}).get("year") if view == "unit" else None)
            if y:
                pr["yr_built"] = y
                stats["yr_filled"] += 1
    return stats


def bill_ratios(features: list[dict], billed: list[float], tolerance: float = 0.05) -> dict:
    """Set `bill_ratio` on features whose latest-year bill (`billed`, dollars, in
    `features` order) isn't taxable value × the tax rate (within `tolerance`), in
    place: bill / (`av` × rate), 3 decimals; 0 for a taxable feature with no bill.
    `av` is the same year's (`LATEST`), so only that year's bills compare. The rate
    is the median bill / `av` over features with both (it's uniform citywide;
    abatements phasing in, added / omitted assessments and part-year bills are the
    exceptions; a lot renumbered since its HLS account was opened is billed under
    its old number, so shows as unbilled). Returns the rate and counts.

    For 2026 the derived rate is 2.657% (JC's published rate); 93% of taxable
    lots bill within 1%, and most of the rest within 5% (added assessments,
    hundreds of dollars), hence the default `tolerance`.

    `billed_full` instead marks a PILOT billed (within `tolerance`) as if it
    were fully taxable: exempt value (`av_x`) billed at the full rate, or a
    taxable lot whose record still runs in-lieu payments (`pilot_end`) past the
    year (30 River Ct: class 4A, 40A:20-1 through 2029, billed in full)."""
    from statistics import median

    pairs = [(f, b) for f, b in zip(features, billed) if f["properties"].get("av")]
    rate = median(b / f["properties"]["av"] for f, b in pairs if b > 0)
    stats = {"rate": rate, "taxable": len(pairs), "off": 0, "unbilled": 0, "billed_full": 0}
    for f, b in zip(features, billed):
        pr = f["properties"]
        av, av_x = pr.get("av", 0), pr.get("av_x", 0)
        live_pilot = pr.get("pilot_end", "") >= f"{LATEST + 1}"
        if (av_x or live_pilot) and b and abs(b / ((av + av_x) * rate) - 1) <= tolerance:
            pr["billed_full"] = True
            stats["billed_full"] += 1
            continue
        if not av:
            continue
        ratio = b / (av * rate)
        if abs(ratio - 1) > tolerance:
            pr["bill_ratio"] = round(ratio, 3)
            stats["off" if b else "unbilled"] += 1
    return stats


def exempt_terms(path: Path) -> dict[str, dict]:
    """Lot key → `{statute?, pilot_end?}` from `jct modiv exempt`'s records: the
    statute of the lot's largest-valued record carrying one, and the latest
    in-lieu end date among its records."""
    import pandas as pd

    x = pd.read_parquet(path)
    x["lot_key"] = x.key.str.rsplit("-", n=1).str[0]
    terms: dict[str, dict] = {}
    for k, rows in x.groupby("lot_key", sort=False):
        e = {}
        s = rows[rows.statute.notna()].sort_values("net_value", ascending=False).statute
        if len(s):
            e["statute"] = s.iloc[0]
        ends = rows.end.dropna()
        if len(ends):
            e["pilot_end"] = max(ends)
        if e:
            terms[k] = e
    return terms


@click.group()
def assessed():
    """MOD-IV assessed values on the map's lots / units."""


@assessed.command()
@click.option("-g", "--geom", "geom_path", type=click.Path(exists=True, dir_okay=False, path_type=Path),
              help="Annotated geometry (default: www/public/geom-units.geojson).")
@click.option("-y", "--since", default=2021, show_default=True, help="Built-since year.")
def validate(geom_path: Path | None, since: int):
    """Markdown table: count / taxable net / improvement value for parcels built
    since `--since`, with unknown year built, and all (unit view, latest MOD-IV)."""
    import json

    from .stats import WWW_PUBLIC

    geom_path = geom_path or WWW_PUBLIC / "geom-units.geojson"
    feats = json.loads(geom_path.read_text())["features"]
    recs = load().set_index("key")
    rows = {"new": [], "unknown": [], "all": []}
    for f in feats:
        pr = f["properties"]
        k = f"{pr['block']}-{pr['lot']}-{pr.get('qual') or ''}"
        y = pr.get("yr_built")
        rows["all"].append(k)
        if y and y >= since:
            rows["new"].append(k)
        elif not y:
            rows["unknown"].append(k)
    fmt = lambda v: f"${v / 1e9:,.2f}B" if v >= 1e8 else f"${v / 1e6:,.1f}M"
    print("| | Count | Taxable net value | Improvement value (taxable) | Exempt / PILOT net value |")
    print("|---|---|---|---|---|")
    labels = {"new": f"Parcels with `yr_built >= {since}`", "unknown": "Parcels with unknown `yr_built`", "all": "All parcels"}
    for name in ("new", "unknown", "all"):
        r = recs.reindex(rows[name]).dropna(subset=["net_value"])
        tax = r[r.taxable.astype(bool)]
        print(f"| {labels[name]} | {len(rows[name]):,} | {fmt(tax.net_value.sum())} | {fmt(tax.improvement_value.sum())} | {fmt(r.net_value[~r.taxable.astype(bool)].sum())} |")
    err(f"{len(feats) - len(recs.index.intersection(rows['all'])):,} of {len(feats):,} unit features have no MOD-IV record")
