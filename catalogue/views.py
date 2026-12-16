"""Excel and text catalogues, built as views over the primary tables.

CSV and TFS are the primary outputs. The Excel workbook and the
text catalogues are *views* generated from those tables, and **this module
computes no physics**. It groups, sorts, renames columns and writes files. If a
number is needed that is not already in a table, the fix is to add it to the
table, not to compute it here.

That is the rule the old generator broke: its ~700-line Excel writer recomputed
fields and gradients while formatting them, so the workbook and the text files
could disagree with each other and with the data. Consumers should read the
CSV/TFS tables; the workbook exists for people, not for code.

Column titles use the old generator's wording, so a reader moving from the old
workbook recognises the sheets.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence

import pandas as pd
from openpyxl.utils import get_column_letter

from catalogue.workbook_columns import rename_for_beam

#: Primary column -> the heading a human-readable view shows.
#: Only presentation; the underlying names never change.
MAGNET_HEADINGS: dict[str, str] = {
    "new_name": "New Name (scheme 3)",
    "name": "Old Name",
    "family": "Family",
    "region": "Region",
    "circuit": "Circuit",
    "element_type": "Type",
    "s": "s [m]",
    "length": "Length [m]",
    "angle": "Angle [rad]",
    "k0": "k0 [1/m]",
    "bfield": "B-field [T]",
    "k1": "k1 [1/m²]",
    "qgrad": "Gradient [T/m]",
    "qfield": "Field@35mm [T]",
    "k2": "k2 [1/m³]",
    "sgrad": "SextGrad [T/m²]",
    "sfield": "SextField [T]",
    "betx": "βx [m]",
    "bety": "βy [m]",
    "survey_X": "B1 survey X [m]",
    "survey_Y": "B1 survey Y [m]",
    "survey_Z": "B1 survey Z [m]",
    "description": "Description",
    "comment": "Comment",
}

DEVICE_HEADINGS: dict[str, str] = {
    "new_name": "New Name (scheme 3)",
    "name": "Old Name",
    "family": "Family",
    "device_type": "Type",
    "region": "Region",
    "s": "s [m]",
    "cell": "Cell",
    "side": "Side",
    "sector": "Sector",
    "associated_quad": "Associated quadrupole",
    "quad_distance": "Distance to quad [m]",
    "cell_attribution": "Cell attribution",
    "comment": "Comment",
}

MULTIPOLE_HEADINGS: dict[str, str] = {
    "new_name": "New Name (scheme 3)",
    "name": "Old Name",
    "family": "Family",
    "multipole_type": "Multipole Type",
    "region": "Region",
    "s": "s [m]",
    "k3l": "k3L [1/m³]",
    "k4l": "k4L [1/m⁴]",
}

CIRCUIT_HEADINGS: dict[str, str] = {
    "circuit": "Circuit",
    "kind": "Kind",
    "n_members": "Magnets",
    "length_total": "Total length [m]",
    "angle_total": "Total angle [rad]",
    "bfield_mean": "Mean B-field [T]",
    "bfield_median": "Median B-field [T]",
}


# ─────────────────────────────────────────────────────────────────────────────
# Presentation only: colours, number formats, column widths.
#
# This is the workbook's visual language, carried over from the old generator so
# a reader recognises the sheets: a navy title bar, a navy header row, merged
# section bars per region or circuit, and a row tint per element type. None of
# it is FCC knowledge -- the keys are Xsuite element types and device kinds --
# and none of it touches a number's value, only how it is displayed.
# ─────────────────────────────────────────────────────────────────────────────

NAVY = "1A1A5E"
BLUE = "2E86C1"
GREEN = "1E8449"
GOLD = "B7950B"
RED = "C0392B"
PURPLE = "6C3483"
LIGHT_GREY = "F2F3F4"

#: Element or device type -> section-bar colour.
TYPE_HEADER_COLOUR = {
    "Quadrupole": BLUE, "RBend": GREEN, "Sextupole": GOLD, "Multipole": PURPLE,
    "BPM": BLUE, "Horizontal Corrector": RED, "Vertical Corrector": PURPLE,
}

#: Element or device type -> row tint.
TYPE_ROW_COLOUR = {
    "Quadrupole": "D4E6F1", "RBend": "D5F5E3", "Sextupole": "FEF9E7",
    "Multipole": "F5EEF8", "BPM": "D6EAF8",
    "Horizontal Corrector": "FADBD8", "Vertical Corrector": "F5EEF8",
}

#: Heading -> Excel number format. Chosen per quantity so a field in tesla and
#: a position in metres are both readable at a glance.
NUMBER_FORMATS = {
    "s [m]": "0.000",
    "Length [m]": "0.0000",
    "Angle [rad]": "0.00000000",
    "k0 [1/m]": "0.00000000",
    "B-field [T]": "0.000000",
    "k1 [1/m\u00b2]": "0.000000",
    "Gradient [T/m]": "0.0000",
    "Field@35mm [T]": "0.0000",
    "k2 [1/m\u00b3]": "0.000000",
    "SextGrad [T/m\u00b2]": "0.0000",
    "SextField [T]": "0.0000",
    "\u03b2x [m]": "0.00",
    "\u03b2y [m]": "0.00",
    "B1 survey X [m]": "0.000",
    "B1 survey Y [m]": "0.000",
    "B1 survey Z [m]": "0.000",
    "Distance to quad [m]": "0.000",
    "k3L [1/m\u00b3]": "0.000000",
    "k4L [1/m\u2074]": "0.000000",
    "Total length [m]": "0.000",
    "Total angle [rad]": "0.00000000",
    "Mean B-field [T]": "0.000000",
    "Median B-field [T]": "0.000000",
    # Added when the exact old column names landed: the rename left these
    # without a format, so they displayed as "General". A test now checks that
    # every numeric heading has one.
    "B1 s [m]": "0.000",
    "s start [m]": "0.000",
    "s end [m]": "0.000",
    "Count": "0",
    "Count (#)": "0",
    "Elements": "0",
    "Sext Grad [T/m\u00b2]": "0.0000",
    "Sext Field [T]": "0.0000",
    "\u03b2x mean [m]": "0.00",
    "\u03b2y mean [m]": "0.00",
    "Distance to Quad [m]": "0.000",
    "k0L [rad]": "0.00000000",
    "k0sL [rad]": "0.00000000",
    # Beam-2 geometry: empty for a beam-1 build, formatted for when it is not.
    "B2 element name": "General",
    "B2 element": "General",
    "Centre horizontal separation [m]": "0.000",
    "Centre vertical separation [m]": "0.000",
    "Centre 3D separation [m]": "0.000",
    "Distance to B2 trajectory [m]": "0.000",
    "Horizontal separation [m]": "0.000",
    "Vertical separation [m]": "0.000",
    "3D separation [m]": "0.000",
    "Horizontal sep. min [m]": "0.000",
    "Horizontal sep. max [m]": "0.000",
    "Vertical sep. min [m]": "0.000",
    "Vertical sep. max [m]": "0.000",
    "3D sep. min [m]": "0.000",
    "3D sep. max [m]": "0.000",
}

#: Headings that need more room than the default.
COLUMN_WIDTHS = {
    "New Name (scheme 3)": 22, "Old Name": 20, "Family": 14, "Region": 10,
    "Circuit": 26, "Type": 20, "Description": 52, "Comment": 52,
    "Associated quadrupole": 22, "Cell attribution": 34, "Circuit": 26,
}
DEFAULT_WIDTH = 13


def _styles():
    """Build the openpyxl style objects. Imported lazily: a CSV-only build
    should not need openpyxl at all."""
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    thin = Side(style="thin", color="CCCCCC")
    return {
        "border": Border(left=thin, right=thin, top=thin, bottom=thin),
        "header_font": Font(name="Arial", bold=True, color="FFFFFF", size=9),
        "title_font": Font(name="Arial", bold=True, color="FFFFFF", size=12),
        "cell_font": Font(name="Arial", size=8),
        "centre": Alignment(horizontal="center", vertical="center", wrap_text=True),
        "left": Alignment(horizontal="left", vertical="center"),
        "fill": lambda colour: PatternFill("solid", start_color=colour, fgColor=colour),
    }


#: How a section bar counts what follows it.
#:
#: A sheet's rows are not always elements, and saying "elements" when a row is a
#: family is simply wrong -- a 50-row dipole summary describes 6898 magnets, not
#: 50. So the count mode is explicit per sheet:
#:
#: ``rows``      one row is one thing: "(N elements)"
#: ``families``  one row is a family: "(N families, M elements)", M from `count`
#: ``sum``       one row is a family, but only the total matters: "(M elements)"
SECTION_COUNT_MODES = ("rows", "families", "sum")


#: Candidate names for the column holding a per-row element count, in the order
#: the sheets use them. The exact-column work renamed "count" to "Count (#)",
#: which silently turned a family count back into a row count until this looked
#: for all of them.
COUNT_COLUMNS = ("Count (#)", "Count", "count")


def _section_label(
    group: Any, members: pd.DataFrame, mode: str, noun: str
) -> str:
    rows = len(members)
    column = next((c for c in COUNT_COLUMNS if c in members.columns), None)
    total = int(members[column].sum()) if column else rows
    if mode in ("families", "sum") and column is None:
        raise ValueError(
            f"section_count={mode!r} needs one of {COUNT_COLUMNS} in the "
            f"frame, found {list(members.columns)[:6]}"
        )
    if mode == "families":
        counted = f"{rows} families, {total} {noun}"
    elif mode == "sum":
        counted = f"{total} {noun}"
    else:
        counted = f"{rows} {noun}"
    return f"\u2500\u2500 {group}  ({counted}) \u2500\u2500"


def _write_sheet(
    worksheet,
    frame: pd.DataFrame,
    *,
    title: str,
    group_by: str | None = None,
    type_column: str | None = None,
    section_count: str = "rows",
    section_noun: str = "elements",
) -> None:
    """Write one styled sheet: title bar, header row, optional section bars.

    The layout matches the old workbook, so ``tools/export_reference.py`` reads
    it with ``header=1`` and the same separator-row filter.
    """
    assert section_count in SECTION_COUNT_MODES, section_count
    style = _styles()
    n_columns = max(len(frame.columns), 1)

    worksheet.merge_cells(
        start_row=1, start_column=1, end_row=1, end_column=n_columns
    )
    title_cell = worksheet.cell(row=1, column=1, value=title)
    title_cell.font = style["title_font"]
    title_cell.fill = style["fill"](NAVY)
    title_cell.alignment = style["centre"]
    worksheet.row_dimensions[1].height = 30

    for column, heading in enumerate(frame.columns, start=1):
        cell = worksheet.cell(row=2, column=column, value=str(heading))
        cell.font = style["header_font"]
        cell.fill = style["fill"](NAVY)
        cell.alignment = style["centre"]
        cell.border = style["border"]
    worksheet.row_dimensions[2].height = 28

    def write_data_row(row_index: int, record) -> None:
        tint = None
        if type_column and type_column in frame.columns:
            tint = TYPE_ROW_COLOUR.get(str(record[type_column]))
        for column, heading in enumerate(frame.columns, start=1):
            value = record[heading]
            if isinstance(value, float) and pd.isna(value):
                value = None
            cell = worksheet.cell(row=row_index, column=column, value=value)
            cell.font = style["cell_font"]
            cell.border = style["border"]
            cell.alignment = style["left"]
            if tint:
                cell.fill = style["fill"](tint)
            if heading in NUMBER_FORMATS:
                cell.number_format = NUMBER_FORMATS[heading]

    row_index = 3
    if group_by and group_by in frame.columns:
        # Grouped by CONTIGUOUS RUNS, not by value. An insertion that spans the
        # start of the ring -- IP1 does -- has magnets at both ends of an
        # s-ordered table, and grouping by value pulled the ones after the last
        # DS up into the block at the top, 88 km out of place.
        keys = frame[group_by].astype(str)
        runs = (keys != keys.shift()).cumsum()
        for _, members in frame.groupby(runs, sort=True):
            group = members.iloc[0][group_by]
            colour = NAVY
            if type_column and type_column in members.columns:
                colour = TYPE_HEADER_COLOUR.get(
                    str(members.iloc[0][type_column]), NAVY
                )
            worksheet.merge_cells(
                start_row=row_index, start_column=1,
                end_row=row_index, end_column=n_columns,
            )
            bar = worksheet.cell(
                row=row_index, column=1,
                value=_section_label(group, members, section_count, section_noun),
            )
            bar.font = style["header_font"]
            bar.fill = style["fill"](colour)
            bar.alignment = style["left"]
            bar.border = style["border"]
            worksheet.row_dimensions[row_index].height = 16
            row_index += 1
            for _, record in members.iterrows():
                write_data_row(row_index, record)
                row_index += 1
            # Blank row between sections, as the old workbook had.
            row_index += 1
    else:
        for _, record in frame.iterrows():
            write_data_row(row_index, record)
            row_index += 1

    for column, heading in enumerate(frame.columns, start=1):
        worksheet.column_dimensions[get_column_letter(column)].width = (
            COLUMN_WIDTHS.get(str(heading), DEFAULT_WIDTH)
        )
    worksheet.freeze_panes = "A3"
    if len(frame.columns):
        last = get_column_letter(len(frame.columns))
        worksheet.auto_filter.ref = f"A2:{last}2"
    worksheet.sheet_view.showGridLines = False


def _present(frame: pd.DataFrame, headings: dict[str, str]) -> pd.DataFrame:
    """Select and rename the columns a view shows, in the view's order."""
    columns = [c for c in headings if c in frame.columns]
    return frame[columns].rename(columns=headings)


