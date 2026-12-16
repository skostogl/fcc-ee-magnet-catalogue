"""The exact columns of every workbook sheet, and how each is derived.

The workbook must reproduce the old catalogue's columns, in the old order. The
headers were extracted from the reference workbook and committed to
``tests/reference/workbook_headers.json``; ``tests/test_views.py`` compares what
this module produces against that file, so a missing or reordered column is a
test failure rather than something a reader discovers.

**The one intended difference.** The old catalogue had a single ``Comment``
column that actually held the magnet's *description*, which left nowhere to put
anything else. Maintainer's decision of 2026-11-25: that column becomes
``Description``, and a new, empty-by-default ``Comment`` is appended at the end
of each sheet that had one, for additional notes. Today ``Comment`` carries the
trim and separation-dipole flags.

Everything here is selection, renaming and aggregation. No physics.
"""

from __future__ import annotations

import re
from typing import Any

import numpy as np
import pandas as pd

from catalogue.naming import LETTERED_CODES


#: Old heading -> new heading. The only renaming the rewrite introduces.
RENAMED = {"Comment": "Description"}

#: Appended to every sheet that had a ``Comment`` column.
NEW_COMMENT = "Comment"

#: Columns a beam-1 build cannot fill. Present and empty, so the sheet keeps
#: the old shape and a beam-2 build can populate them without moving anything.
BEAM2_COLUMNS = (
    "B2 element name", "B2 element",
    "Centre horizontal separation [m]", "Centre vertical separation [m]",
    "Centre 3D separation [m]", "Distance to B2 trajectory [m]",
    "Horizontal separation [m]", "Vertical separation [m]",
    "3D separation [m]",
    "Horizontal sep. min [m]", "Horizontal sep. max [m]",
    "Vertical sep. min [m]", "Vertical sep. max [m]",
    "3D sep. min [m]", "3D sep. max [m]",
)

#: Sheet title (row 1) for every sheet, exactly as the old catalogue wrote it,
#: em dash and all. Recorded in tests/reference/workbook_titles.json and
#: compared there, because I set several of these by hand and got them wrong.
SHEET_TITLES: dict[str, str] = {
    'Cover': 'FCC-ee Magnet & Circuit Report',
    'Summary_All': 'FCC-ee — All Magnet Families',
    'Summary_Dipoles': 'FCC-ee — Dipole Families',
    'Summary_Quads': 'FCC-ee — Quadrupole Families',
    'Summary_Sexts': 'FCC-ee — Sextupole & Multipole Families',
    'By_Region': 'FCC-ee — Magnet Families by Region',
    'Elements_Flat': 'FCC-ee — All Magnets Element-by-Element (with Circuits)',
    'Circuits_Dipoles': 'FCC-ee — Main Dipole Circuits (DS + ARC + DS per sector)',
    'Circuits_Quads': 'FCC-ee — Arc+DS Quadrupole Circuits (QF/QD, two consecutive halves)',
    'Circuits_Sexts': 'FCC-ee — Arc Sextupole Circuits (one SF1A/SF2A/SD1A/SD2A circuit per arc)',
    'Indiv_Powered': 'FCC-ee — Individually Powered Magnets (not in main arc circuits)',
    'Higher_Multipoles': 'FCC-ee — Thin Higher-Order Multipoles (Octupoles and Decapoles)',
    'Correctors_BPMs': 'FCC-ee — Correctors, BPMs, and Complete Cell Attribution',
    'Circuit_Overview': 'FCC-ee — Circuit Overview and Inter-beam Separations',
}

#: Element types in the order the old sheets listed them within a region.
TYPE_ORDER = ("RBend", "Quadrupole", "Sextupole", "Multipole")


def region_sort_key(region: str) -> tuple[int, str]:
    """Arcs first, then dispersion suppressors, then insertions.

    The old By_Region sheet ordered regions this way -- by kind, then
    alphabetically within the kind, so DS1L precedes DS1R -- rather than in ring
    order. Keeping it means the sheet reads as it always has.
    """
    text = str(region)
    if text.startswith("ARC"):
        return (0, text)
    if text.startswith("DS"):
        return (1, text)
    return (2, text)


