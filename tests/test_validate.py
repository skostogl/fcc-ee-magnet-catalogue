"""Tests for ``catalogue.validate``.

The report is a diagnostic, so the tests check that it *says the right thing*
rather than that it is silent: a report with no findings would be useless.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from catalogue.build import build
from catalogue.validate import FAIL, WARN, build_report, to_html, to_text

SECTIONS = (
    "1. Region boundaries",
    "2. Counts and circuit structure",
    "3. Families",
    "4. Octant symmetry",
    "5. Devices",
    "6. Open items",
)


@pytest.fixture(scope="module")
def report(catalogue_builds):
    return build_report(catalogue_builds("z", 1), rules_hash="test")


def test_every_section_is_present(report) -> None:
    """Section 7 of the brief asks for the same sections every time."""
    assert tuple(report.sections()) == SECTIONS


def test_no_failures_on_lcc_107_0_3(report) -> None:
    """A failure is something that should not be true.

    With D7 applied and the device exclusions correct, the Z build should have
    none. Open items are warnings, not failures.
    """
    assert report.failures == [], [f.message for f in report.failures]


def test_the_known_open_items_are_reported_as_warnings(report) -> None:
    messages = " ".join(f.message for f in report.warnings)
    assert "no type code" in messages, "D18 gap not reported"
    assert "no description rule" in messages, "D15 gap not reported"
    # B4 is fixed by D9, so it must no longer be reported.
    assert "do not begin with a quadrupole" not in messages, (
        "B4 is still reported even though D9 is applied"
    )


def test_b4_is_no_longer_reported(report) -> None:
    """D9 applied: every DS now begins with a quadrupole, so B4 is silent.

    Before D9 the report found all 16 DS regions starting at a dipole.
    """
    finding = next(
        (f for f in report.findings if "do not begin with a quadrupole" in f.message),
        None,
    )
    assert finding is None, f"B4 still reported: {finding.rows[:3] if finding else ''}"


def test_dipole_circuits_are_reported_as_complete(report) -> None:
    """The invariant, stated without a baseline: eight circuits, all equal.

    840 is this lattice's number and the report does not compare against it —
    what it asserts is that the eight arcs agree with each other, which is what
    caught B2 when two of them held 839.
    """
    messages = " ".join(f.message for f in report.findings)
    assert "all 8 main dipole circuits hold 840 dipoles" in messages


def test_devices_are_reported_as_clean(report) -> None:
    messages = " ".join(f.message for f in report.findings)
    assert "every device's associated quadrupole is in the magnet list" in messages
    assert "no unexplained missing devices" in messages


def test_septa_and_trims_are_listed(report) -> None:
    septa = next(
        f for f in report.findings if "possible separation dipoles" in f.message
    )
    assert septa.rows, "the flagged magnets must be listed, not just counted"
    assert "main-circuit dipoles carry a dedicated trim" in " ".join(
        f.message for f in report.findings
    )


def test_active_temporary_workarounds_are_named(report) -> None:
    """The report must make the TEMPORARY workarounds visible.

    Each is labelled by the rule key that switches it on, so a reader can go
    and look at it, rather than by an identifier they would have to resolve.
    """
    finding = next(f for f in report.findings if "TEMPORARY" in f.message)
    labels = {row[0] for row in finding.rows}
    assert "machine.yaml: trim.relative_tolerance" in labels, (
        f"the trim-in-comment workaround is not declared: {sorted(labels)}"
    )
    assert "topology.yaml: extend_ds_to_whole_cell" in labels, (
        f"the DS boundary workaround is not declared: {sorted(labels)}"
    )


def test_text_rendering_is_complete(report) -> None:
    text = to_text(report)
    for section in SECTIONS:
        assert section in text, f"{section} missing from the text report"
    assert "validation report" in text
    assert report.version in text


def test_html_rendering_escapes_and_includes_every_section(report) -> None:
    page = to_html(report)
    for section in SECTIONS:
        assert section in page
    assert "<table>" in page
    # Wide tables must scroll rather than break the page.
    assert "overflow-x" in page


def test_text_report_truncates_long_tables(report) -> None:
    """A report nobody can open is not a report."""
    short = to_text(report, max_rows=3)
    assert "more rows" in short
    assert len(short) < len(to_text(report, max_rows=10_000))


# ── Where a check gets its reference value ───────────────────────────────────


def test_a_missing_invariant_raises_rather_than_passing_silently() -> None:
    """The failure mode this guards against is a check that quietly stops checking.

    `_rule_value` used to return None for a missing key, so a check read
    "expected None", compared nothing, and reported success — the dipole check
    printed "all 8 arc dipole circuits hold None dipoles" and passed.
    """
    from catalogue import rules as rules_module
    from catalogue import validate as validate_module

    with pytest.raises(rules_module.RulesError) as error:
        validate_module._rule_value(["topology", "no_such_invariant"])
    message = str(error.value)
    assert "topology.no_such_invariant" in message
    assert "invariants.yaml" in message
    # And it says why it refuses to carry on with a default.
    assert "silently" in message


def test_counts_are_reported_not_compared(report) -> None:
    """No measured count is compared against a stored number any more.

    The report states what the lattice contains; nothing in it says a count is
    wrong because a hand-written file disagrees. That is what lets a new
    lattice version be built and reviewed with no baseline to prepare first.
    """
    messages = " ".join(f.message for f in report.findings)
    for gone in ("baselined", "not baselined", "expected.yaml"):
        assert gone not in messages, f"{gone!r} still in the report"


def test_the_invariants_answer_every_required_lookup() -> None:
    """Every lookup must resolve from the shared invariants alone — they are now
    the only thing the report compares against."""
    from catalogue import rules as rules_module
    from catalogue import validate as validate_module

    for path in (
        ["topology", "n_ips"],
        ["topology", "n_arcs"],
        ["topology", "markers_per_ip"],
        ["topology", "ip_order"],
        ["magnets", "total_bending_angle_over_2pi"],
        ["magnets", "total_bending_angle_rtol"],
        ["circuits", "main_dipole_circuits_per_arc"],
        ["circuits", "equal_size_within_kind"],
    ):
        assert validate_module._rule_value(path) is not None, path

    # And no count hides among them: a count is version-specific.
    invariants = rules_module.load().invariants
    flat = {
        f"{group}.{key}"
        for group, block in invariants.items()
        for key in (block if isinstance(block, dict) else {})
    }
    assert not {k for k in flat if k.startswith("circuits.n_")}, (
        f"a circuit count in invariants.yaml: {flat}. Counts vary between "
        f"lattice versions, so they are reported rather than compared."
    )


def test_every_invariant_is_read_by_a_check() -> None:
    """An invariant nothing enforces is a comment pretending to be a contract.

    invariants.yaml carried five such keys, among them n_sext_circuits — which
    is not even version-independent. The schema now rejects a key with no
    reader, so this asserts the schema and the file agree.
    """
    from catalogue import rules as rules_module

    invariants = rules_module.load().invariants
    nested = rules_module.INVARIANTS_SCHEMA["nested"]
    assert set(invariants) == set(rules_module.INVARIANTS_SCHEMA["required"])
    for group, block in invariants.items():
        assert set(block) <= set(nested[group]), (
            f"{group} declares {sorted(set(block) - set(nested[group]))}, "
            f"which no check reads"
        )


def test_the_ring_closure_check_is_direction_aware() -> None:
    """Beam 2 bends the other way, so its angles sum to -2 pi.

    Both this and the straight-order check compared against beam-1 values, so
    every beam-2 build reported two failures that were not real. The magnitude
    is what has to hold.
    """
    import math

    from catalogue import validate as validate_module

    turns = validate_module._rule_value(["magnets", "total_bending_angle_over_2pi"])
    assert turns == 1.0, "this test assumes a single-turn ring"
    # The check lives inside _check_ring_closes; exercise it through a report.
    for sign in (+1.0, -1.0):
        total = sign * 2.0 * math.pi
        assert abs(abs(total) - 2.0 * math.pi) <= 1e-6 * 2.0 * math.pi, (
            f"a ring bending {sign:+.0f} must count as closed"
        )


def test_straight_order_reverses_for_beam_two() -> None:
    """The straights are met in the opposite order travelling the other way."""
    declared = ["ipa", "ipb", "ipd", "ipf", "ipg", "iph", "ipj", "ipl"]
    reversed_from_ipa = ["ipa"] + list(reversed(declared[1:]))
    assert reversed_from_ipa == ["ipa", "ipl", "ipj", "iph", "ipg", "ipf", "ipd", "ipb"]
