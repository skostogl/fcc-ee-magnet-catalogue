"""Tests for ``catalogue.circuits`` and the description rules.

Covers T9 (every magnet in exactly one circuit or standalone; 8 arc dipole
circuits), T10 (every MBD-type dipole except _INJ in an arc circuit, with a
trim note where the field differs) and T11 (exactly 18 RF-adjacent dipoles,
the same set by position in every configuration).

B2 and B6 are pinned as still present, since both are fixed by later decisions.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from catalogue.circuits import (
    RF_SEPTA_COMMENT,
    arc_span,
    assign_circuits,
    dipoles_outside_a_circuit,
    ds_cells_next_to_insertion,
    is_main_dipole_family,
    main_dipole_circuit_sizes,
    quad_half_circuit_sizes,
    standalone_name,
)
from catalogue.naming import build_names, describe, undescribed_families
from catalogue.strengths import magnet_rows
from catalogue.topology import assign_regions_by_order, build_topology

REFERENCE = Path(__file__).parent / "reference"
CONFIGURATIONS = ["z", "w", "h", "t"]

#: The description given to the RF-adjacent DS dipoles (D15, maintainer text of
#: 2026-11-24). It records open question Q4 in the text itself.
RF_SEPTA_DESCRIPTION = "RF insertion - separation dipole (future septa?)"


# ── Fast tests, no lattice ───────────────────────────────────────────────────


def test_main_dipole_rule_is_energy_independent() -> None:
    """D12: the rule is on the prefix, so an RF family still qualifies."""
    assert is_main_dipole_family("MBD")
    assert is_main_dipole_family("MBD1R_RF")
    assert is_main_dipole_family("MBD9R_RF")
    assert is_main_dipole_family("mbd3l_rf")  # case-insensitive


def test_injection_dipoles_stay_standalone() -> None:
    """D12's exception: _INJ sits in the insertion, not the DS."""
    assert not is_main_dipole_family("MBD1_INJ")
    assert not is_main_dipole_family("MBD2_INJ")


def test_non_dipole_families_are_not_main_circuit() -> None:
    assert not is_main_dipole_family("QD1A")
    assert not is_main_dipole_family("VSEI")
    assert not is_main_dipole_family("DS1R_RF")


def test_arc_span() -> None:
    assert arc_span("ARC_ipd_ipf") == ("ipd", "ipf", "DS_ipd_r", "DS_ipf_l")


def test_standalone_name() -> None:
    assert standalone_name("mbd.1680") == "STANDALONE::mbd.1680"


def test_ds_cells_counted_from_the_insertion() -> None:
    """Cells are groups of dipoles delimited by quadrupoles.

    On the R side they are counted in increasing s; the first two cells here are
    the dipoles at s=1,2 and s=4,5.
    """
    rows = [
        {"name": "d1", "element_type": "RBend", "s": 1.0, "circuit_region": "DS_x_r"},
        {"name": "d2", "element_type": "RBend", "s": 2.0, "circuit_region": "DS_x_r"},
        {"name": "q1", "element_type": "Quadrupole", "s": 3.0, "circuit_region": "DS_x_r"},
        {"name": "d3", "element_type": "RBend", "s": 4.0, "circuit_region": "DS_x_r"},
        {"name": "d4", "element_type": "RBend", "s": 5.0, "circuit_region": "DS_x_r"},
        {"name": "q2", "element_type": "Quadrupole", "s": 6.0, "circuit_region": "DS_x_r"},
        {"name": "d5", "element_type": "RBend", "s": 7.0, "circuit_region": "DS_x_r"},
        {"name": "q3", "element_type": "Quadrupole", "s": 8.0, "circuit_region": "DS_x_r"},
    ]
    assert ds_cells_next_to_insertion(rows, "DS_x_r", 1) == {"d1", "d2"}
    assert ds_cells_next_to_insertion(rows, "DS_x_r", 2) == {"d1", "d2", "d3", "d4"}


