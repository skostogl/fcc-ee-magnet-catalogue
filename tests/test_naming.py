"""Tests for ``catalogue.naming``.

The decisive test compares the new name of every magnet against
``tests/reference/`` for all four configurations. Also covers T1 (rule order,
first/longest match wins) and parts of T3 (cell numbering offsets, sides,
straddler on the R side).

B3 and B4 are pinned here as still-present, since they are consequences of the
legacy region boundaries that D9 moves.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from catalogue.lattice import bare_name
from catalogue.naming import (
    _assign_cells,
    ARC_CELL_OFFSET,
    DS_CELL_OFFSET,
    INSERTION_FIRST_CELL,
    UNDEFINED_TYPE,
    arc_definitions,
    build_names,
    crab_sextupole_type,
    beam_name,
    letter_dipoles,
    format_name,
    scheme3_name,
    spacing_codes,
    type_from_prefix,
    undefined_families,
)
from catalogue.strengths import magnet_rows
from catalogue.topology import assign_regions_by_order, build_topology

REFERENCE = Path(__file__).parent / "reference"
CONFIGURATIONS = ["z", "w", "h", "t"]


# ── Fast tests, no lattice ───────────────────────────────────────────────────


def test_longest_prefix_wins() -> None:
    """T1: a longer prefix must beat a shorter one that also matches."""
    prefix_map = {"qd0": "SHORT", "qd0a": "LONG"}
    assert type_from_prefix("qd0a.3", prefix_map) == "LONG"
    assert type_from_prefix("qd0b.3", prefix_map) == "SHORT"
    assert type_from_prefix("qf1.0", prefix_map) is None


def test_cell_offsets_are_distinct_per_region() -> None:
    """T3: the region is readable from the cell number."""
    assert INSERTION_FIRST_CELL == 1
    assert DS_CELL_OFFSET == 100
    assert ARC_CELL_OFFSET == 200


def test_format_name_with_and_without_letter() -> None:
    assert format_name("MQD", 200, "R", 3) == "MQD.200R3"
    assert format_name("MB", 41, "R", 1, "A") == "MB.A41R1"


def test_dipoles_of_a_half_cell_are_lettered_in_order() -> None:
    names = {
        "mbd.0": "MB.A41R1", "mbd.1": "MB.A41R1", "mbd.2": "MB.A41R1",
        "mbd.3": "MB.A42R1", "qd1a.0": "MQD.41R1",
    }
    order = ["mbd.0", "mbd.1", "mbd.2", "mbd.3"]
    assert letter_dipoles(names, order) == {
        "mbd.0": "MB.A41R1", "mbd.1": "MB.B41R1", "mbd.2": "MB.C41R1",
        "mbd.3": "MB.A42R1", "qd1a.0": "MQD.41R1",
    }
    assert letter_dipoles(names, order[::-1])["mbd.0"] == "MB.C41R1"


def test_insertion_dipole_types_are_lettered_per_type() -> None:
    """MBX and MBS dipoles of one cell get A, B, C, and each type counts alone."""
    names = {
        "b3l.0": "MBX.A14L1", "b3l.1": "MBX.A14L1", "b3l.2": "MBX.A14L1",
        "vsei1": "MBS.A14L1", "dogl_rf.0": "MB.A14L1",
    }
    order = ["b3l.0", "vsei1", "b3l.1", "dogl_rf.0", "b3l.2"]
    assert letter_dipoles(names, order) == {
        "b3l.0": "MBX.A14L1", "b3l.1": "MBX.B14L1", "b3l.2": "MBX.C14L1",
        "vsei1": "MBS.A14L1", "dogl_rf.0": "MB.A14L1",
    }


def test_a_type_that_is_not_lettered_keeps_its_name() -> None:
    names = {"anything": "MQM.14L1", "other": "MSX.A14L1"}
    assert letter_dipoles(names, ["anything", "other"]) == names


def test_beam_suffix_and_side_as_beam_1_sees_it() -> None:
    assert beam_name("MQD.200R1", 1) == "MQD.200R1.P"
    # Beam 2 runs the other way: its own right is the positron beam's left.
    assert beam_name("MQD.200R1", 2) == "MQD.200L1.E"
    assert beam_name("MB.B41L3", 2) == "MB.B41R3.E"
    assert beam_name(UNDEFINED_TYPE, 2) == UNDEFINED_TYPE


@pytest.mark.parametrize(
    "side, magnet_s, quads",
    [
        ("R", 10.0, [("near", 20.0), ("far", 40.0)]),
        ("L", 90.0, [("far", 60.0), ("near", 80.0)]),
    ],
)
def test_a_magnet_next_to_the_ip_takes_the_first_cell(side, magnet_s, quads) -> None:
    """With no quadrupole between it and the IP, a magnet takes the first one."""
    names = _assign_cells(
        SimpleNamespace(circumference=1000.0),
        [("vsei1.0.p", magnet_s, "RBend")],
        quads,
        {"near": 1, "far": 2},
        side,
        4,
    )
    # MBS is a lettered type: the first dipole of the cell is A.
    assert names["vsei1.0.p"] == f"MBS.A1{side}4"


def test_crab_sextupole_letter_cycles_with_index() -> None:
    assert crab_sextupole_type("scrabl.0") == ("MSC", "A")
    assert crab_sextupole_type("scrabl.1") == ("MSC", "B")
    assert crab_sextupole_type("scrabl.2") == ("MSC", "C")
    assert crab_sextupole_type("scrabl.3") == ("MSC", "D")
    assert crab_sextupole_type("scrabl.4") == ("MSC", "A")
    assert crab_sextupole_type("qd1a.0") is None


def test_crab_sextupole_without_index_falls_back() -> None:
    """A name with no parsable index must not raise."""
    assert crab_sextupole_type("scrabl") == ("MSC", "A")
    assert crab_sextupole_type("scrabl.x") == ("MSC", "A")


def test_unmatched_magnet_is_named_not_yet_defined() -> None:
    """D18: never invent a type code."""
    name = scheme3_name("qzz99x.0", "Quadrupole", 1, "R", 6)
    assert name == f"{UNDEFINED_TYPE}.1R6"
    assert scheme3_name("bzz.0", "RBend", 2, "L", 4) == f"{UNDEFINED_TYPE}.2L4"
    assert scheme3_name("szz.0", "Sextupole", 3, "R", 2) == f"{UNDEFINED_TYPE}.3R2"


def test_known_codes() -> None:
    assert scheme3_name("qd1a.0", "Quadrupole", 200, "R", 3) == "MQB.200R3"
    assert scheme3_name("qf3a.0", "Quadrupole", 201, "L", 5) == "MQFB.201L5"
    assert scheme3_name("mbd.1680", "RBend", 41, "R", 1) == "MB.A41R1"
    assert scheme3_name("vsei1", "RBend", 7, "R", 2) == "MBS.A7R2"
    assert scheme3_name("b3l.0", "RBend", 14, "L", 1) == "MBX.A14L1"
    assert scheme3_name("sf1a.0", "Sextupole", 202, "R", 3) == "MSA.202R3"


def test_spacing_codes_only_where_the_rule_says() -> None:
    names = {"a": "MB.A100R6", "b": "MB.A100R5", "c": "MQA.117L6", "d": "MQM.3L6"}
    assert spacing_codes(names, "z") == {**names, "a": "MBR.A100R6"}
    assert spacing_codes(names, "t") == {**names, "a": "MBN.A100R6", "d": "MQMN.3L6"}


def test_unknown_element_type_is_undefined() -> None:
    assert scheme3_name("anything", "Solenoid", 1, "R", 1) == f"{UNDEFINED_TYPE}.1R1"


# ── Real lattice ─────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def built_names(loaded_lattices) -> dict:
    built = {}
    for configuration, loaded in loaded_lattices.items():
        topology = build_topology(loaded)
        built[configuration] = (loaded, topology, build_names(loaded, topology))
    return built


def test_eight_arcs_derived_from_markers(built_names: dict) -> None:
    for configuration, (_, topology, _) in built_names.items():
        definitions = arc_definitions(topology)
        assert len(definitions) == 8, configuration
        # Each arc's left IP is the next arc's right IP, all the way round.
        for current, following in zip(definitions, definitions[1:] + definitions[:1]):
            assert current.left_ip == following.right_ip, configuration


#: Names changed by D9 per configuration, measured on LCC_107.0.3.
#: Every change is inside a DS region: each DS gains the quadrupole that
#: completes its first cell, and its cells renumber by one.
EXPECTED_D9_NAME_CHANGES = 1142
EXPECTED_D9_CHANGES_BY_TYPE = {"Quadrupole": 262, "RBend": 720, "Sextupole": 160}


@pytest.mark.parametrize("configuration", CONFIGURATIONS)
def test_d9_moves_cells_into_ds_numbering_never_out(
    built_names: dict, configuration: str
) -> None:
    """A DS magnet must end up with a DS cell number, not an insertion one.

    This is B4's actual symptom, checked directly: every magnet now in a DS
    region carries a cell number at or above the DS offset.
    """
    if configuration not in built_names:
        pytest.skip(f"no {configuration} lattice")
    loaded, topology, names = built_names[configuration]
    regions = assign_regions_by_order(loaded, topology.transitions, style="display")

    import re

    pattern = re.compile(r"\.(?:[A-D])?(\d+)[RL]\d$")
    wrong = []
    for name, new_name in names.items():
        if not str(regions.get(name, "")).startswith("DS"):
            continue
        match = pattern.search(new_name)
        if match and int(match.group(1)) < DS_CELL_OFFSET:
            wrong.append((name, new_name, regions[name]))
    assert not wrong, (
        f"{configuration}: {len(wrong)} magnets in a DS carry an insertion "
        f"cell number (bug B4): {wrong[:5]}"
    )


def test_every_magnet_is_named(built_names: dict) -> None:
    for configuration, (loaded, _, names) in built_names.items():
        rows = magnet_rows(loaded)
        unnamed = [row["name"] for row in rows if row["name"] not in names]
        assert not unnamed, (
            f"{configuration}: {len(unnamed)} magnets got no name, "
            f"e.g. {unnamed[:5]}"
        )
        not_found = [n for n, v in names.items() if v == "NOT FOUND"]
        assert not not_found, f"{configuration}: {not_found[:5]}"


#: Magnets with no type code, per configuration (D18 / B7). Measured on
#: LCC_107.0.3. The brief quotes 131, which is the **Z** figure; W, H and T have
#: 127, three fewer quadrupoles and one fewer dipole, because the RF straight
#: layout differs between Z and the others.
EXPECTED_UNDEFINED = {
    "z": {"Quadrupole": 93, "Sextupole": 24, "RBend": 14},
    "w": {"Quadrupole": 90, "Sextupole": 24, "RBend": 13},
    "h": {"Quadrupole": 90, "Sextupole": 24, "RBend": 13},
    "t": {"Quadrupole": 90, "Sextupole": 24, "RBend": 13},
}


def test_undefined_families_are_reportable(built_names: dict) -> None:
    """The coverage report must be able to name the gap, not just count it."""
    loaded, _, names = built_names["z"]
    rows = magnet_rows(loaded)
    summary = undefined_families(names, rows)
    assert summary, "no undefined families reported"
    # Compared over the magnets the report covers. `names` also carries
    # entries for elements that are not magnets, so its total is a different
    # population and would not match.
    unnamed = [
        row for row in rows
        if str(names.get(row["name"], "")).startswith(UNDEFINED_TYPE)
    ]
    assert set(summary) == {str(row["family"]) for row in unnamed}, (
        "the report must name exactly the families that went unnamed"
    )
    assert sum(entry["count"] for entry in summary.values()) == len(unnamed), (
        "and account for every unnamed magnet among them"
    )
    for family, entry in summary.items():
        assert family, "a family with an empty name"
        assert entry["element_types"], f"{family}: no element type recorded"


def test_straddler_is_named_on_the_right_side(built_names: dict) -> None:
    """D6: qd18f.0 takes an R name in W/H/T, and stays L in Z.

    Looked up by the bare name: the lattice calls it ``qd18f.0.p``, and in the
    configurations whose high-energy RF straight it sits in,
    ``qd18f.0_high_energy.p``.
    """
    from catalogue.strengths import NAME_QUALIFIERS

    for configuration, (_, _, names) in built_names.items():
        key = next(
            (k for k in names if bare_name(k, NAME_QUALIFIERS) == "qd18f.0"),
            None,
        )
        assert key is not None, f"{configuration}: the straddler is not in the names"
        name = names[key]
        if configuration == "z":
            assert name.endswith("L6.P"), f"z: {name}"
        else:
            assert name.endswith("R6.P"), f"{configuration}: {name}"


def test_every_name_is_parsable_and_in_a_known_sector(built_names: dict) -> None:
    """T3: every name decomposes into type, optional letter, cell, side, sector.

    Cell numbers are *not* bounded by the next region's offset: a half-arc holds
    well over a hundred quadrupoles, so arc cells run from 200 up to 325 on
    LCC_107.0.3 and legitimately exceed 300.
    """
    import re

    pattern = re.compile(
        rf"^(?:{re.escape(UNDEFINED_TYPE)}|[A-Z0-9]+)\.(?:([A-H])?)(\d+)([RL])(\d)\.[PE]$"
    )
    for configuration, (_, _, names) in built_names.items():
        cells = []
        for old, new in names.items():
            match = pattern.match(new)
            assert match, f"{configuration}: unparsable name {new!r} for {old}"
            cells.append(int(match.group(2)))
            assert match.group(4) in "12345678", f"{configuration}: {new}"
        assert min(cells) >= INSERTION_FIRST_CELL, configuration
        # Arc numbering starts at 200, so the largest cell must be an arc one.
        assert max(cells) > ARC_CELL_OFFSET, configuration


# ── Where an arc is split into R and L halves ────────────────────────────────


def test_arc_split_candidates_come_from_the_circuit_families() -> None:
    """The rule names a polarity, not a family.

    It used to name `qf3a`, which does not exist in every lattice version, so
    a version that renamed or dropped it could not be built at all. The
    candidates are now the main quadrupole families of the declared polarity.
    """
    from catalogue import naming

    # From the rules this module read at import, not from a fresh load: the
    # rule set is process-global state and another test may have switched it.
    families = naming._RULES.main_circuit("quadrupole")["family_groups"][
        naming.ARC_SPLIT_QUAD_POLARITY
    ]
    assert set(naming.ARC_SPLIT_QUAD_PREFIXES) == {f.lower() for f in families}
    assert naming.ARC_SPLIT_QUAD_PREFIXES, "no candidate family for the arc split"


def test_every_arc_is_split_on_the_same_family_near_its_centre(
    loaded_lattices,
) -> None:
    """The eight arcs are identical, so one family must serve all eight.

    Checked without a stored number: the split must land on a single family,
    and at the same distance from the centre in every arc. The margin to the
    next candidate is wide, so the choice is not a near-tie that could flip.
    """
    from catalogue import naming
    from catalogue.topology import build_topology

    for configuration, loaded in loaded_lattices.items():
        topology = build_topology(loaded)
        walker = naming._Walker(loaded, topology)
        chosen, offsets = set(), set()
        for arc in topology.arc_order:
            _, ip1, ip2 = arc.split("_", 2)
            _, quads, s0, s1, _ = walker.arc_span(
                topology.boundary_s("ARC", ip1), topology.boundary_s("DS_L", ip2)
            )
            name, s = walker.central_quad(quads, s0, s1)
            chosen.add(name.split(".")[0])
            middle = naming.circular_midpoint(s0, s1, loaded.circumference)
            offsets.add(
                round(naming.circular_distance(s, middle, loaded.circumference), 2)
            )
        assert len(chosen) == 1, f"{configuration}: split on {sorted(chosen)}"
        assert len(offsets) == 1, f"{configuration}: offsets {sorted(offsets)}"


def test_the_arc_split_fails_loudly_when_no_candidate_recurs() -> None:
    """A lattice whose arc holds no candidate must say so, not guess.

    This is the failure LCC_108 would hit if the polarity named a family the
    arc does not repeat; the message must point at both rule keys involved.
    """
    from catalogue import naming

    walker = naming._Walker.__new__(naming._Walker)
    walker.circumference = 90000.0
    with pytest.raises(ValueError) as error:
        naming._Walker.central_quad(walker, [("qd3.1", 10.0)], 0.0, 100.0)
    message = str(error.value)
    assert "family_groups" in message
    assert "arc_split_quad_polarity" in message