def family_summary(magnets: pd.DataFrame) -> pd.DataFrame:
    """One row per family: counts and the main field component.

    Aggregation only, and only the main field component. A min/max spread per
    family is a possible future addition; nothing here blocks it.
    """
    grouped = magnets.groupby(["family", "element_type"], sort=False, dropna=False)
    summary = grouped.agg(
        count=("name", "count"),
        length=("length", "mean"),
        angle=("angle", "mean"),
        bfield=("bfield", "mean"),
        k1=("k1", "mean"),
        qgrad=("qgrad", "mean"),
        k2=("k2", "mean"),
        sgrad=("sgrad", "mean"),
        betx=("betx", "mean"),
        bety=("bety", "mean"),
        naming_code=("new_name", lambda values: str(values.iloc[0]).split(".")[0]),
        description=("description", "first"),
    ).reset_index()

    order = {"RBend": 0, "Multipole": 1, "Quadrupole": 2, "Sextupole": 3}
    summary["_order"] = summary["element_type"].map(order).fillna(9)
    summary = summary.sort_values(
        ["_order", "count"], ascending=[True, False]
    ).drop(columns="_order")
    return summary.reset_index(drop=True)


def region_summary(magnets: pd.DataFrame) -> pd.DataFrame:
    """Counts per region and element type, in ring order."""
    first_s = magnets.groupby("region")["s"].min()
    summary = (
        magnets.groupby(["region", "element_type"], dropna=False)
        .size()
        .unstack(fill_value=0)
        .reset_index()
    )
    summary["_s"] = summary["region"].map(first_s)
    summary = summary.sort_values("_s").drop(columns="_s")
    return summary.reset_index(drop=True)