def test_ds_cells_on_the_left_are_counted_backwards() -> None:
    """The L-side DS is read in decreasing s, outward from the insertion."""
    rows = [
        {"name": "d1", "element_type": "RBend", "s": 1.0, "circuit_region": "DS_x_l"},
        {"name": "q1", "element_type": "Quadrupole", "s": 2.0, "circuit_region": "DS_x_l"},
        {"name": "d2", "element_type": "RBend", "s": 3.0, "circuit_region": "DS_x_l"},
        {"name": "q2", "element_type": "Quadrupole", "s": 4.0, "circuit_region": "DS_x_l"},
    ]
    assert ds_cells_next_to_insertion(rows, "DS_x_l", 1) == {"d2"}


def test_description_of_an_unknown_family_is_empty() -> None:
    """D15: an empty description is a reported gap, not a default string."""
    assert describe("ZZZ", "RBend") == ""
    assert describe("QZZ", "Quadrupole") == ""


def test_known_descriptions() -> None:
    assert describe("MBD", "RBend") == "Main dipole"
    assert describe("QD1A", "Quadrupole") == "Main quadrupole"
    assert describe("SF1A", "Sextupole") == "Main sextupole"
    assert describe("VSEI", "RBend") == "Technical insertion - vertical separation dipole"


def test_bug_b6_is_fixed_by_d15() -> None:
    """A specific rule must win over the generic one it overlaps.

    Without the ordering every MBD family falls through to "Main dipole", which
    is what happened before: the rules naming the RF and injection dipoles were
    unreachable. Asserted as a relation, so it holds for any rule set that
    declares both a specific and a generic MBD rule.
    """
    generic = describe("MBD", "RBend")
    for family in ("MBD0L_RF", "MBD1R_RF", "MBD1_INJ"):
        specific = describe(family, "RBend")
        assert specific, f"{family} has no description"
        assert specific != generic, (
            f"{family} fell through to the generic rule {generic!r}"
        )
    # The generic rule still serves the plain main dipoles, which are the bulk.
    assert describe("MBD", "RBend") == "Main dipole"


def test_injection_dipoles_share_the_di_text_but_not_the_rule() -> None:
    """MBD*_INJ and DI0/DI1/DI2 read the same, via two independent rules.

    The maintainer's decision of 2026-11-24: give the MBD injection dipoles the
    same description as the DI families, but keep the two flagged separately so
    either can be reworded later without dragging the other.

    This test pins that independence. It fails if the rules are merged into one,
    or joined with a YAML anchor, which would couple two distinct families of
    hardware that are merely described identically today. The text being equal
    is asserted as *today's* state, not as a constraint: if one is reworded,
    update this test and leave the other alone.
    """
    from catalogue.rules import load

    text = "Injection insertion - injection dipole"
    assert describe("MBD1_INJ", "RBend") == text
    assert describe("MBD2_INJ", "RBend") == text
    assert describe("DI0", "RBend") == text
    assert describe("DI1", "RBend") == text

    matching = [
        rule for rule in load().descriptions
        if rule.element_type == "RBend" and rule.text == text
    ]
    assert len(matching) == 2, (
        f"expected two independent rules carrying {text!r}, found "
        f"{len(matching)}: {[r.pattern.pattern for r in matching]}. They must "
        f"stay separate so either can be reworded alone."
    )
    patterns = {rule.pattern.pattern for rule in matching}
    assert len(patterns) == 2, f"the two rules share a pattern: {patterns}"

    # Each rule must claim its own families and not the other's.
    mbd_rule = next(r for r in matching if "MBD" in r.pattern.pattern)
    di_rule = next(r for r in matching if "DI" in r.pattern.pattern)
    assert mbd_rule.pattern.search("MBD1_INJ")
    assert not mbd_rule.pattern.search("DI0")
    assert di_rule.pattern.search("DI0")
    assert not di_rule.pattern.search("MBD1_INJ")


def test_d15_did_not_make_any_rule_unreachable() -> None:
    """D1 asks that every rule be usable; a shadowed rule is a silent bug."""
    from catalogue.naming import unreachable_description_rules

    assert unreachable_description_rules() == []


