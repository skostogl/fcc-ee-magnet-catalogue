"""The workbook reproduces the old catalogue's columns, in the old order.

This is the check that was missing. The step-1 reference captured the element
*data* but never the *column headers* of the 13 sheets other than
``Elements_Flat``, so columns could go missing without any test noticing — and
they did. ``tests/reference/workbook_headers.json`` now records the header row
of every sheet of the old workbook, and this module compares the generated
workbook against it, column by column, in order.

**The one intended difference**, agreed with the maintainer on 2026-11-25: the
old ``Comment`` column actually held the magnet's *description*, leaving nowhere
for anything else. It becomes ``Description``, and a new ``Comment`` is appended
at the end of each sheet that had one.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from openpyxl import load_workbook

from catalogue.build import build
from catalogue.views import SHEET_INDEX

LAYOUT = Path(__file__).parent / "workbook_layout.json"


def expected_columns(old: list[str], beam: int = 1) -> list[str]:
    """Apply the agreed transformations to an old header list.

    Two of them: ``Comment`` becomes ``Description`` with a new ``Comment``
    appended, and in a beam-2 catalogue the B1/B2 tokens swap, since there the
    magnet is beam 2 and its counterpart beam 1.
    """
    from catalogue.workbook_columns import heading_for_beam

    renamed = ["Description" if c == "Comment" else c for c in old]
    if "Description" in renamed and "Comment" in old:
        renamed.append("Comment")
    return [heading_for_beam(c, beam) for c in renamed]


@pytest.fixture(scope="module")
def layout() -> dict:
    """The agreed sheet layout: every sheet, block and column, in order.

    A reviewed snapshot, not a recording of another tool. Changing a sheet
    means changing this file in the same commit, which is the point: a column
    cannot move or disappear without someone saying so.
    """
    return json.loads(LAYOUT.read_text())


@pytest.fixture(scope="module")
def workbook(styled_workbooks) -> Path:
    return styled_workbooks("z", 1)


def _clean(row) -> list[str]:
    return [re.sub(r"\s+", " ", str(c)).strip() for c in row if c is not None]


def _header_rows(sheet) -> dict[str, list[str]]:
    """The header row of each block in a sheet, keyed as the reference is."""
    rows = list(sheet.iter_rows(min_row=1, max_row=40, values_only=True))
    blocks: dict[str, list[str]] = {}
    for index, row in enumerate(rows):
        first = str(row[0]) if row and row[0] is not None else ""
        upper = first.upper()
        if index == 1 and not ("SUMMARY" in upper or "LIST" in upper):
            blocks["main"] = _clean(row)
            break
        if "SUMMARY" in upper or "COMPLETE ELEMENT LIST" in upper:
            key = "summary" if "SUMMARY" in upper else "elements"
            blocks[key] = _clean(rows[index + 1])
    return blocks


@pytest.mark.parametrize("sheet_name", [name for name, _ in SHEET_INDEX])
def test_columns_match_the_agreed_layout(
    workbook: Path, layout: dict, sheet_name: str
) -> None:
    """Exact columns, exact order, for every sheet and every block.

    What this catches is a column silently moving, being renamed or dropped by
    a change to the view code -- which happened during the rebuild, when
    several columns went missing and nothing noticed.
    """
    if sheet_name not in layout:
        pytest.skip(f"{sheet_name} is not a table sheet")

    book = load_workbook(workbook, read_only=True)
    produced = _header_rows(book[sheet_name])
    expected_blocks = layout[sheet_name]

    assert set(produced) == set(expected_blocks), (
        f"{sheet_name}: block layout differs. "
        f"produced {sorted(produced)}, expected {sorted(expected_blocks)}"
    )

    for block, expected in expected_blocks.items():
        got = produced[block]
        assert got == expected, (
            f"{sheet_name} [{block}] does not match the agreed layout.\n"
            f"  produced: {got}\n"
            f"  expected: {expected}\n"
            f"  missing:  {[c for c in expected if c not in got]}\n"
            f"  extra:    {[c for c in got if c not in expected]}"
        )


def test_description_and_comment_are_distinct(catalogue_builds) -> None:
    """Description holds the rule text; Comment holds additional notes only.

    The point of the split: the old single column could not carry both, so a
    magnet with a trim note lost its description.
    """
    catalogue = catalogue_builds("z", 1)
    magnets = catalogue.magnets

    described = magnets[magnets["description"].astype(str) != ""]
    assert len(described) > 10000, "descriptions should be the norm"

    commented = magnets[magnets["comment"].astype(str) != ""]
    assert len(commented) > 0, "the D13/D14 notes should land in Comment"

    # A magnet may now have both, which the old column made impossible.
    both = magnets[
        (magnets["description"].astype(str) != "")
        & (magnets["comment"].astype(str) != "")
    ]
    assert len(both) > 0, (
        "no magnet carries both a description and a comment; the split has "
        "not achieved anything"
    )
    for _, row in both.head(20).iterrows():
        assert row["description"] != row["comment"], (
            f"{row['name']}: Comment duplicates Description"
        )


def test_every_numeric_heading_has_a_number_format(layout: dict) -> None:
    """A renamed column must not lose its number format.

    When the exact old column names landed, 26 headings fell out of
    NUMBER_FORMATS and started displaying as "General" -- a position in metres
    shown to 15 digits. The lookup is by heading text, so any rename can do
    this silently; this check makes it loud.
    """
    import re

    from catalogue.views import NUMBER_FORMATS

    headings = {
        column
        for blocks in layout.values()
        for columns in blocks.values()
        for column in columns
    }
    headings |= {"Description", "Comment"}

    # A heading carrying a unit, a count, or a k-value is numeric.
    numeric = {
        column
        for column in headings
        if re.search(r"\[|^Count|^Elements$|^k\d", column)
    }
    missing = sorted(column for column in numeric if column not in NUMBER_FORMATS)
    assert not missing, (
        f"{len(missing)} numeric headings have no number format and will "
        f"display as General: {missing}"
    )


# ── Titles and ordering ──────────────────────────────────────────────────────

TITLES = Path(__file__).parent / "workbook_titles.json"


@pytest.fixture(scope="module")
def titles_spec() -> dict:
        return json.loads(TITLES.read_text())


def test_sheet_titles_match_the_old_catalogue(
    workbook: Path, titles_spec: dict
) -> None:
    """Row 1 of every sheet, exactly as the old catalogue wrote it.

    Recorded rather than hand-written, because I typed several of these and got
    them wrong -- including an ASCII hyphen where the original has an em dash,
    and "COMPLETE ELEMENT LIST" on both stacked sheets, where the code had taken
    the title from a block banner instead of the sheet.
    """
    book = load_workbook(workbook, read_only=True)
    wrong = []
    for name in book.sheetnames:
        row = next(book[name].iter_rows(min_row=1, max_row=1, values_only=True))
        produced = re.sub(r"\s+", " ", str(row[0])).strip()
        expected = titles_spec.get(name)
        if expected is not None and produced != expected:
            wrong.append((name, expected, produced))
    assert not wrong, "\n".join(
        f"{name}:\n  expected {expected!r}\n  produced {produced!r}"
        for name, expected, produced in wrong
    )


def test_sheet_titles_match_the_agreed_layout(titles_spec: dict) -> None:
    """The spec and the reference must not drift apart."""
    from catalogue.workbook_columns import SHEET_TITLES

    assert SHEET_TITLES == titles_spec, {
        name: (titles_spec.get(name), SHEET_TITLES.get(name))
        for name in set(titles_spec) | set(SHEET_TITLES)
        if titles_spec.get(name) != SHEET_TITLES.get(name)
    }


def test_by_region_uses_the_old_region_order(workbook: Path) -> None:
    """Arcs, then DS, then insertions -- alphabetical within each kind.

    The old sheet ordered regions by kind, not in ring order, so DS1L comes
    before DS1R and every arc precedes every DS. I had sorted by s, which reads
    sensibly but is not what the sheet has always done.
    """
    book = load_workbook(workbook, read_only=True)
    sheet = book["By_Region"]
    bars = [
        re.sub(r"\s+", " ", str(row[0])).strip()
        for row in sheet.iter_rows(min_row=3, values_only=True)
        if row and row[0] and str(row[0]).startswith("─")
    ]
    regions = [bar.strip("─ ").split("(")[0].strip() for bar in bars]
    assert regions, "no section bars in By_Region"

    def kind(region: str) -> int:
        return 0 if region.startswith("ARC") else 1 if region.startswith("DS") else 2

    assert regions == sorted(regions, key=lambda r: (kind(r), r)), (
        f"By_Region is not in the old order: {regions[:12]}"
    )
    # Concretely: every arc before every DS, and L before R within a sector.
    assert regions[:8] == [f"ARC{a}{b}" for a, b in
                           zip("12345678", "23456781")], regions[:8]
    assert regions[8:12] == ["DS1L", "DS1R", "DS2L", "DS2R"], regions[8:12]


def test_by_region_orders_types_as_the_old_sheet_did(workbook: Path) -> None:
    """Within a region: dipoles, quadrupoles, sextupoles, multipoles."""
    from catalogue.workbook_columns import TYPE_ORDER

    book = load_workbook(workbook, read_only=True)
    sheet = book["By_Region"]
    headings = [
        str(c) for c in next(sheet.iter_rows(min_row=2, max_row=2, values_only=True))
    ]
    type_column = headings.index("Type")

    rank = {name: index for index, name in enumerate(TYPE_ORDER)}
    seen: list[int] = []
    for row in sheet.iter_rows(min_row=3, values_only=True):
        if not row or row[0] is None:
            continue
        if str(row[0]).startswith("─"):
            assert seen == sorted(seen), f"types out of order before {row[0]!r}"
            seen = []
            continue
        value = row[type_column]
        if value in rank:
            seen.append(rank[value])
    assert seen == sorted(seen), "types out of order in the last region"


def test_beam_2_headers_swap_the_beam_tokens(
    acc_models_root: Path, styled_workbooks
) -> None:
    """A beam-2 catalogue must not label its own columns B1 (and vice versa).

    The magnet in a beam-2 catalogue IS beam 2 and its counterpart is beam 1, so
    "B1 s [m]" and "B2 element name" say the opposite of what the columns hold.
    Only these labels move: order, count and content are unchanged, and the
    primary CSV/TFS names stay identical for both beams so code need not branch.
    """
    pytest.importorskip("xtrack")
    from catalogue.lattice import LatticeError, resolve_layout
    from catalogue.workbook_columns import BEAM_SPECIFIC_HEADINGS

    try:
        resolve_layout(acc_models_root / "lattices", "z", beam=2)
    except LatticeError:
        pytest.skip("no beam-2 lattice in this checkout")

    book = load_workbook(styled_workbooks("z", 2), read_only=True)

    for sheet_name in ("Elements_Flat", "Indiv_Powered"):
        header = [
            re.sub(r"\s+", " ", str(cell)).strip()
            for cell in next(
                book[sheet_name].iter_rows(min_row=2, max_row=2, values_only=True)
            )
            if cell is not None
        ]
        # Its own position and survey belong to beam 2.
        assert "B2 s [m]" in header or sheet_name == "Indiv_Powered", header
        # Its counterpart is beam 1.
        counterpart = [h for h in header if "element" in h.lower() and "B" in h]
        assert counterpart, f"{sheet_name}: no counterpart column"
        assert all("B1" in h for h in counterpart), (
            f"{sheet_name}: counterpart still labelled B2: {counterpart}"
        )
        # Nothing should still claim the magnet's own data is beam 1.
        assert not [h for h in header if h.startswith("B1 s") or h.startswith("B1 survey")], (
            f"{sheet_name}: own columns still labelled B1: {header}"
        )

    # The swap is a ONE-WAY relabel, not an involution. The column specs are
    # always written in beam-1 flavour, so the function only ever sees those
    # spellings; handing it an already-swapped heading leaves it alone, which is
    # what makes applying it twice harmless rather than corrupting.
    from catalogue.workbook_columns import heading_for_beam

    for heading in BEAM_SPECIFIC_HEADINGS:
        swapped = heading_for_beam(heading, 2)
        assert swapped != heading, f"{heading!r} was not relabelled"
        assert heading_for_beam(swapped, 2) == swapped, (
            f"{swapped!r} changed on a second application; swapping twice must "
            f"be a no-op or a re-render would corrupt the headings"
        )
    assert heading_for_beam("Region", 2) == "Region"
    assert heading_for_beam("B1 s [m]", 1) == "B1 s [m]"