#: The 14 sheets, in the order and with the names the original workbook used,
#: and the one-line description each gets on the cover's sheet index. Keeping
#: the names means a reader's habits and any saved references still work.
SHEET_INDEX: list[tuple[str, str]] = [
    ("Cover", "Machine parameters and sheet index"),
    ("Summary_All", "All magnet families - counts, fields, gradients, naming code, circuit"),
    ("Summary_Dipoles", "Dipole families - full info incl. circuits, regions, fields"),
    ("Summary_Quads", "Quadrupole families - full info incl. circuits, regions, gradients"),
    ("Summary_Sexts", "Sextupole and multipole families - full info incl. circuits, regions"),
    ("By_Region", "Family summary per region, with mean beta functions"),
    ("Elements_Flat", "Every magnet: new name, old name, circuit, fields, beta functions"),
    ("Circuits_Dipoles", "Main dipole circuits (DS + ARC + DS) for power converter engineers"),
    ("Circuits_Quads", "QF/QD circuits, split into two consecutive arc+DS halves"),
    ("Circuits_Sexts", "One SF1/SF2/SD1/SD2 circuit per arc"),
    ("Indiv_Powered", "Individually powered magnets, not in a main arc circuit"),
    ("Higher_Multipoles", "Thin octupoles and decapoles"),
    ("Correctors_BPMs", "Correctors and BPMs with their cell attribution"),
    ("Circuit_Overview", "One row per circuit, with totals and field spread"),
]