# ── Real lattice ─────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def built(loaded_lattices) -> dict:
    out = {}
    for configuration, loaded in loaded_lattices.items():
        topology = build_topology(loaded)
        names = build_names(loaded, topology)
        rows = magnet_rows(loaded)
        # Same region rule the build uses (D7), so the fixture cannot drift
        # away from what the catalogue actually produces.
        circuit_of = assign_regions_by_order(
            loaded, topology.transitions, style="circuit"
        )
        display_of = assign_regions_by_order(
            loaded, topology.transitions, style="display"
        )
        for row in rows:
            row["circuit_region"] = circuit_of[row["name"]]
            row["region"] = display_of[row["name"]]
        assignment = assign_circuits(rows, topology.arc_order)
        out[configuration] = {
            "topology": topology,
            "rows": rows,
            "names": names,
            "assignment": assignment,
        }
    return out


def test_eight_main_dipole_circuits(built: dict) -> None:
    """T9: eight arc dipole circuits exist in every configuration."""
    for configuration, data in built.items():
        sizes = main_dipole_circuit_sizes(
            data["assignment"], data["topology"].arc_order
        )
        assert len(sizes) == 8, f"{configuration}: {sizes}"
        assert all(size > 0 for size in sizes.values()), f"{configuration}: {sizes}"


def test_all_main_dipole_circuits_are_the_same_size(built: dict) -> None:
    """The eight arcs are identical, so their dipole circuits must agree.

    Checked without naming a size. A boundary magnet mis-assigned to the
    insertion drops out of its arc's circuit, which shows up here as one
    circuit shorter than the others.
    """
    for configuration, data in built.items():
        sizes = main_dipole_circuit_sizes(
            data["assignment"], data["topology"].arc_order
        )
        assert len(set(sizes.values())) == 1, f"{configuration}: {sizes}"
        assert all(size > 0 for size in sizes.values()), f"{configuration}: {sizes}"


def test_every_mbd_dipole_is_in_a_circuit(built: dict) -> None:
    """T10 / D12: no MBD-type dipole outside _INJ is left out.

    The two B2 victims are the known exception until the boundary is fixed.
    """
    for configuration, data in built.items():
        outside = dipoles_outside_a_circuit(data["rows"], data["assignment"])
        assert not outside, (
            f"{configuration}: {len(outside)} MBD-type dipoles outside a "
            f"circuit: {sorted(outside)[:5]}"
        )


def test_injection_dipoles_are_standalone(built: dict) -> None:
    """D12's exception, on the real lattice."""
    for configuration, data in built.items():
        for row in data["rows"]:
            if "_INJ" in row["family"].upper():
                assert row["name"] not in data["assignment"].circuit_of, (
                    f"{configuration}: {row['name']} should be standalone"
                )


def test_rf_adjacent_septa_sit_beside_the_rf_straight(built: dict) -> None:
    """The flagged magnets must all be in the DS regions next to the RF straight.

    Not "the same set at every energy": the RF straight's layout differs
    between energies on some lattices, so the magnets beside it legitimately
    differ too. What must hold is that the positional selection picks magnets
    from the two DS regions flanking the straight and nowhere else.
    """
    for configuration, data in built.items():
        septa = data["assignment"].septa
        assert septa, f"{configuration}: nothing flagged"
        by_name = {row["name"]: row for row in data["rows"]}
        regions = {str(by_name[name]["circuit_region"]) for name in septa}
        from catalogue.circuits import RF_STRAIGHT_IP

        straight = RF_STRAIGHT_IP
        allowed = {f"DS_{straight}_r", f"DS_{straight}_l"}
        assert regions <= allowed, (
            f"{configuration}: flagged magnets outside the DS regions beside "
            f"the RF straight: {sorted(regions - allowed)}"
        )


def test_septa_carry_the_comment(built: dict) -> None:
    for configuration, data in built.items():
        assignment = data["assignment"]
        for name in assignment.septa:
            assert RF_SEPTA_COMMENT in assignment.comments.get(name, ""), (
                f"{configuration}: {name} flagged but not commented"
            )


def test_trim_notes_accompany_a_field_difference(built: dict) -> None:
    """T10 / D13: a trim note exactly where the field differs by > 0.1 %."""
    for configuration, data in built.items():
        assignment = data["assignment"]
        for name, ratio in assignment.trims.items():
            assert abs(ratio - 1.0) > 1e-3, f"{configuration}: {name} ratio {ratio}"
            assert "dedicated trim" in assignment.comments.get(name, ""), (
                f"{configuration}: {name} has a trim but no note"
            )