#: Headings that name a beam. The specs are written beam-1 flavour, so in a
#: beam-2 catalogue the B1/B2 tokens swap or the heading says the opposite of
#: what the column holds. Only the labels move: order, count and the primary
#: CSV/TFS column names are untouched.
BEAM_SPECIFIC_HEADINGS = (
    "B1 s [m]",
    "B1 survey X [m]",
    "B1 survey Y [m]",
    "B1 survey Z [m]",
    "B2 element name",
    "B2 element",
    "Distance to B2 trajectory [m]",
)


def heading_for_beam(heading: str, beam: int) -> str:
    """Swap the B1/B2 tokens in a heading when the build is beam 2."""
    if beam != 2 or heading not in BEAM_SPECIFIC_HEADINGS:
        return heading
    return heading.replace("B1", "\x00").replace("B2", "B1").replace("\x00", "B2")


def rename_for_beam(frame: pd.DataFrame, beam: int) -> pd.DataFrame:
    """Relabel a view's beam-specific columns for the beam being catalogued."""
    if beam != 2:
        return frame
    return frame.rename(
        columns={
            column: heading_for_beam(str(column), beam) for column in frame.columns
        }
    )


_CELL_SUFFIX = re.compile(r"\d+[LR]\d+(?:\.[A-Z])?$")


def type_code(new_name: Any) -> str:
    """``MB.A41R1.P`` -> ``MB``; ``MQD.200R3.E`` -> ``MQD``.

    The family's naming code: the new name with its cell, side, sector and beam
    removed. A main dipole's letter says where it sits in its half-cell, not
    what it is, so it is removed too.
    """
    code = _CELL_SUFFIX.sub("", str(new_name)).rstrip(".")
    base, dot, letter = code.rpartition(".")
    if dot and len(letter) == 1 and base in LETTERED_CODES:
        return base
    return code


def family_regions(magnets: pd.DataFrame) -> dict[str, str]:
    """Family -> a compacted list of the regions it appears in.

    Reproduces the old compaction exactly, including its truncations: all eight
    arcs collapse to ``All ARCs``, all sixteen DS to ``All DS``, and otherwise
    the first few are listed with an ellipsis. The truncation limits differ per
    region kind because that is what the old code did.
    """
    out: dict[str, str] = {}
    for family, group in magnets.groupby("family"):
        regions = sorted({str(r) for r in group["region"]})
        arcs = [r for r in regions if r.startswith("ARC")]
        ds = [r for r in regions if r.startswith("DS")]
        insertions = [r for r in regions if r.startswith("INS")]

        parts: list[str] = []
        if len(arcs) == 8:
            parts.append("All ARCs")
        elif arcs:
            parts.append(", ".join(arcs))
        if len(ds) == 16:
            parts.append("All DS")
        elif ds:
            parts.append(", ".join(ds[:4]) + ("..." if len(ds) > 4 else ""))
        if insertions:
            parts.append(
                ", ".join(insertions[:3]) + ("..." if len(insertions) > 3 else "")
            )
        out[family] = " | ".join(parts) if parts else ", ".join(regions[:3])
    return out


def family_circuits(magnets: pd.DataFrame, standalone_prefix: str) -> dict[str, str]:
    """Family -> a compacted description of the circuits it belongs to.

    Same wording as the old sheet: ``N shared circuits: a, b...`` with a
    ``; M standalone`` suffix, ``M standalone circuits`` for a family that is
    only ever individually powered, and ``NO CIRCUIT ASSIGNMENT`` for neither.
    """
    shared: dict[str, set[str]] = {}
    standalone: dict[str, set[str]] = {}
    for family, group in magnets.groupby("family"):
        for name, circuit in zip(group["name"], group["circuit"].astype(str)):
            if circuit.startswith(standalone_prefix):
                standalone.setdefault(family, set()).add(name)
            else:
                shared.setdefault(family, set()).add(circuit)

    out: dict[str, str] = {}
    for family in sorted(set(magnets["family"])):
        circuits = sorted(shared.get(family, ()))
        n_standalone = len(standalone.get(family, ()))
        if circuits:
            suffix = f"; {n_standalone} standalone" if n_standalone else ""
            out[family] = (
                f"{len(circuits)} shared circuits: "
                + ", ".join(circuits[:2])
                + ("..." if len(circuits) > 2 else "")
                + suffix
            )
        elif n_standalone:
            out[family] = f"{n_standalone} standalone circuits"
        else:
            out[family] = "NO CIRCUIT ASSIGNMENT"
    return out


