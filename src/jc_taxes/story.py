"""Figures `/story` (`www/src/Story.tsx`) quotes, from the published per-year GeoJSONs.

The page hard-codes them; rerun after a data rebuild (`jct story`) and update
its copy. Shares are of the citywide total for the same year, summed over the
block view (the fullest: lot / unit views drop parcels without geometry).
"""
import json
from hashlib import md5
from pathlib import Path

import click
from utz import err

from .stats import CACHE_PREFIX, DEFAULT_PORTFOLIOS, PUBLIC_BASE, WWW_PUBLIC, _fetch, _md5_from_dvc

YEARS = range(2015, 2026)
LOT_99_HUDSON = ("14507", "1")
HARBORSIDE = "11603"
PORTFOLIO = "newport"


def load(name: str) -> dict:
    """`www/public/<name>` as its `.dvc` records it: the local file if its md5
    matches, else the public R2 cache's copy."""
    want = _md5_from_dvc(WWW_PUBLIC / f"{name}.dvc")
    local = WWW_PUBLIC / name
    if local.exists() and md5(local.read_bytes()).hexdigest() == want:
        return json.loads(local.read_bytes())
    err(f"fetch {name} ({want[:8]}…)")
    return json.loads(_fetch(f"{PUBLIC_BASE}/{CACHE_PREFIX}/{want[:2]}/{want[2:]}"))


def props(agg: str, year: int) -> list[dict]:
    return [f["properties"] for f in load(f"taxes-{year}-{agg}.geojson")["features"]]


def figures(portfolios: Path) -> dict:
    blocks = {y: props("blocks", y) for y in YEARS}
    city = {y: sum(p["paid"] for p in ps) for y, ps in blocks.items()}
    m = lambda v: round(v / 1e6, 1)
    share = lambda v, y: round(100 * v / city[y], 2)

    pf = next(p for p in json.loads(portfolios.read_text()) if p["key"] == PORTFOLIO)
    pf_blocks = set(pf["blocks"])
    pf_paid = {y: sum(p["paid"] for p in ps if p["block"] in pf_blocks) for y, ps in blocks.items()}

    hb = {y: next(p for p in ps if p["block"] == HARBORSIDE) for y, ps in blocks.items()}

    hudson = {}
    for y in (2018, 2020, 2021, 2022, 2025):
        p = next(p for p in props("lots", y) if (p["block"], p["lot"]) == LOT_99_HUDSON and not p.get("qual"))
        hudson[y] = p
    h25 = hudson[2025]

    wards = {}
    for y in (2015, 2025):
        paid = {p["ward"]: p["paid"] for p in props("wards", y)}
        top, *rest = sorted(paid, key=paid.get, reverse=True)
        wards[y] = {
            "paid_M": {w: m(v) for w, v in sorted(paid.items(), key=lambda kv: -kv[1])},
            "top": top,
            "top_share_pct": round(100 * paid[top] / sum(paid.values()), 1),
            "next_two": rest[:2],
            "next_two_M": m(paid[rest[0]] + paid[rest[1]]),
        }

    return {
        "citywide_M": {y: m(city[y]) for y in (2015, 2025)},
        "citywide_ratio_2025_2015": round(city[2025] / city[2015], 2),
        "99_hudson": {
            "paid_M": {y: round(p["paid"] / 1e6, 2 if y == 2025 else 1) for y, p in hudson.items()},
            "share_2025_pct": share(h25["paid"], 2025),
            "area_sqft": round(h25["area_sqft"]),
            "paid_per_sqft_2025": round(h25["paid"] / h25["area_sqft"]),
        },
        PORTFOLIO: {
            "blocks": len(pf_blocks),
            "paid_M": {y: m(pf_paid[y]) for y in (2015, 2018, 2021, 2023, 2025)},
            "share_2025_pct": round(100 * pf_paid[2025] / city[2025], 1),
            "share_range_pct": [round(min(100 * pf_paid[y] / city[y] for y in YEARS), 1), round(max(100 * pf_paid[y] / city[y] for y in YEARS), 1)],
            "step_2021_2023_M": m(pf_paid[2023] - pf_paid[2021]),
        },
        "harborside": {
            "paid_M": {y: m(hb[y]["paid"]) for y in (2015, 2018, 2025)},
            "share_2025_pct": round(100 * hb[2025]["paid"] / city[2025], 1),
            "area_sqft": round(hb[2025]["area_sqft"]),
            "paid_per_sqft_2025": round(hb[2025]["paid"] / hb[2025]["area_sqft"], 2),
        },
        "wards": wards,
    }


@click.command()
@click.option("-p", "--portfolios", type=click.Path(exists=True, dir_okay=False, path_type=Path), default=DEFAULT_PORTFOLIOS, show_default=True, help="portfolios.json (DVC-tracked)")
def story(portfolios: Path):
    """Print the figures `/story` quotes (JSON), from the GeoJSONs the `.dvc`s record."""
    print(json.dumps(figures(portfolios), indent=2))