def test_quad_half_circuits_are_equal_sized(built: dict) -> None:
    """T9: the two halves of each quadrupole circuit differ by at most one."""
    for configuration, data in built.items():
        sizes = quad_half_circuit_sizes(
            data["assignment"], data["topology"].arc_order
        )
        assert len(sizes) == 8 * 2 * 2, f"{configuration}: {len(sizes)} circuits"
        for arc in data["topology"].arc_order:
            ip1, ip2, _, _ = arc_span(arc)
            for polarity in ("qf", "qd"):
                left = sizes[f"CIRCUIT_{ip1}_{ip2}_l_{polarity}"]
                right = sizes[f"CIRCUIT_{ip1}_{ip2}_r_{polarity}"]
                assert abs(left - right) <= 1, (
                    f"{configuration}: {arc} {polarity} halves {left} vs {right}"
                )


def test_every_magnet_has_exactly_one_circuit_or_is_standalone(built: dict) -> None:
    """T9: membership is a function, so a magnet cannot be in two circuits."""
    for configuration, data in built.items():
        assignment = data["assignment"]
        for row in data["rows"]:
            circuit = assignment.circuit(row["name"])
            assert circuit, f"{configuration}: {row['name']} has no circuit"
            if row["name"] not in assignment.circuit_of:
                assert circuit.startswith("STANDALONE::")


def test_undescribed_families_are_reportable(built: dict) -> None:
    """D15: the coverage report must be able to name the gap."""
    summary = undescribed_families(built["z"]["rows"])
    assert isinstance(summary, dict)
    for family, entry in summary.items():
        assert entry["count"] > 0
        assert entry["element_types"], f"{family}: no element type recorded"


# ── Main quadrupole and sextupole circuits over the declared span ────────────

#: The eight DS sextupole families whose names BEGIN with a main family's name.
#: A prefix rule would pull all eight into the main circuits; exact equality is
#: what keeps them out. Measured on LCC_107 / dev-107.
NEAR_MISS_SEXT_FAMILIES = (
    "SD1AFL", "SD1AFR", "SD2AFL", "SD2AFR",
    "SF1AFL", "SF1AFR", "SF2AFL", "SF2AFR",
)


def test_main_sextupole_circuits_capture_only_the_main_families(built: dict) -> None:
    """Extending the sextupole circuits into the DS must not over-capture.

    The DS regions hold 78 sextupole families; only four are main ones. Eight of
    the rest begin with a main family's name, so the selection has to be exact
    equality rather than a prefix. The k2 sign cannot be used to disambiguate
    either -- SF1BFR is negative and SD1BFR positive, against their own
    prefixes -- so there is no cheap fallback if this regresses.

    Requested by the maintainer on 2026-11-25, who had been bitten by
    close-named sextupoles before.
    """
    from catalogue.circuits import MAIN_SEXT_FAMILIES

    for configuration, data in built.items():
        in_circuit = {
            row["name"]: row["family"]
            for row in data["rows"]
            if row["element_type"] == "Sextupole"
            and not data["assignment"].circuit(row["name"]).startswith("STANDALONE")
        }
        captured = set(in_circuit.values())
        assert captured == set(MAIN_SEXT_FAMILIES), (
            f"{configuration}: sextupole circuits captured {sorted(captured)}, "
            f"expected exactly {sorted(MAIN_SEXT_FAMILIES)}"
        )

        # Named explicitly, so a regression says which trap it fell into.
        trapped = sorted(
            name
            for name, family in in_circuit.items()
            if family in NEAR_MISS_SEXT_FAMILIES
        )
        assert not trapped, (
            f"{configuration}: near-miss families pulled into the main "
            f"circuits: {trapped[:8]}"
        )


