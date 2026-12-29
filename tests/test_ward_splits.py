import json
from pathlib import Path

import geopandas as gpd
import shapely
from shapely.geometry import box

from jc_taxes.geojson_yearly import ward_splits

DATA = Path(__file__).parent / "data"


def test_ward_splits_projected_self_intersection():
    # Block 15904 as written to `taxes-2016-blocks.geojson`: valid in WGS84,
    # self-intersecting once projected to NJ State Plane, where GEOS raised
    # "side location conflict" on the ward intersection.
    g = shapely.geometry.shape(json.loads((DATA / "block-15904-2016.json").read_text()))
    assert g.is_valid
    x0, y0, x1, y1 = g.bounds
    xm = (x0 + x1) / 2
    wards = gpd.GeoDataFrame(
        {"ward": ["A", "B"]},
        geometry=[box(x0 - 1e-3, y0 - 1e-3, xm, y1 + 1e-3), box(xm, y0 - 1e-3, x1 + 1e-3, y1 + 1e-3)],
        crs="EPSG:4326",
    )
    assert ward_splits([g], wards) == {0: {"A": 0.417, "B": 0.583}}
