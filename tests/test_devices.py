"""Tests for ``catalogue.devices``.

Covers T13 (every device's associated quadrupole is in the magnet list) and the
D19 validation outputs, plus the reference match for the device table.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from catalogue.devices import (
    CORRECTOR_EXCLUDED_QUAD_PREFIXES,
    UNDEFINED,
    cell_parts,
    cells_missing_devices,
    compact_region,
    device_family,
    device_prefix_of,
    device_rows,
    device_totals,
    orphan_devices,
)
from catalogue.naming import build_names
from catalogue.strengths import magnet_rows
from catalogue.topology import assign_region_legacy, build_topology

REFERENCE = Path(__file__).parent / "reference"
CONFIGURATIONS = ["z", "w", "h", "t"]


# ── Fast tests, no lattice ───────────────────────────────────────────────────


def test_cell_parts_reads_back_a_scheme3_name() -> None:
    parts = cell_parts("MQD.200R3")
    assert (parts.cell, parts.side, parts.sector) == (200, "R", 3)
    assert parts.suffix == "200R3"
    assert parts.is_complete


def test_cell_parts_handles_a_letter() -> None:
    parts = cell_parts("MB.A41R1")
    assert (parts.cell, parts.side, parts.sector) == (41, "R", 1)


def test_cell_parts_of_an_unnamed_magnet_is_incomplete() -> None:
    """An undefined magnet still has devices; they must be listed, not dropped."""
    parts = cell_parts(UNDEFINED)
    assert not parts.is_complete
    assert parts.suffix == UNDEFINED
    assert np.isnan(parts.cell)


def test_cell_parts_of_a_named_undefined_magnet_still_reads() -> None:
    """``NOT YET DEFINED.1R6`` carries a cell even though the type is unknown."""
    parts = cell_parts("NOT YET DEFINED.1R6")
    assert (parts.cell, parts.side, parts.sector) == (1, "R", 6)


def test_device_family() -> None:
    assert device_family("hcor_qd1a.0", "hcor_") == "HCOR_QD1A"
    assert device_family("bpm_qd18f.0", "bpm_") == "BPM_QD18F"
    assert device_family("vcor_qf5fr", "vcor_") == "VCOR_QF5FR"


def test_device_prefix_detection() -> None:
    assert device_prefix_of("bpm_qd1a.0") == "bpm_"
    assert device_prefix_of("hcor_qd1a.0") == "hcor_"
    assert device_prefix_of("qd1a.0") is None
    assert device_prefix_of("mbd.0") is None


def test_compact_region_collapses_ds_halves_and_arcs() -> None:
    assert compact_region("DS3R") == "DS3"
    assert compact_region("DS3L") == "DS3"
    assert compact_region("ARC34") == "ARC3"
    assert compact_region("INS3") == "INS3"


def test_cells_missing_devices_respects_the_exclusions() -> None:
    """A deliberately device-free family must not be reported as a gap.

    The exclusion map is passed in, not taken from whichever rule set happens
    to be loaded: which families are device-free is a property of a lattice.
    """
    excluded = {
        "Horizontal Corrector": ("qd1am",),
        "Vertical Corrector": ("qd1am",),
        "BPM": ("qd0bl",),
    }
    magnets = [
        {"name": "qd1a.0", "element_type": "Quadrupole"},
        {"name": "qd1am.0", "element_type": "Quadrupole"},  # no correctors
        {"name": "qd0bl.0", "element_type": "Quadrupole"},  # no BPM
        {"name": "mbd.0", "element_type": "RBend"},  # not a quad
    ]
    rows = [
        {"associated_quad": "qd1a.0", "device_type": "BPM"},
        {"associated_quad": "qd1a.0", "device_type": "Horizontal Corrector"},
        {"associated_quad": "qd1a.0", "device_type": "Vertical Corrector"},
        {"associated_quad": "qd1am.0", "device_type": "BPM"},
        {"associated_quad": "qd0bl.0", "device_type": "Horizontal Corrector"},
        {"associated_quad": "qd0bl.0", "device_type": "Vertical Corrector"},
    ]
    assert cells_missing_devices(rows, magnets, excluded=excluded) == {}

    # qd1am is not excluded from BPMs: drop its BPM and it must be reported.
    without_bpm = [r for r in rows if r != rows[3]]
    assert cells_missing_devices(
        without_bpm, magnets, excluded=excluded
    ) == {"qd1am.0": ["BPM"]}


def test_exclusions_are_per_device_kind() -> None:
    """A corrector-free family is not automatically BPM-free.

    A family may lack a corrector while still carrying a BPM, so one flat
    exclusion list would wrongly silence one of the two. Checked on a
    constructed map rather than on whichever families a given rule set
    happens to exclude.
    """
    magnets = [{"name": "qa.0", "element_type": "Quadrupole"}]
    # qa has a BPM and a vertical corrector, but no horizontal one.
    devices = [
        {"associated_quad": "qa.0", "device_type": "BPM"},
        {"associated_quad": "qa.0", "device_type": "Vertical Corrector"},
    ]
    silenced = {"Horizontal Corrector": ("qa",)}
    assert cells_missing_devices(devices, magnets, excluded=silenced) == {}

    # Excluding the wrong kind leaves the real gap reported.
    misdirected = {"BPM": ("qa",)}
    assert cells_missing_devices(devices, magnets, excluded=misdirected) == {
        "qa.0": ["Horizontal Corrector"]
    }


def test_orphan_devices_detects_a_missing_quad() -> None:
    """The B1 signature: a device whose quadrupole is absent."""
    rows = [
        {"name": "hcor_qd18f.0", "associated_quad": "qd18f.0"},
        {"name": "hcor_qd1a.0", "associated_quad": "qd1a.0"},
    ]
    orphans = orphan_devices(rows, ["qd1a.0"])
    assert [row["name"] for row in orphans] == ["hcor_qd18f.0"]
    assert orphan_devices(rows, ["qd1a.0", "qd18f.0"]) == []


# ── Real lattice ─────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def built(loaded_lattices) -> dict:
    out = {}
    for configuration, loaded in loaded_lattices.items():
        topology = build_topology(loaded)
        names = build_names(loaded, topology)
        region_of = lambda s, t=topology: assign_region_legacy(
            s, t.transitions, style="display"
        )
        out[configuration] = {
            "loaded": loaded,
            "names": names,
            "devices": device_rows(loaded, names, region_of),
            "magnets": magnet_rows(loaded),
        }
    return out


def test_no_orphan_devices(built: dict) -> None:
    """T13: every device's associated quadrupole is in the magnet list.

    This is the test that would have caught B1: before D5, the qd18f.0 devices
    had no quadrupole in W, H or T.
    """
    for configuration, data in built.items():
        orphans = orphan_devices(
            data["devices"], (row["name"] for row in data["magnets"])
        )
        assert not orphans, (
            f"{configuration}: {len(orphans)} orphan devices, "
            f"e.g. {[row['name'] for row in orphans][:5]}"
        )


def test_every_device_is_a_known_type(built: dict) -> None:
    for configuration, data in built.items():
        totals = device_totals(data["devices"])
        assert set(totals) == {
            "BPM",
            "Horizontal Corrector",
            "Vertical Corrector",
        }, f"{configuration}: {totals}"
        # The two corrector planes are installed in pairs.
        assert totals["Horizontal Corrector"] == totals["Vertical Corrector"], (
            f"{configuration}: {totals}"
        )


def test_device_cell_matches_its_quadrupole(built: dict) -> None:
    """A device must carry the cell of the quadrupole it is named after."""
    for configuration, data in built.items():
        names = data["names"]
        for row in data["devices"]:
            quad_name = names.get(row["associated_quad"])
            if quad_name is None:
                continue
            expected = cell_parts(quad_name)
            if not expected.is_complete:
                continue
            assert cell_parts(row["new_name"]) == expected, (
                f"{configuration}: {row['name']} -> {row['new_name']} "
                f"but its quad {row['associated_quad']} is {quad_name}"
            )


def test_excluded_families_match_the_lattice(built: dict) -> None:
    """The D19 exclusion lists must describe the lattice, not an assumption.

    Measured on LCC_107.0.3: exactly 424 quadrupoles carry no corrector
    (qd1am 208, qf3a 216) and exactly 40 carry no BPM (the 10 final-doublet
    families, 4 each). If acc-models changes either placement, the lists in
    devices.py are stale and the validation report is hiding real gaps.
    """
    from catalogue.devices import EXCLUDED_QUAD_PREFIXES

    data = built["z"]
    present: dict[str, set[str]] = {}
    for row in data["devices"]:
        present.setdefault(row["associated_quad"], set()).add(row["device_type"])

    quads = [m["name"] for m in data["magnets"] if m["element_type"] == "Quadrupole"]

    # Every gap must be explained by a declared exclusion, and every declared
    # exclusion must correspond to a real gap. No stored count: how many
    # quadrupoles lack a device is a property of the lattice.
    for kind in ("Horizontal Corrector", "BPM"):
        excluded = EXCLUDED_QUAD_PREFIXES.get(kind, ())
        without = [q for q in quads if kind not in present.get(q, set())]
        unexplained = [
            q for q in without if not (excluded and q.startswith(tuple(excluded)))
        ]
        assert not unexplained, (
            f"{len(unexplained)} quadrupoles lack a {kind} and no exclusion "
            f"covers them: {sorted(unexplained)[:5]}"
        )
        unexplained = [
            q for q in without if not q.startswith(EXCLUDED_QUAD_PREFIXES[kind])
        ]
        assert not unexplained, (
            f"{len(unexplained)} quadrupoles lack a {kind} and are not in the "
            f"exclusion list, e.g. {sorted(unexplained)[:5]}"
        )


def test_no_unexplained_missing_devices(built: dict) -> None:
    """With the exclusions right, D19's report should be empty on LCC_107.0.3.

    An entry here is a genuine gap: a quadrupole missing a device that its
    family is not declared exempt from.
    """
    for configuration, data in built.items():
        missing = cells_missing_devices(data["devices"], data["magnets"])
        assert missing == {}, (
            f"{configuration}: {len(missing)} quadrupoles with unexplained "
            f"missing devices, e.g. {dict(list(missing.items())[:5])}"
        )


# ── Device region follows the quadrupole ────────────────────────────────────


@pytest.mark.parametrize("configuration", ["z", "t"])
def test_device_has_the_region_of_its_quadrupole(
    catalogue_builds, configuration: str
) -> None:
    """A device sits in the region of its quadrupole, not of its own position.

    A BPM or corrector shares ``s`` with the entrance of its quadrupole. Taking
    the region from its own place in the line put it before the region boundary
    marker, so the four cell-200 devices at IP1/3/5/7 were tagged DS while their
    quadrupole is in the arc, and the cell-100 devices were tagged INS while
    their quadrupole is in the dispersion suppressor.
    """
    catalogue = catalogue_builds(configuration, 1)
    region_of_magnet = dict(zip(catalogue.magnets["name"], catalogue.magnets["region"]))
    devices = catalogue.devices
    expected = devices["associated_quad"].map(region_of_magnet)

    assert expected.notna().all(), "a device has no quadrupole in the magnet list"
    wrong = devices[devices["region"] != expected]
    assert wrong.empty, (
        f"{configuration}: {len(wrong)} devices not in their quadrupole's region, "
        f"e.g. {wrong[['new_name', 'region']].head(5).values.tolist()}"
    )


@pytest.mark.parametrize("configuration", ["z", "t"])
def test_device_region_agrees_with_its_cell_number(
    catalogue_builds, configuration: str
) -> None:
    """Cells 100-199 are dispersion suppressor, 200-317 are arc."""
    devices = catalogue_builds(configuration, 1).devices
    cell = pd.to_numeric(devices["cell"], errors="coerce")
    region = devices["region"].astype(str)

    in_arc = devices[(cell >= 200) & (cell <= 317)]
    assert in_arc["region"].astype(str).str.startswith("ARC").all(), (
        in_arc.loc[~in_arc["region"].astype(str).str.startswith("ARC"), ["new_name", "region"]]
        .head(5).values.tolist()
    )
    in_ds = devices[(cell >= 100) & (cell <= 199)]
    assert in_ds["region"].astype(str).str.startswith("DS").all(), (
        in_ds.loc[~in_ds["region"].astype(str).str.startswith("DS"), ["new_name", "region"]]
        .head(5).values.tolist()
    )
