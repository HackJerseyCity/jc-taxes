"""The data pipeline as DVX stages: each output's `.dvc` records its `cmd`, the
data it was built from (`deps`, md5s) and the code (`git_deps`, blob / tree
SHAs), so `dvx status` says what's stale and `dvx run <target>` rebuilds it.

    HLS refresh ─ packed records ─ payments ─┬─ combined parcels ─┐
    county parcels ────────────────────────┘   legacy parcels ──┤
    packed records, tax records, TIGER water, census,           │
    BHI registry, MOD-IV ───────────────────────────────────────┴─ taxes-{year}-{view}.geojson (×60)
        ├─ bundle: geom-* / values-* / ward-shapes-* (app data) + data/d1/parcels.sql
        │    (lot / unit views also read MOD-IV and its exempt terms: MOD-IV ─ exempt)
        └─ data/d1/aggregates.sql (+ portfolios.json)
    portfolios.json ─ data/d1/portfolios.sql
    side effects: R2 `br/<md5>` copies (deploy/r2-br), D1 loads (deploy/{dev,prod}/d1)

External inputs (county parcel layer, tax-record snapshots, TIGER water, MOD-IV)
are plain DVX-tracked leaves; their refresh commands are in
`specs/dvx-pipeline.md`. Fetch stages (no data deps, or only the MOD-IV file
choosing what to fetch; run forced, in Batch): `jct hls refresh` re-pulls every
packed HLS account, `jct bhi pull` the state's multiple-dwelling registry, `jct
modiv exempt` Rutgers' exempt / PILOT terms.

`jct pipeline write` (re)writes every stage's `.dvc` provenance. Outputs'
recorded hashes are kept; only `meta.computation` changes.
"""
from os import chdir
from os.path import relpath
from pathlib import Path

import click
from utz import err

from .aggregates import YEARS
from .assessed import LATEST
from .bundle import ASSESSED_VIEWS, SMALL_VIEWS, VIEWS
from .paths import ROOT

PKG = "src/jc_taxes"

# External / manually-refreshed inputs (tracked, no computation).
COUNTY = "data/parcels/Hudson_County_Parcels_April_2026.geojson"
LEGACY = "data/parcels/legacy_combined.parquet"
ENRICHED = "data/taxrecords_enriched.parquet"
TIGER = "data/tiger/tl_2023_34017_areawater.zip"
PORTFOLIOS = "www/public/portfolios.json"
# Latest Treasury MOD-IV (`jct modiv pull-treasury -y Y` + `jct modiv parse`):
# lot / unit assessed values in the bundle.
MODIV = f"data/modiv/treasury/{LATEST}.parquet"
LEAVES = (COUNTY, LEGACY, ENRICHED, TIGER, PORTFOLIOS, MODIV)

HLS = "data/hls/JerseyCity.parquet"
BHI = "data/bhi/JerseyCity.parquet"
EXEMPT = "data/modiv/exempt/JerseyCity.parquet"
PAYMENTS = "data/payments.parquet"
COMBINED = "data/jc_parcels_combined.parquet"
D1_PARCELS = "data/d1/parcels.sql"
D1_AGGREGATES = "data/d1/aggregates.sql"
D1_PORTFOLIOS = "data/d1/portfolios.sql"


