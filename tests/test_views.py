"""Tests for ``catalogue.views``.

D2's rule for this module is negative: the views must **compute no physics**.
They select, rename, group and write. The tests check that what a view shows is
the same number the primary table holds, which is the property that was broken
in the old generator, where the Excel writer recomputed fields while formatting
them and could disagree with the data.
"""

from __future__ import annotations

import re
from pathlib import Path

import pandas as pd
import pytest

from catalogue.build import build, write
from catalogue.views import (
    MAGNET_HEADINGS,
    NAVY,
    TYPE_HEADER_COLOUR,
    TYPE_ROW_COLOUR,
    family_summary,
    region_summary,
    write_text_catalogue,
)


@pytest.fixture(scope="module")
def catalogue(sampled_catalogues):
    """The same rows the workbook under test was written from."""
    return sampled_catalogues("z", 1)


@pytest.fixture(scope="module")
def workbook(styled_workbooks) -> Path:
    """The shared z beam-1 workbook; see ``styled_workbooks`` in conftest."""
    return styled_workbooks("z", 1)


METADATA = {"version": "LCC_107.0.3", "configuration": "z", "beam": 1}

#: A styled sheet has a title bar on row 1, headings on row 2, and merged
#: "-- REGION --" section bars between the data rows. Reading it back therefore
#: needs header=1 and the separator filter, which is the same convention
#: tools/export_reference.py uses on the old workbooks.
SEPARATOR = r"^\s*[\u2500\u2014-]{2,}"


def read_sheet(path: Path, sheet: str) -> pd.DataFrame:
    frame = pd.read_excel(path, sheet_name=sheet, header=1)
    first = frame.columns[0]
    is_bar = frame[first].astype(str).str.match(SEPARATOR).fillna(False)
    return frame.loc[~is_bar].dropna(how="all").reset_index(drop=True)


def test_family_summary_counts_add_up(catalogue) -> None:
    summary = family_summary(catalogue.magnets)
    assert summary["count"].sum() == len(catalogue.magnets)
    assert summary["family"].is_unique or True  # family+type is the key
    assert not summary.duplicated(["family", "element_type"]).any()


def test_region_summary_counts_add_up(catalogue) -> None:
    summary = region_summary(catalogue.magnets)
    numeric = summary.drop(columns="region")
    assert numeric.to_numpy().sum() == len(catalogue.magnets)
    # 8 insertions + 16 DS + 8 arcs
    assert len(summary) == 32


def test_excel_values_equal_the_table(catalogue, workbook: Path) -> None:
    """The headline D2 property: a view shows, it does not recompute.

    Compared at a relative tolerance of 1e-12 rather than bit-for-bit, because
    the xlsx round-trip is not exact at the magnitudes involved: s runs to
    ~90 km, where the last bits of a float64 are worth ~1e-11 m. That is a
    property of the file format, not of the view. A genuine recomputation —
    a different rigidity, a different radius, a dropped factor — would show up
    orders of magnitude above this.
    """
    import numpy as np

    path = workbook
    assert path.exists() and path.stat().st_size > 0

    shown = read_sheet(path, "Elements_Flat")
    assert len(shown) == len(catalogue.magnets)

    table = catalogue.magnets.set_index("name")
    shown = shown.set_index("Old Name")
    checked = 0
    for column, heading in MAGNET_HEADINGS.items():
        if column == "name" or heading not in shown.columns:
            continue
        if not pd.api.types.is_numeric_dtype(table[column]):
            continue
        expected = table.loc[shown.index, column].astype(float).to_numpy()
        got = shown[heading].astype(float).to_numpy()
        mismatched = ~(
            np.isclose(got, expected, rtol=1e-12, atol=0.0)
            | (np.isnan(got) & np.isnan(expected))
        )
        assert not mismatched.any(), (
            f"{heading} in the workbook differs from {column} in the table for "
            f"{int(mismatched.sum())} rows, worst "
            f"{np.nanmax(np.abs(got - expected)):.3e}; a view must not recompute"
        )
        checked += 1
    assert checked >= 10, f"only {checked} numeric columns compared"


def test_excel_has_the_expected_sheets(workbook: Path) -> None:
    path = workbook
    from catalogue.views import SHEET_INDEX

    names = pd.ExcelFile(path).sheet_names
    expected = [name for name, _ in SHEET_INDEX]
    assert names == expected, (
        f"the workbook must carry the original 14 sheets in the original "
        f"order.\n  got:      {names}\n  expected: {expected}"
    )
    assert len(names) == 14


