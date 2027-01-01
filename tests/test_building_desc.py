"""Unit counts in MOD IV building descriptions (examples from the 2026 Jersey City list)."""
import pytest

from jc_taxes.building_desc import parse_building_desc


@pytest.mark.parametrize("desc, units", [
    # already read before the fix
    ("2S-F-D-2U-H", 2),
    ("2SFD2UH", 2),
    ("8S-BF-138UCONDO", 138),
    ("25-3S594U-D(24)", 594),
    # count after a prefix inside its token
    ("25-3S-D594U-H(1", 594),
    ("2S-3S-D600UH(24", 600),
    ("5 BLDG 134U H(1", 134),
    ("3S-B-1C5U-CONDO", 5),
    ("3S-F6U-G3-CONDO", 6),
    ("3S-B&F20U", 20),
    ("2.5S-F-D2UHCBG2", 2),
    ("5SBT-B-D10U-H", 10),
    ("6S-B-RC163U-86P", 163),
    # count after a word and a period
    ("MISC.330U-142PK", 330),
    ("2S-F.D.2U-H-BG2", 2),
    # dash or "H" between the number and the U
    ("1S-F-D-1-U-H", 1),
    ("4S-B-10-U-H", 10),
    ("3&4S-FC-10H-U", 10),
    ("2S-F-D-2H-U-G1-", 2),
    # no count
    ("VACANT LAND", None),
    ("1S-B-C-G", None),
    ("URBAN RENEWAL", None),
])
def test_units(desc, units):
    assert parse_building_desc(desc)["units"] == units


def test_fallback_changes_only_units():
    """The fallback fills a missing unit count and leaves the other fields as the token parser read them."""
    r = parse_building_desc("2.5S-F-D2UHCBG2")
    assert r["stories"] == 2.5 and r["construction"] == "frame" and r["units"] == 2


def test_fallback_does_not_split_numbers():
    assert parse_building_desc("1S-X1.5U")["units"] is None


@pytest.mark.parametrize("desc, proposed, units", [
    ("PROP.57S-367U-C", True, 367),
    ("PR.60S-C-802U-P", True, 802),
    ("PROP.1S-IN-W-P", True, None),
    ("2S-F-D-2U-H", False, 2),
    ("PRIVATE GARAGE", False, None),
    ("COMMON AREA", False, None),
])
def test_proposed(desc, proposed, units):
    r = parse_building_desc(desc)
    assert (r["proposed"], r["units"]) == (proposed, units)