def _write_cover(worksheet, catalogue: Any, metadata: dict[str, Any]) -> None:
    """The cover: a title, a one-line banner, machine parameters, sheet index.

    Values come from ``catalogue.machine_parameters``, which ``build`` fills.
    Nothing is computed here.
    """
    style = _styles()
    worksheet.sheet_view.showGridLines = False

    worksheet.merge_cells("A1:F1")
    title = worksheet.cell(row=1, column=1, value="FCC-ee Magnet & Circuit Report")
    title.font = style["title_font"]
    title.fill = style["fill"](NAVY)
    title.alignment = style["centre"]
    worksheet.row_dimensions[1].height = 40

    parameters = catalogue.machine_parameters
    worksheet.merge_cells("A2:F2")
    banner = worksheet.cell(
        row=2,
        column=1,
        value=(
            f"Lattice: {parameters.get('Lattice version', '')}  |  "
            f"Configuration: {parameters.get('Configuration', '')}  |  "
            f"Beam: {parameters.get('Beam', '')}  |  "
            f"Brho = {parameters.get('Brho [T.m]', '')} T.m  |  "
            f"Ref. radius = {parameters.get('Reference radius [m]', '')} m"
        ),
    )
    banner.font = style["header_font"]
    banner.fill = style["fill"](BLUE)
    banner.alignment = style["centre"]
    worksheet.row_dimensions[2].height = 18

    def section(row: int, text: str) -> int:
        cell = worksheet.cell(row=row, column=1, value=text)
        cell.font = __import__("openpyxl").styles.Font(
            name="Arial", bold=True, size=10
        )
        worksheet.row_dimensions[row].height = 16
        return row + 1

    def pair(row: int, key: Any, value: Any, key_colour: str | None = None) -> int:
        key_cell = worksheet.cell(row=row, column=1, value=str(key))
        key_cell.font = __import__("openpyxl").styles.Font(
            name="Arial", size=8, bold=True,
            color=key_colour or "000000",
        )
        key_cell.fill = style["fill"](LIGHT_GREY)
        key_cell.border = style["border"]
        value_cell = worksheet.cell(row=row, column=2, value=value)
        value_cell.font = style["cell_font"]
        value_cell.border = style["border"]
        worksheet.row_dimensions[row].height = 14
        return row + 1

    row = section(4, "Machine Parameters")
    for key, value in parameters.items():
        row = pair(row, key, value)

    row = section(row + 1, "Build")
    for key, value in metadata.items():
        row = pair(row, key, str(value))

    row = section(row + 1, "Sheet Index")
    for position, (name, description) in enumerate(SHEET_INDEX, start=1):
        row = pair(row, f"{position}. {name}", description, key_colour=BLUE)

    worksheet.column_dimensions["A"].width = 28
    worksheet.column_dimensions["B"].width = 78