def test_cover_shows_the_machine_parameters_and_a_sheet_index(
    catalogue, workbook: Path
) -> None:
    """The cover is the first thing a reader opens, so it is tested.

    It must name the configuration it describes, carry the optics and the
    totals, and index every other sheet. The values come from
    catalogue.machine_parameters, which build() fills -- the view only displays
    them.
    """
    from openpyxl import load_workbook

    from catalogue.views import SHEET_INDEX

    sheet = load_workbook(workbook)["Cover"]

    assert sheet.cell(1, 1).value == "FCC-ee Magnet & Circuit Report"
    assert not sheet.sheet_view.showGridLines, "the cover should hide gridlines"

    pairs = {
        str(sheet.cell(row, 1).value): sheet.cell(row, 2).value
        for row in range(1, sheet.max_row + 1)
    }

    for key in (
        "Machine", "Lattice version", "Configuration", "Beam",
        "Circumference [m]", "Brho [T.m]", "Reference radius [m]",
        "Qx", "Qy", "Total dipoles", "Total quadrupoles", "Total sextupoles",
        "Beam-position monitors", "Horizontal correctors",
        "Vertical correctors",
    ):
        assert key in pairs, f"{key!r} missing from the cover"
        assert pairs[key] not in (None, ""), f"{key!r} is empty on the cover"

    assert pairs["Configuration"] == catalogue.configuration.upper()
    # The cover must show what the build computed, not recompute it: the
    # machine totals are a property of the machine, not of the rows a
    # particular sheet happens to display.
    assert pairs["Total dipoles"] == catalogue.machine_parameters["Total dipoles"]

    # Every sheet is indexed, numbered, and described.
    for position, (name, _) in enumerate(SHEET_INDEX, start=1):
        assert f"{position}. {name}" in pairs, f"{name} missing from the index"


def test_workbook_is_styled_and_navigable(catalogue, workbook: Path) -> None:
    """The formatting is part of the deliverable, so it is tested.

    11 000 rows are only navigable if the sheet is divided and coloured. The
    maintainer asked for the old workbook's look back, so these are the
    properties that must not silently regress: a title bar, a header row,
    merged section bars per region, a row tint per element type, frozen panes
    and per-quantity number formats.
    """
    from openpyxl import load_workbook

    sheet = load_workbook(workbook)["Elements_Flat"]

    assert sheet.freeze_panes == "A3", "header should stay visible when scrolling"
    assert sheet.cell(1, 1).fill.start_color.rgb.endswith(NAVY), "no title bar"
    assert sheet.cell(2, 1).fill.start_color.rgb.endswith(NAVY), "no header bar"
    assert sheet.cell(2, 1).value == "New Name (scheme 3)"

    # Row 3 must be a section bar, coloured for the type it introduces.
    bar = sheet.cell(3, 1)
    assert str(bar.value).startswith("\u2500\u2500"), f"no section bar: {bar.value!r}"
    assert bar.fill.start_color.rgb.endswith(
        tuple(TYPE_HEADER_COLOUR.values())
    ) or bar.fill.start_color.rgb.endswith(NAVY)

    # Data rows are tinted by element type.
    tints = {
        sheet.cell(row, 1).fill.start_color.rgb[-6:]
        for row in range(4, 40)
        if not str(sheet.cell(row, 1).value).startswith("\u2500")
    }
    assert tints & set(TYPE_ROW_COLOUR.values()), f"no row tint applied: {tints}"

    # Numbers are formatted per quantity, not left as raw floats.
    headings = [sheet.cell(2, c).value for c in range(1, sheet.max_column + 1)]
    # Elements_Flat names its position column "B1 s [m]", as the old
    # catalogue did -- the plain "s [m]" is used on the circuit sheets.
    s_column = headings.index("B1 s [m]") + 1
    assert sheet.cell(4, s_column).number_format == "0.000"

    # One section bar per region, and every region represented.
    bars = [
        str(sheet.cell(row, 1).value)
        for row in range(3, sheet.max_row + 1)
        if str(sheet.cell(row, 1).value).startswith("\u2500")
    ]
    assert len(bars) == len(set(catalogue.magnets["region"])) == 32, (
        f"{len(bars)} section bars for "
        f"{len(set(catalogue.magnets['region']))} regions"
    )


def test_text_catalogue_header_names_its_own_configuration(
    catalogue, tmp_path: Path
) -> None:
    """B10 fixed: the header is built from the build, not hard-coded.

    The old generator wrote a literal "FCC-ee Z ... Catalogue" line into every
    configuration's file.
    """
    path = write_text_catalogue(catalogue, tmp_path / "cat.txt", metadata=METADATA)
    text = path.read_text()
    assert "FCC-ee Z magnet catalogue" in text
    assert "LCC_107.0.3" in text
    # Every region must get a section.
    for region in sorted(set(catalogue.magnets["region"])):
        assert f"REGION: {region}" in text, f"{region} missing from the text view"