def _blank(frame: pd.DataFrame, columns: tuple[str, ...]) -> pd.DataFrame:
    for column in columns:
        if column not in frame.columns:
            frame[column] = ""
    return frame


def _finish(frame: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    """Add any missing column as empty, then return exactly ``columns``."""
    frame = frame.copy()
    _blank(frame, tuple(c for c in columns if c not in frame.columns))
    return frame[columns]


# ── Summary sheets ───────────────────────────────────────────────────────────

SUMMARY_COLUMNS = [
    "New Name (type)", "Family", "Element Type", "Count (#)", "Length [m]",
    "Angle [rad]", "B-field [T]", "k1 [1/m²]", "Gradient [T/m]",
    "Field@35mm [T]", "k2 [1/m³]", "Sext Grad [T/m²]",
    "Sext Field [T]", "βx mean [m]", "βy mean [m]", "Circuits",
    "Regions", "Description", NEW_COMMENT,
]


def summary_frame(magnets: pd.DataFrame, standalone_prefix: str) -> pd.DataFrame:
    """One row per family, with the old summary sheet's columns and order."""
    regions = family_regions(magnets)
    circuits = family_circuits(magnets, standalone_prefix)

    grouped = magnets.groupby(["family", "element_type"], sort=False, dropna=False)
    summary = grouped.agg(
        **{
            "Count (#)": ("name", "count"),
            "Length [m]": ("length", "mean"),
            "Angle [rad]": ("angle", "mean"),
            "B-field [T]": ("bfield", "mean"),
            "k1 [1/m²]": ("k1", "mean"),
            "Gradient [T/m]": ("qgrad", "mean"),
            "Field@35mm [T]": ("qfield", "mean"),
            "k2 [1/m³]": ("k2", "mean"),
            "Sext Grad [T/m²]": ("sgrad", "mean"),
            "Sext Field [T]": ("sfield", "mean"),
            "βx mean [m]": ("betx", "mean"),
            "βy mean [m]": ("bety", "mean"),
            "New Name (type)": ("new_name", lambda v: type_code(v.iloc[0])),
            "Description": ("description", "first"),
            NEW_COMMENT: ("comment", "first"),
        }
    ).reset_index()

    summary = summary.rename(
        columns={"family": "Family", "element_type": "Element Type"}
    )
    summary["Circuits"] = summary["Family"].map(circuits).fillna(
        "NO CIRCUIT ASSIGNMENT"
    )
    summary["Regions"] = summary["Family"].map(regions).fillna("")

    order = {"RBend": 0, "Multipole": 1, "Quadrupole": 2, "Sextupole": 3}
    summary["_order"] = summary["Element Type"].map(order).fillna(9)
    summary = summary.sort_values(
        ["_order", "Count (#)"], ascending=[True, False]
    ).drop(columns="_order")
    return _finish(summary.reset_index(drop=True), SUMMARY_COLUMNS)


BY_REGION_COLUMNS = [
    "Region", "New Name (type)", "Family", "Type", "Count", "Length [m]",
    "B-field [T]", "Gradient [T/m]", "Field@35mm [T]",
    "Sext Grad [T/m²]", "Sext Field [T]", "βx mean [m]",
    "βy mean [m]", "Circuits", "Description", NEW_COMMENT,
]


def by_region_frame(magnets: pd.DataFrame, standalone_prefix: str) -> pd.DataFrame:
    """One row per (region, family), in ring order."""
    circuits = family_circuits(magnets, standalone_prefix)

    grouped = magnets.groupby(
        ["region", "family", "element_type"], sort=False, dropna=False
    )
    summary = grouped.agg(
        **{
            "Count": ("name", "count"),
            "Length [m]": ("length", "mean"),
            "B-field [T]": ("bfield", "mean"),
            "Gradient [T/m]": ("qgrad", "mean"),
            "Field@35mm [T]": ("qfield", "mean"),
            "Sext Grad [T/m²]": ("sgrad", "mean"),
            "Sext Field [T]": ("sfield", "mean"),
            "βx mean [m]": ("betx", "mean"),
            "βy mean [m]": ("bety", "mean"),
            "New Name (type)": ("new_name", lambda v: type_code(v.iloc[0])),
            "Description": ("description", "first"),
            NEW_COMMENT: ("comment", "first"),
        }
    ).reset_index()

    summary = summary.rename(
        columns={"region": "Region", "family": "Family", "element_type": "Type"}
    )
    summary["Circuits"] = summary["Family"].map(circuits).fillna(
        "NO CIRCUIT ASSIGNMENT"
    )
    # Old order: arcs, then DS, then insertions, alphabetical within each kind;
    # and within a region, element types in TYPE_ORDER rather than alphabetical.
    summary["_region"] = summary["Region"].map(region_sort_key)
    summary["_type"] = summary["Type"].map(
        {name: index for index, name in enumerate(TYPE_ORDER)}
    ).fillna(len(TYPE_ORDER))
    summary = summary.sort_values(["_region", "_type", "Family"]).drop(
        columns=["_region", "_type"]
    )
    return _finish(summary.reset_index(drop=True), BY_REGION_COLUMNS)


# ── Element sheets ───────────────────────────────────────────────────────────

ELEMENTS_FLAT_COLUMNS = [
    "New Name (scheme 3)", "Old Name", "Region", "Circuit",
    "Additional circuit", "Type",
    "B1 s [m]", "Length [m]", "B-field [T]", "k1 [1/m²]",
    "Gradient [T/m]", "Field@35mm [T]", "k2 [1/m³]",
    "SextGrad [T/m²]", "SextField [T]", "βx [m]", "βy [m]",
    "Description", "B2 element name", "Centre horizontal separation [m]",
    "Centre vertical separation [m]", "Centre 3D separation [m]",
    "Distance to B2 trajectory [m]", "B1 survey X [m]", "B1 survey Y [m]",
    "B1 survey Z [m]", NEW_COMMENT,
]

#: Primary column -> workbook heading, for the element-level sheets.
ELEMENT_RENAMES = {
    "partner_name": "B2 element name",
    "sep_h": "Centre horizontal separation [m]",
    "sep_v": "Centre vertical separation [m]",
    "sep_3d": "Centre 3D separation [m]",
    "partner_trajectory_distance": "Distance to B2 trajectory [m]",
    "new_name": "New Name (scheme 3)",
    "name": "Old Name",
    "region": "Region",
    "circuit": "Circuit",
    "additional_circuit": "Additional circuit",
    "element_type": "Type",
    "s": "B1 s [m]",
    "length": "Length [m]",
    "bfield": "B-field [T]",
    "k1": "k1 [1/m²]",
    "qgrad": "Gradient [T/m]",
    "qfield": "Field@35mm [T]",
    "k2": "k2 [1/m³]",
    "sgrad": "SextGrad [T/m²]",
    "sfield": "SextField [T]",
    "betx": "βx [m]",
    "bety": "βy [m]",
    "description": "Description",
    "comment": NEW_COMMENT,
    "survey_X": "B1 survey X [m]",
    "survey_Y": "B1 survey Y [m]",
    "survey_Z": "B1 survey Z [m]",
    "angle": "Angle [rad]",
    "family": "Family",
}


def elements_flat_frame(magnets: pd.DataFrame) -> pd.DataFrame:
    return _finish(magnets.rename(columns=ELEMENT_RENAMES), ELEMENTS_FLAT_COLUMNS)


CIRCUITS_DIPOLES_COLUMNS = [
    "Circuit", "Arc Sector", "New Name", "Old Name", "Family", "Region",
    "s [m]", "Length [m]", "Angle [rad]", "B-field [T]", "βx [m]",
    "βy [m]", "Additional circuit", "Description", NEW_COMMENT,
]

CIRCUITS_QUADS_COLUMNS = [
    "Circuit", "Polarity", "Side", "New Name", "Old Name", "Family", "Region",
    "s [m]", "Length [m]", "k1 [1/m²]", "Gradient [T/m]",
    "Field@35mm [T]", "βx [m]", "βy [m]", "Additional circuit", "Description", NEW_COMMENT,
]

CIRCUITS_SEXTS_COLUMNS = [
    "Circuit", "Family Label", "New Name", "Old Name", "Family", "Region",
    "s [m]", "Length [m]", "k2 [1/m³]", "Sext Grad [T/m²]",
    "SextField [T]", "βx [m]", "βy [m]", "Additional circuit", "Description", NEW_COMMENT,
]

INDIV_POWERED_COLUMNS = [
    "Standalone circuit", "New Name", "Old Name", "Family", "Type", "Region",
    "s [m]", "Length [m]", "B-field [T]", "Gradient [T/m]", "Field@35mm [T]",
    "SextGrad [T/m²]", "SextField [T]", "βx [m]", "βy [m]",
    "B2 element", "Horizontal separation [m]", "Vertical separation [m]",
    "3D separation [m]", "Additional circuit", "Description", NEW_COMMENT,
]

_CIRCUIT_RENAMES = dict(ELEMENT_RENAMES)
_CIRCUIT_RENAMES.update(
    {
        "new_name": "New Name",
        "s": "s [m]",
        "sgrad": "Sext Grad [T/m²]",
        # Indiv_Powered uses the short spellings.
        "partner_name": "B2 element",
        "sep_h": "Horizontal separation [m]",
        "sep_v": "Vertical separation [m]",
        "sep_3d": "3D separation [m]",
    }
)


def _circuit_members(
    magnets: pd.DataFrame, element_type: str, pattern: str | None
) -> pd.DataFrame:
    frame = magnets[magnets["element_type"] == element_type]
    circuit = frame["circuit"].astype(str)
    if pattern is None:
        return frame[~circuit.str.startswith("STANDALONE")]
    return frame[circuit.str.contains(pattern, regex=True)]


def circuits_dipoles_frame(magnets: pd.DataFrame) -> pd.DataFrame:
    frame = _circuit_members(magnets, "RBend", None).rename(
        columns=_CIRCUIT_RENAMES
    )
    # The arc a circuit spans, read back from its own name.
    frame["Arc Sector"] = (
        frame["Circuit"].astype(str).str.replace("^CIRCUIT_", "ARC_", regex=True)
    )
    return _finish(frame, CIRCUITS_DIPOLES_COLUMNS)


def circuits_quads_frame(magnets: pd.DataFrame) -> pd.DataFrame:
    frame = _circuit_members(magnets, "Quadrupole", r"_q[fd]$").rename(
        columns=_CIRCUIT_RENAMES
    )
    circuit = frame["Circuit"].astype(str)
    frame["Polarity"] = np.where(
        circuit.str.endswith("_qf"), "Focusing", "Defocusing"
    )
    frame["Side"] = np.where(
        circuit.str.contains("_l_"), "Left half", "Right half"
    )
    return _finish(frame, CIRCUITS_QUADS_COLUMNS)


def circuits_sexts_frame(magnets: pd.DataFrame) -> pd.DataFrame:
    frame = _circuit_members(magnets, "Sextupole", None).rename(
        columns=_CIRCUIT_RENAMES
    )
    # The chromaticity family the circuit powers, from the circuit's suffix.
    frame["Family Label"] = (
        frame["Circuit"].astype(str).str.rsplit("_", n=1).str[-1].str.upper()
    )
    return _finish(frame, CIRCUITS_SEXTS_COLUMNS)


def indiv_powered_frame(magnets: pd.DataFrame) -> pd.DataFrame:
    standalone = magnets["circuit"].astype(str).str.startswith("STANDALONE")
    frame = magnets[standalone].rename(columns=_CIRCUIT_RENAMES)
    frame["Standalone circuit"] = frame["Circuit"]
    return _finish(frame, INDIV_POWERED_COLUMNS)


# ── Block sheets ─────────────────────────────────────────────────────────────

MULTIPOLE_SUMMARY_COLUMNS = [
    "Family", "Multipole Type", "Count", "k3L [1/m³]",
    "k4L [1/m⁴]", "Length [m]",
]

MULTIPOLE_ELEMENT_COLUMNS = [
    "New Name (scheme 3)", "Old Name", "Family", "Multipole Type", "Region",
    "s [m]", "Length [m]", "Circuit", "k3L [1/m³]", "k4L [1/m⁴]", "Comment",
]


def multipole_frames(multipoles: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    renames = {
        "new_name": "New Name (scheme 3)", "name": "Old Name",
        "family": "Family", "multipole_type": "Multipole Type",
        "region": "Region", "s": "s [m]", "length": "Length [m]",
        "k3l": "k3L [1/m³]", "k4l": "k4L [1/m⁴]", "comment": "Comment",
        "circuit": "Circuit",
    }
    elements = multipoles.rename(columns=renames)
    if len(multipoles):
        summary = (
            multipoles.groupby(["family", "multipole_type"], sort=False)
            .agg(
                **{
                    "Count": ("name", "count"),
                    "k3L [1/m³]": ("k3l", "mean"),
                    "k4L [1/m⁴]": ("k4l", "mean"),
                    "Length [m]": ("length", "mean"),
                }
            )
            .reset_index()
            .rename(columns={"family": "Family", "multipole_type": "Multipole Type"})
        )
    else:
        summary = pd.DataFrame(columns=MULTIPOLE_SUMMARY_COLUMNS)
    return (
        _finish(summary, MULTIPOLE_SUMMARY_COLUMNS),
        _finish(elements, MULTIPOLE_ELEMENT_COLUMNS),
    )


DEVICE_SUMMARY_COLUMNS = [
    "Scope", "Region", "BPMs", "Horizontal Correctors",
    "Vertical Correctors", "Total Devices",
]

DEVICE_ELEMENT_COLUMNS = [
    "New Name (scheme 3)", "Old Name", "Family", "Type", "Region", "s [m]",
    "Length [m]", "Cell", "Side", "Sector", "Associated Quadrupole",
    "Distance to Quad [m]", "Circuit", "k0L [rad]", "k0sL [rad]",
]


def device_frames(
    devices: pd.DataFrame, compact_region: Any
) -> tuple[pd.DataFrame, pd.DataFrame]:
    renames = {
        "new_name": "New Name (scheme 3)", "name": "Old Name",
        "family": "Family", "device_type": "Type", "region": "Region",
        "s": "s [m]", "length": "Length [m]", "cell": "Cell", "side": "Side",
        "sector": "Sector", "associated_quad": "Associated Quadrupole",
        "quad_distance": "Distance to Quad [m]", "k0l": "k0L [rad]",
        "circuit": "Circuit",
        "k0sl": "k0sL [rad]",
    }
    elements = devices.rename(columns=renames)

    def counts(frame: pd.DataFrame) -> dict[str, int]:
        totals = frame["device_type"].value_counts() if len(frame) else {}
        bpms = int(totals.get("BPM", 0))
        horizontal = int(totals.get("Horizontal Corrector", 0))
        vertical = int(totals.get("Vertical Corrector", 0))
        return {
            "BPMs": bpms,
            "Horizontal Correctors": horizontal,
            "Vertical Correctors": vertical,
            "Total Devices": bpms + horizontal + vertical,
        }

    rows = [{"Scope": "Full ring", "Region": "ALL", **counts(devices)}]
    if len(devices):
        grouped = devices.assign(
            _compact=devices["region"].map(compact_region)
        ).groupby("_compact", sort=True)
        for region, members in grouped:
            rows.append({"Scope": "Region", "Region": region, **counts(members)})

    return (
        _finish(pd.DataFrame(rows), DEVICE_SUMMARY_COLUMNS),
        _finish(elements, DEVICE_ELEMENT_COLUMNS),
    )


CIRCUIT_OVERVIEW_COLUMNS = [
    "Circuit kind", "Circuit", "Families", "Element types", "Regions",
    "Elements", "First element", "Last element", "s start [m]", "s end [m]",
    "Horizontal sep. min [m]", "Horizontal sep. max [m]",
    "Vertical sep. min [m]", "Vertical sep. max [m]",
    "3D sep. min [m]", "3D sep. max [m]",
]


def _separation_range(members: pd.DataFrame) -> dict[str, Any]:
    """Min and max inter-beam separation across a circuit's members.

    Empty when no partner beam was matched, which keeps the columns present
    without inventing a range.
    """
    out: dict[str, Any] = {}
    for column, label in (
        ("sep_h", "Horizontal sep."),
        ("sep_v", "Vertical sep."),
        ("sep_3d", "3D sep."),
    ):
        values = (
            pd.to_numeric(members[column], errors="coerce").dropna()
            if column in members.columns
            else pd.Series(dtype=float)
        )
        out[f"{label} min [m]"] = float(values.min()) if len(values) else ""
        out[f"{label} max [m]"] = float(values.max()) if len(values) else ""
    return out


#: The order the categories appear in, rather than alphabetical: the additional
#: circuits are trims carried on top of the main ones, so they read last.
CIRCUIT_KIND_ORDER = ("shared", "standalone", "additional")


def circuit_overview_frame(
    magnets: pd.DataFrame,
    standalone_prefix: str,
    multipoles: pd.DataFrame | None = None,
    devices: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """One row per circuit: shared, then standalone, then the additional trims.

    The inter-beam separation ranges are present and empty when no partner beam
    was matched, so a beam-2 build fills them without the sheet changing shape.
    """
    # The octupoles, decapoles and correctors are listed in their own tables,
    # but each has a circuit, so they are counted here too.
    others = []
    if multipoles is not None and len(multipoles):
        others.append(
            multipoles.rename(columns={"multipole_type": "element_type"})
        )
    if devices is not None and len(devices):
        powered = devices[devices["circuit"].fillna("").astype(str) != ""]
        others.append(powered.rename(columns={"device_type": "element_type"}))
    everything = (
        pd.concat([magnets, *others], ignore_index=True) if others else magnets
    )

    rows = []
    for circuit, members in everything.groupby("circuit", sort=True):
        ordered = members.sort_values("s")
        rows.append(
            {
                "Circuit kind": (
                    "standalone"
                    if str(circuit).startswith(standalone_prefix)
                    else "shared"
                ),
                "Circuit": circuit,
                "Families": ", ".join(sorted({str(f) for f in ordered["family"]})),
                "Element types": ", ".join(
                    sorted({str(t) for t in ordered["element_type"]})
                ),
                "Regions": ", ".join(sorted({str(r) for r in ordered["region"]})),
                "Elements": len(ordered),
                "First element": ordered.iloc[0]["name"],
                "Last element": ordered.iloc[-1]["name"],
                "s start [m]": float(ordered.iloc[0]["s"]),
                "s end [m]": float(ordered.iloc[-1]["s"]),
                **_separation_range(ordered),
            }
        )
    # A second grouping over the same magnets: a trim spans its own members,
    # which is not the main circuit's set once magnets are excluded from it --
    # the arc tapering circuits are short by the RF dipoles, for instance.
    if "additional_circuit" in magnets.columns:
        carried = magnets[magnets["additional_circuit"].fillna("").astype(str) != ""]
        for circuit, members in carried.groupby("additional_circuit", sort=True):
            ordered = members.sort_values("s")
            rows.append(
                {
                    "Circuit kind": "additional",
                    "Circuit": circuit,
                    "Families": ", ".join(sorted({str(f) for f in ordered["family"]})),
                    "Element types": ", ".join(
                        sorted({str(t) for t in ordered["element_type"]})
                    ),
                    "Regions": ", ".join(sorted({str(r) for r in ordered["region"]})),
                    "Elements": len(ordered),
                    "First element": ordered.iloc[0]["name"],
                    "Last element": ordered.iloc[-1]["name"],
                    "s start [m]": float(ordered.iloc[0]["s"]),
                    "s end [m]": float(ordered.iloc[-1]["s"]),
                    **_separation_range(ordered),
                }
            )

    frame = pd.DataFrame(rows)
    if len(frame):
        rank = {kind: i for i, kind in enumerate(CIRCUIT_KIND_ORDER)}
        frame = (
            frame.assign(
                _rank=frame["Circuit kind"].map(rank).fillna(len(rank)).astype(int)
            )
            .sort_values(["_rank", "Circuit"])
            .drop(columns="_rank")
            .reset_index(drop=True)
        )
    return _finish(frame, CIRCUIT_OVERVIEW_COLUMNS)