def region_family_summary(magnets: pd.DataFrame) -> pd.DataFrame:
    """One row per (region, family): the By_Region sheet of the old workbook.

    Aggregation only, and the mean beta functions the sheet showed.
    """
    first_s = magnets.groupby("region")["s"].min()
    summary = (
        magnets.groupby(["region", "family", "element_type"], dropna=False)
        .agg(
            count=("name", "count"),
            length=("length", "mean"),
            bfield=("bfield", "mean"),
            qgrad=("qgrad", "mean"),
            sgrad=("sgrad", "mean"),
            betx=("betx", "mean"),
            bety=("bety", "mean"),
            naming_code=("new_name", lambda values: str(values.iloc[0]).split(".")[0]),
            circuit=("circuit", "first"),
        )
        .reset_index()
    )
    summary["_s"] = summary["region"].map(first_s)
    return (
        summary.sort_values(["_s", "element_type", "family"])
        .drop(columns="_s")
        .reset_index(drop=True)
    )


def write_excel(catalogue: Any, path: Path, *, metadata: dict[str, Any]) -> Path:
    """One styled workbook per configuration, with the original 14 sheets.

    Sheet names, order, and the columns of every sheet follow the old catalogue;
    ``catalogue/workbook_columns.py`` holds the specifications and
    ``tests/test_views.py`` checks them against
    ``tests/reference/workbook_headers.json``.
    """
    from openpyxl import Workbook

    from catalogue import workbook_columns as columns
    from catalogue.circuits import STANDALONE_PREFIX
    from catalogue.devices import compact_region
    from catalogue.workbook_columns import SHEET_TITLES

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    magnets = catalogue.magnets
    summary = columns.summary_frame(magnets, STANDALONE_PREFIX)
    multipole_summary, multipole_elements = columns.multipole_frames(
        catalogue.multipoles
    )
    device_summary, device_elements = columns.device_frames(
        catalogue.devices, compact_region
    )

    def of_type(frame: pd.DataFrame, *types: str) -> pd.DataFrame:
        return frame[frame["Element Type"].isin(types)]

    single: dict[str, tuple[pd.DataFrame, dict[str, Any]]] = {
        "Summary_All": (
            summary,
            {"group_by": "Element Type",
             "type_column": "Element Type", "section_count": "families"},
        ),
        "Summary_Dipoles": (
            of_type(summary, "RBend"),
            {"group_by": "Element Type",
             "type_column": "Element Type", "section_count": "families"},
        ),
        "Summary_Quads": (
            of_type(summary, "Quadrupole"),
            {"group_by": "Element Type",
             "type_column": "Element Type", "section_count": "families"},
        ),
        "Summary_Sexts": (
            of_type(summary, "Sextupole", "Multipole"),
            {"group_by": "Element Type", "type_column": "Element Type",
             "section_count": "families"},
        ),
        "By_Region": (
            columns.by_region_frame(magnets, STANDALONE_PREFIX),
            {"group_by": "Region",
             "type_column": "Type", "section_count": "sum"},
        ),
        "Elements_Flat": (
            columns.elements_flat_frame(magnets),
            {"group_by": "Region", "type_column": "Type"},
        ),
        "Circuits_Dipoles": (
            columns.circuits_dipoles_frame(magnets),
            {"group_by": "Circuit"},
        ),
        "Circuits_Quads": (
            columns.circuits_quads_frame(magnets),
            {"group_by": "Circuit"},
        ),
        "Circuits_Sexts": (
            columns.circuits_sexts_frame(magnets),
            {"group_by": "Circuit"},
        ),
        "Indiv_Powered": (
            columns.indiv_powered_frame(magnets),
            {"group_by": "Region", "type_column": "Type"},
        ),
        "Circuit_Overview": (
            columns.circuit_overview_frame(
                magnets,
                STANDALONE_PREFIX,
                catalogue.multipoles,
                catalogue.devices,
            ),
            {"group_by": "Circuit kind",
             "section_noun": "circuits"},
        ),
    }

    #: Sheets that stack a summary block above the element list, as the old
    #: workbook did. The banner text carries the totals.
    blocked: dict[str, tuple[tuple[str, pd.DataFrame], tuple[str, pd.DataFrame]]] = {
        "Higher_Multipoles": (
            (
                "FAMILY SUMMARY  |  "
                f"{int((multipole_elements['Multipole Type'].astype(str).str.contains('Octupole')).sum())}"
                " octupoles  |  "
                f"{int((multipole_elements['Multipole Type'].astype(str).str.contains('Decapole')).sum())}"
                " decapoles",
                multipole_summary,
            ),
            ("COMPLETE ELEMENT LIST", multipole_elements),
        ),
        "Correctors_BPMs": (
            (
                "RING AND REGION SUMMARY  |  "
                f"{int(device_summary.iloc[0]['BPMs'])} BPMs  |  "
                f"{int(device_summary.iloc[0]['Horizontal Correctors'])}"
                " horizontal correctors  |  "
                f"{int(device_summary.iloc[0]['Vertical Correctors'])}"
                " vertical correctors",
                device_summary,
            ),
            (
                f"COMPLETE ELEMENT LIST  |  {len(device_elements)} elements",
                device_elements,
            ),
        ),
    }

    workbook = Workbook()
    workbook.remove(workbook.active)
    _write_cover(workbook.create_sheet("Cover"), catalogue, metadata)
    for name, _ in SHEET_INDEX:
        if name == "Cover":
            continue
        worksheet = workbook.create_sheet(name)
        if name in blocked:
            banner_first, banner_second = blocked[name]
            _write_blocked_sheet(
                worksheet,
                SHEET_TITLES[name],
                (banner_first[0], columns.rename_for_beam(
                    banner_first[1], catalogue.beam)),
                (banner_second[0], columns.rename_for_beam(
                    banner_second[1], catalogue.beam)),
            )
        else:
            frame, options = single[name]
            _write_sheet(
                worksheet,
                columns.rename_for_beam(frame, catalogue.beam),
                title=SHEET_TITLES[name],
                **options,
            )
    workbook.save(path)
    return path