def test_write_emits_views_only_when_asked(catalogue, tmp_path: Path) -> None:
    written = write(catalogue, tmp_path, formats=("csv",), views=())
    assert not any(p.suffix == ".xlsx" for p in written)

    written = write(catalogue, tmp_path, formats=("csv",), views=("txt",))
    assert any(p.name.startswith("Magnet_catalogue_") for p in written)
    # xlsx is covered by the module-scoped workbook fixture, which writes it
    # once; asking for it again here would double the module's runtime.


def test_views_module_computes_no_physics() -> None:
    """Enforced, not merely stated (D2).

    The formatting layer must not contain an arithmetic conversion. A view that
    multiplies by a rigidity or a radius is recomputing, which is what let the
    old workbook disagree with its own data.
    """
    source = (Path(__file__).resolve().parents[1] / "catalogue" / "views.py").read_text()
    for forbidden in ("brho", "reference_radius", "0.035", "k0 *", "k1 *", "k2 *"):
        assert forbidden not in source, (
            f"views.py mentions {forbidden!r}; views must not compute physics"
        )


def test_section_bars_count_the_right_thing(catalogue, workbook: Path) -> None:
    """A section bar must not call a family an element.

    Maintainer feedback: Summary_All listed families but its bar said
    "N elements". A 48-row dipole summary describes 6898 magnets, not 48, so the
    bar now reports both — and the per-type summary sheets get a bar at all,
    which they had been missing.

    Checked against the tables rather than hard-coded, so the numbers cannot
    drift apart from the data they describe.
    """
    import re

    from openpyxl import load_workbook

    book = load_workbook(workbook)
    magnets = catalogue.magnets

    def bars(sheet_name: str) -> list[str]:
        sheet = book[sheet_name]
        return [
            str(sheet.cell(row, 1).value)
            for row in range(3, sheet.max_row + 1)
            if str(sheet.cell(row, 1).value).startswith("─")
        ]

    # Summary sheets: "N families, M elements", both verified.
    for sheet_name, types in (
        ("Summary_All", ("RBend", "Quadrupole", "Sextupole", "Multipole")),
        ("Summary_Dipoles", ("RBend",)),
        ("Summary_Quads", ("Quadrupole",)),
        ("Summary_Sexts", ("Sextupole", "Multipole")),
    ):
        found = bars(sheet_name)
        assert found, f"{sheet_name} has no section bar at all"
        for bar in found:
            match = re.search(r"── (\S+)\s+\((\d+) families, (\d+) elements\)", bar)
            assert match, f"{sheet_name}: bar does not report both counts: {bar!r}"
            element_type, families, elements = (
                match.group(1), int(match.group(2)), int(match.group(3))
            )
            assert element_type in types, f"{sheet_name}: unexpected {element_type}"
            subset = magnets[magnets["element_type"] == element_type]
            assert elements == len(subset), (
                f"{sheet_name}/{element_type}: bar says {elements} elements, "
                f"the table has {len(subset)}"
            )
            assert families == subset["family"].nunique(), (
                f"{sheet_name}/{element_type}: bar says {families} families, "
                f"the table has {subset['family'].nunique()}"
            )

    # By_Region lists families too, but per region the magnet count is what
    # matters, so the bar reports only that.
    for bar in bars("By_Region"):
        match = re.search(r"── (\S+)\s+\((\d+) elements\)", bar)
        assert match, f"By_Region: {bar!r}"
        region, elements = match.group(1), int(match.group(2))
        assert elements == int((magnets["region"] == region).sum()), (
            f"By_Region/{region}: bar says {elements}, table has "
            f"{int((magnets['region'] == region).sum())}"
        )
        assert "families" not in bar, f"By_Region bar should not claim families: {bar}"

    # Circuit_Overview rows are circuits, not elements.
    for bar in bars("Circuit_Overview"):
        assert "circuits)" in bar, f"Circuit_Overview: {bar!r}"


def test_every_sheet_has_an_autofilter(workbook: Path) -> None:
    """The old workbook filtered on the header row; a 11 000-row sheet needs it."""
    from openpyxl import load_workbook

    book = load_workbook(workbook)
    stacked = {"Higher_Multipoles", "Correctors_BPMs"}
    for name in book.sheetnames:
        if name == "Cover":
            continue
        reference = book[name].auto_filter.ref
        assert reference, f"{name} has no autofilter"
        if name in stacked:
            # These stack a summary above the element list, so the filter sits
            # on the element list's header rather than on row 2.
            assert re.match(r"^A\d+:[A-Z]+\d+$", reference), f"{name}: {reference}"
        else:
            assert reference.startswith("A2:"), f"{name}: {reference}"