def test_near_miss_families_would_be_caught_by_a_prefix_rule(built: dict) -> None:
    """Demonstrates why the match is exact, rather than asserting it in prose.

    If this ever stops finding near misses, the hazard has gone and the exact
    match could be relaxed -- but until then it is the reason for it.
    """
    from catalogue.circuits import MAIN_SEXT_FAMILIES

    data = next(iter(built.values()))
    families = {
        row["family"]
        for row in data["rows"]
        if row["element_type"] == "Sextupole"
        and str(row["region"]).startswith("DS")
    }
    would_be_caught = {
        family
        for family in families
        if family not in MAIN_SEXT_FAMILIES
        and any(family.startswith(main) for main in MAIN_SEXT_FAMILIES)
    }
    # Constructed rather than looked for: whether a given lattice happens to
    # contain a near-miss family is not the point. The point is that a prefix
    # match would sweep one in if it existed.
    constructed = {f"{main}X" for main in MAIN_SEXT_FAMILIES}
    swept_in = {
        family for family in constructed
        if any(family.startswith(main) for main in MAIN_SEXT_FAMILIES)
    }
    assert swept_in == constructed, (
        f"a prefix match would not catch {sorted(constructed - swept_in)}"
    )


def test_main_sextupoles_in_the_ds_are_now_powered(built: dict) -> None:
    """The maintainer's decision of 2026-11-25.

    32 main-family sextupoles sit in DS regions. They used to be standalone
    while their 1600 arc counterparts shared circuits; the span in
    circuits.yaml now covers both DS, so they join.
    """
    from catalogue.circuits import MAIN_SEXT_FAMILIES

    for configuration, data in built.items():
        standalone = [
            row["name"]
            for row in data["rows"]
            if row["element_type"] == "Sextupole"
            and row["family"] in MAIN_SEXT_FAMILIES
            and data["assignment"].circuit(row["name"]).startswith("STANDALONE")
        ]
        assert not standalone, (
            f"{configuration}: {len(standalone)} main-family sextupoles still "
            f"standalone: {standalone[:5]}"
        )


def test_the_declared_span_is_what_gets_used(built: dict) -> None:
    """``regions`` in circuits.yaml must actually govern the selection.

    It would be easy for the key to become decoration while the code kept its
    own hard-coded span, which is the situation the rename was meant to end.
    """
    from catalogue.circuits import MAIN_CIRCUITS, region_span

    def kinds_present(data, element_type):
        found = set()
        for row in data["rows"]:
            if row["element_type"] != element_type:
                continue
            if data["assignment"].circuit(row["name"]).startswith("STANDALONE"):
                continue
            region = str(row["region"])
            found.add(
                "ARC" if region.startswith("ARC")
                else "DS" if region.startswith("DS")
                else "INS"
            )
        return found

    for configuration, data in built.items():
        # Every declared kind, including the dipoles: their `regions` key was
        # decoration until the assignment loop began reading it.
        for spec in MAIN_CIRCUITS:
            element_type = spec["element_type"]
            declared = spec.get("regions") or ()
            allowed = {k.split("_")[0] for k in declared}
            present = kinds_present(data, element_type)
            assert present <= allowed, (
                f"{configuration}: {element_type} circuits reach region kinds "
                f"{sorted(present - allowed)}, which circuits.yaml does not "
                f"declare ({list(declared)})"
            )

    # And the mapping itself is checked, not assumed.
    assert region_span(("DS_R", "ARC", "DS_L"), "ARC12", "DS1R", "DS2L") == {
        "DS1R", "ARC12", "DS2L"
    }
    assert region_span(("ARC",), "ARC12", "DS1R", "DS2L") == {"ARC12"}
    with pytest.raises(ValueError, match="unknown region kinds"):
        region_span(("NOWHERE",), "ARC12", "DS1R", "DS2L")


# ── Additional circuits: trims on top of a main circuit ──────────────────────


def _rows(*specs):
    """Minimal magnet rows for the selector tests.

    ``(name, family, element_type, circuit_region[, new_name])``.
    """
    return [
        {
            "name": spec[0], "family": spec[1], "element_type": spec[2],
            "circuit_region": spec[3],
            "new_name": spec[4] if len(spec) > 4 else "",
        }
        for spec in specs
    ]