def stages():
    """Every computed Artifact (outputs + side effects), upstream first."""
    from dvx.run.artifact import Artifact, Computation

    def leaf(path: str) -> Artifact:
        return Artifact(path=path)

    def code(*mods: str) -> list[str]:
        return [f"{PKG}/{m}.py" for m in mods]

    county, legacy, enriched, tiger, portfolios, modiv = map(leaf, LEAVES)
    # A fetch: re-pulls every packed account from HLS (no data deps; run with `-f`).
    hls = Artifact(HLS, Computation(
        cmd="python -m jc_taxes.cli hls refresh -j 4",
        deps=[],
        git_deps=code("hls", "api", "paths"),
    ))
    # The state's registry of multiple dwellings: units per building (`jct bhi pull`; run with `-f`).
    bhi = Artifact(BHI, Computation(
        cmd="python -m jc_taxes.cli bhi pull",
        deps=[],
        git_deps=code("bhi", "paths"),
    ))
    # Exempt / PILOT terms per class-15 record, from Rutgers' MOD-IV API (`jct modiv exempt`; run with `-f`).
    exempt = Artifact(EXEMPT, Computation(
        cmd="python -m jc_taxes.cli modiv exempt",
        deps=[modiv],
        git_deps=code("modiv", "assessed", "paths"),
    ))
    payments = Artifact(PAYMENTS, Computation(
        cmd="python -m jc_taxes.payments",
        deps=[hls],
        git_deps=code("payments", "hls", "paths"),
    ))
    combined = Artifact(COMBINED, Computation(
        # `dvx run` runs each cmd in its `.dvc`'s directory: paths are relative to it.
        cmd=f"python -m jc_taxes.cli parcels combine -c {relpath(COUNTY, Path(COMBINED).parent)}",
        deps=[county, legacy, payments],
        git_deps=code("parcels", "paths"),
    ))
    geojson = {
        (year, view): Artifact(f"www/public/taxes-{year}-{suffix}.geojson", Computation(
            cmd=f"python -m jc_taxes.geojson_yearly -y {year} -a {view}",
            deps=[combined, payments, enriched, hls, tiger, bhi, modiv],
            git_deps=[*code("geojson_yearly", "hls", "census", "coastline", "building_desc", "bhi", "assessed", "paths"), "census"],
        ))
        for view, suffix in VIEWS.items()
        for year in YEARS
    }
    by_view = {view: [geojson[(y, view)] for y in YEARS] for view in VIEWS}
    all_geojson = list(geojson.values())

    # `jct bundle` writes every view's files in one run: co-outputs share the
    # cmd; each depends only on its own view's GeoJSONs.
    bundle_cmd = "python -m jc_taxes.cli bundle -n"
    bundle_code = code("bundle", "stats", "paths", "assessed", "modiv")

    def bundled(path: str, deps: list) -> Artifact:
        return Artifact(path, Computation(cmd=bundle_cmd, deps=deps, git_deps=bundle_code))

    bundle = []
    for view, suffix in VIEWS.items():
        deps = by_view[view]
        geom_deps = [*deps, modiv, exempt] if view in ASSESSED_VIEWS else deps
        bundle.append(bundled(f"www/public/geom-{suffix}.geojson", geom_deps))
        if view in SMALL_VIEWS:
            bundle += [bundled(f"www/public/values-{suffix}-{y}.json", deps) for y in YEARS]
            if view == "ward":
                bundle += [bundled(f"www/public/ward-shapes-{y}.json", deps) for y in YEARS]
        else:
            bundle += [bundled(f"www/public/values-{suffix}-{y}.bin", deps) for y in YEARS]
    d1_parcels = bundled(D1_PARCELS, by_view["lot"] + by_view["unit"])

    d1_aggregates = Artifact(D1_AGGREGATES, Computation(
        cmd="python -m jc_taxes.cli aggregates -n",
        deps=[*all_geojson, portfolios],
        git_deps=code("aggregates", "stats", "paths"),
    ))
    d1_portfolios = Artifact(D1_PORTFOLIOS, Computation(
        cmd="python -m jc_taxes.cli d1 portfolios",
        deps=[portfolios],
        git_deps=code("d1"),
    ))
    d1_sql = [d1_parcels, d1_aggregates, d1_portfolios]

    # Side effects (no outs): the `.dvc` records what was last pushed.
    r2_br = Artifact("deploy/r2-br", Computation(
        cmd="python -m jc_taxes.cli r2 precompress",
        deps=bundle,
        git_deps=code("r2"),
    ))
    d1_loads = [
        Artifact(f"deploy/{env}/d1", Computation(
            cmd=f"python -m jc_taxes.cli d1 load -d {db}",
            deps=d1_sql,
            git_deps=[*code("d1"), "edge/d1/migrations"],
        ))
        for env, db in (("dev", "jct-dev"), ("prod", "jct"))
    ]
    return [hls, bhi, exempt, payments, combined, *all_geojson, *bundle, *d1_sql, r2_br, *d1_loads]


@click.group()
def pipeline():
    """DVX pipeline provenance."""


@pipeline.command()
@click.option("-n", "--dry-run", is_flag=True, help="List the `.dvc` files that would be written.")
def write(dry_run: bool):
    """(Re)write every stage's `.dvc` (`meta.computation`: cmd, deps, git_deps)."""
    from dvx.run.artifact import Artifact
    from dvx.run.dvc_files import read_dvc_file

    chdir(ROOT)  # stage paths are repo-relative
    arts = stages()
    # Recorded hashes win over the workspace: `write_dvc` otherwise re-hashes
    # any output / dep present on disk, and a stale local copy (outputs built
    # in Batch, never pulled) would overwrite the committed md5s.
    seen = {}
    todo = list(arts)
    while todo:
        a = todo.pop()
        if id(a) in seen:
            continue
        seen[id(a)] = a
        if a.computation:
            todo += [d for d in a.computation.deps if isinstance(d, Artifact)]
    for a in seen.values():
        prior = read_dvc_file(Path(a.path))
        if prior is not None and prior.md5:
            a.md5, a.size = prior.md5, prior.size
    for a in arts:
        if dry_run:
            print(f"{a.path}.dvc")
        else:
            a.write_dvc()
    err(f"{'would write' if dry_run else 'wrote'} {len(arts)} .dvc files")
