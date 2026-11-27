"""T4: names agree between configurations, outside the regions that differ by design.

This is the test the brief asks D9 to be iterated against, so it also records
D9's acceptance criterion.

Magnets are matched **by position** and never by old name (D20). ``mbd.N`` is a
running index over the whole ring: Z has three more ``mbd`` than T, so from
``mbd.4982`` onwards the two configurations disagree about which physical magnet
a name refers to, and comparing by it manufactures thousands of false
differences (bug B8).

Builds all four configurations, so it is the slowest test in the suite.
"""

from __future__ import annotations

import collections
from pathlib import Path

import pytest

from catalogue.build import build
from cross_configuration import compare_configurations, position_keys


@pytest.fixture(scope="module")
def catalogues(available_configurations, catalogue_builds) -> dict:
    if len(available_configurations) < 2:
        pytest.skip("need at least two configurations to compare")
    return {c: catalogue_builds(c, 1) for c in available_configurations}


# ── The matching itself ──────────────────────────────────────────────────────


def test_position_keys_are_unique() -> None:
    """Two magnets must never share a position key, or one would be lost."""
    magnets = [
        {"name": "a", "region": "ARC12", "family": "MBD", "s": 1.0, "new_name": "X"},
        {"name": "b", "region": "ARC12", "family": "MBD", "s": 2.0, "new_name": "Y"},
        {"name": "c", "region": "ARC12", "family": "QD1A", "s": 3.0, "new_name": "Z"},
    ]
    keyed = position_keys(magnets)
    assert len(keyed) == 3
    assert keyed[("ARC12", "MBD", 0)]["name"] == "a"
    assert keyed[("ARC12", "MBD", 1)]["name"] == "b"
    assert keyed[("ARC12", "QD1A", 0)]["name"] == "c"


def test_position_keys_order_by_s_not_by_name() -> None:
    """The ordinal must follow the ring, not alphabetical order of old names."""
    magnets = [
        {"name": "mbd.9", "region": "ARC12", "family": "MBD", "s": 1.0, "new_name": "A"},
        {"name": "mbd.10", "region": "ARC12", "family": "MBD", "s": 2.0, "new_name": "B"},
    ]
    keyed = position_keys(magnets)
    assert keyed[("ARC12", "MBD", 0)]["name"] == "mbd.9"


def test_every_magnet_gets_a_key(catalogues: dict) -> None:
    for configuration, catalogue in catalogues.items():
        magnets = catalogue.magnets.to_dict("records")
        assert len(position_keys(magnets)) == len(magnets), (
            f"{configuration}: two magnets collided on one position key"
        )


def test_differences_are_confined_to_sector_six(catalogues: dict) -> None:
    """Every difference must be in sector 6, the RF straight's sector."""
    differences, unmatched = compare_configurations(catalogues)
    regions = {d.region for d in differences} | {u[0] for u in unmatched}
    outside = {r for r in regions if "6" not in r}
    assert not outside, f"differences outside sector 6: {sorted(outside)}"


def test_whth_configurations_agree_with_each_other(catalogues: dict) -> None:
    """W, H and T share one RF straight layout; only Z differs.

    The brief records this ("W/H/T identical to each other"), and it is worth
    asserting: a difference appearing among them would mean the layout had
    started varying with energy somewhere new.
    """
    present = [c for c in ("w", "h", "t") if c in catalogues]
    if len(present) < 2:
        pytest.skip("need at least two of w, h, t")
    subset = {c: catalogues[c] for c in present}
    differences, unmatched = compare_configurations(subset)
    assert not differences, (
        f"{len(differences)} names differ among W/H/T: "
        + ", ".join(
            f"{d.region} {d.family} {d.new_name_a}/{d.new_name_b}"
            for d in differences[:10]
        )
    )
    assert not unmatched, f"{len(unmatched)} positions differ among W/H/T"