def _write_blocked_sheet(
    worksheet,
    title: str,
    first: tuple[str, pd.DataFrame],
    second: tuple[str, pd.DataFrame],
) -> None:
    """Two stacked blocks, each with its own banner and header row.

    ``Higher_Multipoles`` and ``Correctors_BPMs`` are laid out this way in the
    old workbook: a summary above, the full element list below.
    """
    style = _styles()
    worksheet.sheet_view.showGridLines = False
    width = max(len(first[1].columns), len(second[1].columns), 1)

    worksheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=width)
    # The sheet's own title, not the banner of one of its blocks: using the
    # block banner put "COMPLETE ELEMENT LIST" at the top of both stacked
    # sheets.
    title_cell = worksheet.cell(row=1, column=1, value=title)
    title_cell.font = style["title_font"]
    title_cell.fill = style["fill"](NAVY)
    title_cell.alignment = style["centre"]
    worksheet.row_dimensions[1].height = 30

    row = 2
    for banner, frame in (first, second):
        worksheet.merge_cells(
            start_row=row, start_column=1, end_row=row, end_column=width
        )
        bar = worksheet.cell(row=row, column=1, value=banner)
        bar.font = style["header_font"]
        bar.fill = style["fill"](BLUE)
        bar.alignment = style["left"]
        row += 1

        for column, heading in enumerate(frame.columns, start=1):
            cell = worksheet.cell(row=row, column=column, value=str(heading))
            cell.font = style["header_font"]
            cell.fill = style["fill"](NAVY)
            cell.alignment = style["centre"]
            cell.border = style["border"]
        worksheet.row_dimensions[row].height = 28
        row += 1

        for _, record in frame.iterrows():
            for column, heading in enumerate(frame.columns, start=1):
                value = record[heading]
                if isinstance(value, float) and pd.isna(value):
                    value = None
                cell = worksheet.cell(row=row, column=column, value=value)
                cell.font = style["cell_font"]
                cell.border = style["border"]
                cell.alignment = style["left"]
                if heading in NUMBER_FORMATS:
                    cell.number_format = NUMBER_FORMATS[heading]
            row += 1
        row += 2

    # The element list is the long block, so filter and freeze on its header.
    if len(second[1].columns):
        header_row = 2 + len(first[1]) + 3
        last = get_column_letter(len(second[1].columns))
        worksheet.auto_filter.ref = f"A{header_row}:{last}{header_row}"
        worksheet.freeze_panes = f"A{header_row + 1}"

    for column in range(1, width + 1):
        worksheet.column_dimensions[get_column_letter(column)].width = DEFAULT_WIDTH
    for column, heading in enumerate(second[1].columns, start=1):
        worksheet.column_dimensions[get_column_letter(column)].width = (
            COLUMN_WIDTHS.get(str(heading), DEFAULT_WIDTH)
        )


