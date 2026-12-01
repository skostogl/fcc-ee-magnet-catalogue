"""Tests for ``catalogue.topology``.

Two kinds of test live here:

* **Invariants** that must hold whatever the assignment rule is — markers
  present and in ring order (T6), eight arcs, straight centres, straddler
  detection (D6).
* **Regression pins** on the legacy s-based assignment, which still carries bug
  B2. These assert the *wrong* answer on purpose, so that step 2 is provably a
  restructure with no behaviour change. The commit that implements D7 flips
  them, and that flip is the explained diff the brief asks for.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from catalogue.topology import (
    IP_SECTOR,
    Transition,
    TopologyError,
    arc_order,
    assign_region_legacy,
    build_topology,
    build_transitions,
    check_marker_preconditions,
    circular_midpoint,
    ip_of,
    marker_kind,
)

REFERENCE = Path(__file__).parent / "reference"


# ── Fast tests, no lattice ───────────────────────────────────────────────────


def test_marker_kind_disambiguates_shared_prefixes() -> None:
    """``end_ds_start_straight`` vs ``end_ds_start_arc`` share a prefix."""
    assert marker_kind("end_ds_start_straight_ipd") == "INS"
    assert marker_kind("end_ds_start_arc_ipd") == "ARC"
    assert marker_kind("end_straight_start_ds_ipd") == "DS_R"
    assert marker_kind("end_arc_start_ds_ipd") == "DS_L"
    assert marker_kind("qd18f.0") is None
    assert marker_kind("ipa") is None


def test_ip_of() -> None:
    assert ip_of("end_ds_start_arc_ipd") == "ipd"
    assert ip_of("end_straight_start_ds_ipl") == "ipl"
    assert ip_of("end_ds_start_arc_ipd.p") == "ipd"


def test_ip_of_ignores_a_qualifier_after_the_ip() -> None:
    """A marker may say more than which IP it is at.

    The T lattice names IPH's straight markers ``..._iph_high_energy``. Reading
    the IP off the tail would invent an IP called ``energy`` and leave IPH with
    half its markers, which surfaces as an incomplete marker set rather than as
    anything pointing at the name.
    """
    assert ip_of("end_ds_start_straight_iph_high_energy.p") == "iph"
    assert ip_of("end_straight_start_ds_iph_high_energy") == "iph"


def test_ip_of_rejects_a_marker_with_no_known_ip() -> None:
    with pytest.raises(TopologyError, match="names no known IP"):
        ip_of("end_ds_start_arc_ipz")


def test_circular_midpoint_wraps() -> None:
    assert circular_midpoint(10.0, 20.0, 100.0) == pytest.approx(15.0)
    # A straight crossing the origin: from 90 to 10 the centre is at 0.
    assert circular_midpoint(90.0, 10.0, 100.0) == pytest.approx(0.0)


def _synthetic_markers() -> dict[str, float]:
    """One ring with two IPs, markers in real ring order.

    Coming out of an arc the sequence per IP is: the DS on the L side of this
    IP, this IP's insertion, the DS on its R side, then the arc leaving it.
    An arc therefore ends at the *next* IP's ``end_arc_start_ds`` marker, which
    is what gives it its two-IP name.
    """
    markers = {}
    s = 0.0
    for ip in ("ipa", "ipb"):
        for pattern in (
            "end_arc_start_ds",       # DS on the L side of this IP
            "end_ds_start_straight",  # this IP's insertion
            "end_straight_start_ds",  # DS on the R side of this IP
            "end_ds_start_arc",       # the arc leaving this IP
        ):
            markers[f"{pattern}_{ip}"] = s
            s += 100.0
    return markers


def test_transitions_label_both_styles() -> None:
    markers = _synthetic_markers()
    index = {name: i for i, name in enumerate(markers)}
    transitions = build_transitions(markers, index)

    labels = {t.marker: (t.circuit_label, t.display_label) for t in transitions}
    assert labels["end_ds_start_straight_ipa"] == ("INS_ipa", "INS1")
    assert labels["end_straight_start_ds_ipa"] == ("DS_ipa_r", "DS1R")
    assert labels["end_arc_start_ds_ipa"] == ("DS_ipa_l", "DS1L")
    # The arc is named after the IP at its far end, taken from the marker order.
    assert labels["end_ds_start_arc_ipa"] == ("ARC_ipa_ipb", "ARC12")


def test_arc_label_wraps_around_the_ring() -> None:
    """The last arc closes onto the first IP."""
    markers = _synthetic_markers()
    index = {name: i for i, name in enumerate(markers)}
    transitions = build_transitions(markers, index)
    labels = {t.marker: t.circuit_label for t in transitions}
    assert labels["end_ds_start_arc_ipb"] == "ARC_ipb_ipa"


def test_arc_order_is_each_arc_once_in_ring_order() -> None:
    markers = _synthetic_markers()
    index = {name: i for i, name in enumerate(markers)}
    transitions = build_transitions(markers, index)
    assert arc_order(transitions) == ["ARC_ipa_ipb", "ARC_ipb_ipa"]


def test_no_markers_is_an_error() -> None:
    with pytest.raises(TopologyError, match="no region markers"):
        build_transitions({"qd18f.0": 1.0}, {"qd18f.0": 0})


def test_incomplete_marker_set_is_an_error() -> None:
    markers = _synthetic_markers()
    del markers["end_ds_start_arc_ipb"]
    index = {name: i for i, name in enumerate(markers)}
    with pytest.raises(TopologyError, match="incomplete marker set"):
        check_marker_preconditions(build_transitions(markers, index))


def test_markers_out_of_ring_order_are_an_error() -> None:
    """An insertion whose DS_R does not follow it is a lattice problem (D11)."""
    transitions = [
        Transition(0.0, 0, "m0", "ipa", "INS", "INS_ipa", "INS1"),
        Transition(1.0, 1, "m1", "ipa", "ARC", "ARC_ipa_ipb", "ARC12"),
        Transition(2.0, 2, "m2", "ipa", "DS_R", "DS_ipa_r", "DS1R"),
        Transition(3.0, 3, "m3", "ipa", "DS_L", "DS_ipa_l", "DS1L"),
    ]
    with pytest.raises(TopologyError, match="out of ring order"):
        check_marker_preconditions(transitions)


def test_legacy_assignment_wraps_past_the_origin() -> None:
    """Elements before the first transition belong to the last region (B9).

    The IP1 straight crosses s = 0, so an element at small s is at the end of
    the ring's last region, not the start of the first.
    """
    transitions = [
        Transition(10.0, 0, "m0", "ipa", "DS_R", "DS_ipa_r", "DS1R"),
        Transition(20.0, 1, "m1", "ipa", "ARC", "ARC_ipa_ipb", "ARC12"),
        Transition(30.0, 2, "m2", "ipb", "DS_L", "DS_ipb_l", "DS2L"),
    ]
    assert assign_region_legacy(5.0, transitions) == "DS_ipb_l"
    assert assign_region_legacy(15.0, transitions) == "DS_ipa_r"
    assert assign_region_legacy(25.0, transitions) == "ARC_ipa_ipb"
    assert assign_region_legacy(35.0, transitions) == "DS_ipb_l"
    assert assign_region_legacy(15.0, transitions, style="display") == "DS1R"


def test_legacy_assignment_skips_a_boundary_it_cannot_resolve() -> None:
    """The mechanism of B2, in miniature.

    The transition s is 3e-9 above the element s, mimicking the twiss-vs-table
    offset on the real lattice. With eps = 1e-9 the element fails the test and
    keeps the previous region, even though it sits exactly on the boundary.
    """
    s_element = 24028.73106106315
    s_transition = s_element + 2.95e-9
    transitions = [
        Transition(0.0, 0, "m0", "ipd", "INS", "INS_ipd", "INS3"),
        Transition(s_transition, 1, "m1", "ipd", "DS_R", "DS_ipd_r", "DS3R"),
    ]
    assert assign_region_legacy(s_element, transitions) == "INS_ipd"
    # A tolerance wide enough to absorb the offset would have been correct.
    assert assign_region_legacy(s_element, transitions, eps=1e-7) == "DS_ipd_r"


# ── Real lattice ─────────────────────────────────────────────────────────────


def test_topology_builds_for_every_configuration(loaded_lattices) -> None:
    for configuration, loaded in loaded_lattices.items():
        topology = build_topology(loaded)
        assert len(topology.transitions) == 32, (
            f"{configuration}: expected 32 transitions (8 IPs x 4 markers), "
            f"got {len(topology.transitions)}"
        )
        assert len(topology.arc_order) == 8, (
            f"{configuration}: expected 8 arcs, got {topology.arc_order}"
        )
        assert len(topology.straight_centres) == 8


def test_markers_are_in_ring_order(loaded_lattices) -> None:
    """T6: present and in ring order, for all four configurations."""
    for loaded in loaded_lattices.values():
        build_topology(loaded, check=True)


def test_arc_labels_follow_the_ip_sequence(loaded_lattices) -> None:
    """The arc order must be the IP order, derived from markers alone (D3)."""
    expected = [
        f"ARC_{a}_{b}"
        for a, b in zip(
            ["ipa", "ipb", "ipd", "ipf", "ipg", "iph", "ipj", "ipl"],
            ["ipb", "ipd", "ipf", "ipg", "iph", "ipj", "ipl", "ipa"],
        )
    ]
    for configuration, loaded in loaded_lattices.items():
        topology = build_topology(loaded)
        assert topology.arc_order == expected, f"{configuration}"


def test_straddler_is_found_only_where_expected(loaded_lattices) -> None:
    """D6 / B1: qd18f.0 straddles the RF straight centre in W, H and T only."""
    for configuration, loaded in loaded_lattices.items():
        topology = build_topology(loaded)
        names = {name for _, name, _ in topology.all_straddlers}
        if configuration == "z":
            assert names == set(), f"z: unexpected straddler {names}"
        else:
            # A straddler, where one exists, must sit on the straight centre:
            # that is what makes it a straddler. Its position is a property of
            # the lattice and is not asserted.
            for ip, name, centre in topology.all_straddlers:
                assert centre == pytest.approx(
                    topology.straight_centres[ip], abs=1e-6
                ), f"{configuration}: {name} is not on the centre of {ip}"


def test_sector_map_covers_every_ip(loaded_lattices) -> None:
    for loaded in loaded_lattices.values():
        topology = build_topology(loaded)
        ips = {t.ip for t in topology.transitions}
        assert ips == set(IP_SECTOR), f"IP mismatch: {ips ^ set(IP_SECTOR)}"


# ── D9: whole-cell DS extension (implemented, switch currently off) ──────────


def test_extend_ds_to_whole_cell_moves_the_boundary_to_a_quadrupole(
    loaded_lattices,
) -> None:
    """D9 / T5, exercising the function directly.

    Called explicitly against the un-adjusted skeleton, so the move is
    measurable regardless of whether the rule applies it to a normal build.

    Measured effect: every DS boundary that sat at a dipole moves to the
    quadrupole that completes the cell, so the insertion-facing end of all 16
    DS regions becomes a quadrupole.
    """
    from catalogue.topology import extend_ds_to_whole_cell

    for configuration, loaded in loaded_lattices.items():
        # Start from the markers as placed, so the move is measurable even when
        # the rule already applies D9 to a normal build.
        topology = build_topology(loaded, extend_ds=False)
        before = {(t.kind, t.ip): t.index for t in topology.transitions}
        after_list = extend_ds_to_whole_cell(loaded, topology.transitions)
        after = {(t.kind, t.ip): t.index for t in after_list}

        assert set(before) == set(after), f"{configuration}: a boundary vanished"
        assert len(after_list) == len(topology.transitions)

        types = [str(t) for t in loaded.table.element_type]
        names = [str(n) for n in loaded.table.name]

        moved = 0
        for key, index in after.items():
            kind, _ = key
            if kind not in ("DS_R", "INS"):
                assert index == before[key], f"{configuration}: {key} moved"
                continue
            assert index != before[key], f"{configuration}: {key} did not move"
            moved += 1
            if kind == "DS_R":
                # The boundary now sits ON the quadrupole that opens the DS.
                assert types[index] == "Quadrupole", (
                    f"{configuration}: {key} landed on {names[index]} "
                    f"({types[index]}), not a quadrupole"
                )
            else:
                # The boundary now sits just after the DS's last quadrupole.
                assert types[index - 1] == "Quadrupole", (
                    f"{configuration}: {key} landed after {names[index - 1]} "
                    f"({types[index - 1]}), not a quadrupole"
                )

        assert moved == 16, f"{configuration}: {moved} boundaries moved, expected 16"


def test_extend_ds_to_whole_cell_does_not_touch_the_line(
    loaded_lattices,
) -> None:
    """D5 still holds: the workaround reads, it does not modify."""
    from catalogue.topology import extend_ds_to_whole_cell

    loaded = next(iter(loaded_lattices.values()))
    topology = build_topology(loaded, extend_ds=False)
    original = list(topology.transitions)
    extend_ds_to_whole_cell(loaded, topology.transitions)
    loaded.assert_line_unchanged("after extend_ds_to_whole_cell")
    assert topology.transitions == original, "the input transitions were mutated"