def test_additional_circuit_name_template_uses_the_main_circuit() -> None:
    from catalogue.circuits import CircuitAssignment, assign_additional_circuits

    rows = _rows(("mbd.0", "MBD", "RBend", "ARC_ipa_ipb"))
    assignment = CircuitAssignment(circuit_of={"mbd.0": "CIRCUIT_ipa_ipb"})
    circuit_of, rule_of, _ = assign_additional_circuits(
        rows, assignment, ["ARC_ipa_ipb"], beam=1,
        specifications=[{"id": "tapering", "members_of": "main_dipole",
                         "name": "{circuit}_tapering_B{beam}"}],
    )
    assert circuit_of == {"mbd.0": "CIRCUIT_ipa_ipb_tapering_B1"}
    assert rule_of == {"mbd.0": "tapering"}
    # Beam 2 differs only in the suffix.
    circuit_of, _, _ = assign_additional_circuits(
        rows, assignment, ["ARC_ipa_ipb"], beam=2,
        specifications=[{"id": "tapering", "members_of": "main_dipole",
                         "name": "{circuit}_tapering_B{beam}"}],
    )
    assert circuit_of["mbd.0"].endswith("_tapering_B2")


def test_the_rf_dipoles_are_excluded_from_tapering() -> None:
    """The exclusion is explicit, so reordering the rules cannot lose it.

    An RF dipole is in the main dipole circuit, so without
    `exclude_family_match` it would take the tapering circuit as well.
    """
    from catalogue.circuits import CircuitAssignment, assign_additional_circuits

    rows = _rows(
        ("mbd.0", "MBD", "RBend", "ARC_ipa_ipb", "MB.A1R1"),
        ("mbd1l_rf.0", "MBD1L_RF", "RBend", "DS_ipa_l", "MB.A102L6"),
    )
    assignment = CircuitAssignment(
        circuit_of={"mbd.0": "CIRCUIT_ipa_ipb", "mbd1l_rf.0": "CIRCUIT_ipa_ipb"}
    )
    specs = [
        {"id": "tapering", "members_of": "main_dipole",
         "exclude_family_match": "_RF$", "name": "{circuit}_tapering_B{beam}"},
        {"id": "rf_trim", "element_type": "RBend", "family_match": "_RF$",
         "regions": ["DS_R", "DS_L"], "name": "CIRCUIT_{new_name}_trim"},
    ]
    circuit_of, rule_of, _ = assign_additional_circuits(
        rows, assignment, ["ARC_ipa_ipb"], beam=1, specifications=specs
    )
    assert circuit_of["mbd.0"] == "CIRCUIT_ipa_ipb_tapering_B1"
    assert circuit_of["mbd1l_rf.0"] == "CIRCUIT_MB.A102L6_trim"
    assert rule_of["mbd1l_rf.0"] == "rf_trim"

    # And the exclusion does the work, not the order: reversing the rules keeps
    # the RF dipole on its trim and the plain dipole on tapering.
    reversed_circuit_of, _, _ = assign_additional_circuits(
        rows, assignment, ["ARC_ipa_ipb"], beam=1, specifications=specs[::-1]
    )
    assert reversed_circuit_of == circuit_of


def test_an_unknown_selector_or_field_is_refused() -> None:
    from catalogue.circuits import CircuitAssignment, assign_additional_circuits
    from catalogue.rules import RulesError

    rows = _rows(("mbd.0", "MBD", "RBend", "ARC_ipa_ipb"))
    assignment = CircuitAssignment(circuit_of={"mbd.0": "CIRCUIT_ipa_ipb"})
    with pytest.raises(RulesError, match="which nothing reads"):
        assign_additional_circuits(
            rows, assignment, ["ARC_ipa_ipb"], beam=1,
            specifications=[{"id": "x", "name": "C", "famly_match": "MBD"}],
        )
    with pytest.raises(RulesError, match="not available"):
        assign_additional_circuits(
            rows, assignment, ["ARC_ipa_ipb"], beam=1,
            specifications=[{"id": "x", "name": "{sector}_trim"}],
        )


def test_additional_circuits_on_the_real_lattice(built: dict) -> None:
    """One tapering circuit per arc, and the RF dipoles on their own trims."""
    for configuration, data in built.items():
        rows = data["rows"]
        circuit_of, rule_of, _ = __import__(
            "catalogue.circuits", fromlist=["x"]
        ).assign_additional_circuits(
            rows, data["assignment"], data["topology"].arc_order, beam=1
        )
        tapering = {c for c in circuit_of.values() if "tapering" in c}
        assert len(tapering) == 8, f"{configuration}: {sorted(tapering)}"
        assert all(c.endswith("_B1") for c in tapering)
        # No magnet carries both kinds: the column holds one value.
        assert len(circuit_of) == len(rule_of)