def write_text_catalogue(
    catalogue: Any, path: Path, *, metadata: dict[str, Any]
) -> Path:
    """The human-readable catalogue, one region at a time.

    The header is built from the build's own metadata, which is what fixes bug
    B10: the old generator wrote a literal "FCC-ee Z ... Catalogue" header into
    every configuration's file.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    magnets = catalogue.magnets
    lines = [
        "=" * 100,
        f"FCC-ee {catalogue.configuration.upper()} magnet catalogue",
        "=" * 100,
    ]
    lines += [f"# {key} = {value}" for key, value in metadata.items()]
    lines += [
        f"# magnets = {len(magnets)}",
        f"# devices = {len(catalogue.devices)}",
        "",
        "### Families",
        "",
        family_summary(magnets).to_string(index=False),
        "",
        "### Regions",
        "",
        region_summary(magnets).to_string(index=False),
        "",
    ]

    first_s = magnets.groupby("region")["s"].min().sort_values()
    for region in first_s.index:
        members = magnets[magnets["region"] == region].sort_values("s")
        lines += [
            "=" * 100,
            f"### REGION: {region}   ({len(members)} magnets)",
            "=" * 100,
            "",
            rename_for_beam(
                _present(members, MAGNET_HEADINGS), catalogue.beam
            ).to_string(index=False),
            "",
        ]

    path.write_text("\n".join(lines))
    return path


def write_views(
    catalogue: Any,
    output_dir: Path,
    *,
    metadata: dict[str, Any],
    formats: Sequence[str] = ("xlsx", "txt"),
) -> list[Path]:
    """Write every requested human-readable view."""
    output_dir = Path(output_dir)
    stem = f"{catalogue.configuration}_beam_{catalogue.beam}"
    written: list[Path] = []

    if "xlsx" in formats:
        written.append(
            write_excel(
                catalogue,
                output_dir / f"FCC_Magnet_Report_{stem}.xlsx",
                metadata=metadata,
            )
        )
    if "txt" in formats:
        written.append(
            write_text_catalogue(
                catalogue,
                output_dir / f"Magnet_catalogue_{stem}.txt",
                metadata=metadata,
            )
        )
    return written
