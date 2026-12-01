"""Tests for ``catalogue.lattice``.

Covers the parts of the test plan that this module is responsible for:

* **T3b** the line is unchanged after a build (decision D5, bug B1)
* **T12** total bending angle is 2π
* layout detection for the single-file lattice, and a usable error for a
  configuration whose strengths are not published
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from catalogue.lattice import (
    LatticeError,
    discover_configurations,
    family_of,
    marker_positions,
    model_from_version,
    read_version,
    resolve_layout,
    strip_beam_suffix,
)

# ── Fast tests, no lattice ───────────────────────────────────────────────────


def test_family_strips_trailing_index() -> None:
    assert family_of("mbd.1680") == "MBD"
    assert family_of("qd18f.0") == "QD18F"
    assert family_of("mbd1r_rf.2") == "MBD1R_RF"


def test_family_strips_the_beam_token_before_the_index() -> None:
    """Both beams share one file, so every element name ends in ``.p``/``.e``.

    The token has to go first. Left in place it becomes the name's tail, the
    running index survives, and every magnet reports a family of its own —
    which silently empties every type-code and description lookup instead of
    failing.
    """
    assert family_of("qd0ar.0.p") == "QD0AR"
    assert family_of("mbd.1680.e") == "MBD"
    assert family_of("mbd1r_rf.2.p") == "MBD1R_RF"
    # xtrack appends a repeat count when one element is used more than once.
    assert family_of("qd18f.0.p::1") == "QD18F"


def test_family_strips_a_declared_qualifier() -> None:
    """A qualifier says where a magnet is; it must not split its family.

    The qualified magnets are the same hardware at the same strength as the
    unqualified ones, so they have to land in the same family or they arrive
    with no type code. Families that really differ are unharmed: their own
    name is still in there once the qualifier is gone.
    """
    qualifiers = ("high_energy",)
    assert family_of("mbd.4131_high_energy.p", qualifiers) == "MBD"
    assert family_of("qf2a.3_high_energy.p", qualifiers) == "QF2A"
    assert family_of("mbd0r_rf.3_high_energy.p", qualifiers) == "MBD0R_RF"
    assert family_of("dqd6g_high_energy.p", qualifiers) == "DQD6G"


def test_family_leaves_an_undeclared_qualifier_alone() -> None:
    """Only declared qualifiers are stripped; nothing is guessed from shape."""
    assert family_of("mbd.4131_high_energy.p") == "MBD.4131_HIGH_ENERGY"
    assert family_of("mbd.4131_low_energy.p", ("high_energy",)) == (
        "MBD.4131_LOW_ENERGY"
    )


def test_a_stripped_qualifier_is_kept_as_a_note() -> None:
    """Stripping must not lose the information, only move it.

    The family is corrected so the magnet is named and described like its
    identical siblings, and what the lattice meant by qualifying it is
    recorded in the comment column instead of being dropped.
    """
    from catalogue.strengths import NAME_QUALIFIERS, qualifier_note

    if not NAME_QUALIFIERS:
        pytest.skip("this rule set declares no name qualifiers")

    qualified = f"mbd.4131_{NAME_QUALIFIERS[0]}.p"
    assert qualifier_note(qualified), "a qualified magnet must carry a note"
    assert qualifier_note("mbd.4131.p") == "", "and an unqualified one must not"


def test_strip_beam_suffix_leaves_other_names_alone() -> None:
    assert strip_beam_suffix("qd0ar.0") == "qd0ar.0"
    assert strip_beam_suffix("ipa") == "ipa"
    assert strip_beam_suffix("end_ds_start_arc_ipa.p") == "end_ds_start_arc_ipa"


def test_family_also_strips_a_digit_with_no_separator() -> None:
    """Documents a quirk of the old definition, kept deliberately.

    The separator in ``[_.]?\\d+$`` is optional, so a trailing digit is removed
    even when it is part of the name rather than a running index. ``vsei1`` and
    ``vsei2`` are two distinct lattice families that therefore share the single
    catalogue family ``VSEI``.

    This is preserved so the step-2 refactor stays diff-free against
    ``tests/reference/``. It is also a reason not to drive circuit membership
    off family names (decision D12): the family is a lossy label.
    """
    assert family_of("vsei1") == "VSEI"
    assert family_of("vsei2") == "VSEI"
    assert family_of("qf13i") == "QF13I"  # trailing letter, nothing stripped


def test_model_from_version() -> None:
    assert model_from_version("LCC_107.0.3") == "LCC_107"
    assert model_from_version("LCC_107.0.0") == "LCC_107"


def test_read_version_requires_the_file(tmp_path: Path) -> None:
    with pytest.raises(LatticeError, match="no VERSION file"):
        read_version(tmp_path)

    (tmp_path / "VERSION").write_text("   \n")
    with pytest.raises(LatticeError, match="is empty"):
        read_version(tmp_path)

    (tmp_path / "VERSION").write_text("LCC_107.0.3\n")
    assert read_version(tmp_path) == "LCC_107.0.3"


def _fake_checkout(root: Path, *configurations: str) -> Path:
    """A checkout with the shared lattice file and one strengths file each."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "fccee.json").touch()
    (root / "strengths").mkdir(exist_ok=True)
    for configuration in configurations:
        (root / "strengths" / f"optics_{configuration}.json").touch()
    return root


def test_both_beams_come_from_the_one_file(tmp_path: Path) -> None:
    """One file holds every energy and both beams, as differently named lines.

    The beam is not in the file name any more, so it has to be read off the
    line name and the element-name suffix instead.
    """
    root = _fake_checkout(tmp_path, "z")

    beam_1 = resolve_layout(root, "z", beam=1)
    beam_2 = resolve_layout(root, "z", beam=2)

    assert beam_1.source_name == beam_2.source_name == "fccee.json"
    assert (beam_1.line_name, beam_1.name_suffix) == ("z_p", ".p")
    assert (beam_2.line_name, beam_2.name_suffix) == ("z_e", ".e")


def test_layout_points_at_the_matching_strengths(tmp_path: Path) -> None:
    """Each configuration's strengths are a separate file, named after it."""
    root = _fake_checkout(tmp_path, "z", "t")

    assert resolve_layout(root, "t", beam=1).optics_path.name == "optics_t.json"
    assert resolve_layout(root, "z", beam=1).optics_path.name == "optics_z.json"


def test_missing_strengths_explains_itself(tmp_path: Path) -> None:
    """An energy whose strengths are unpublished must say so, not just fail.

    The geometry file is shared, so it being present proves nothing about any
    particular energy. The message names the files it wanted and the
    configurations that do exist, which distinguishes "not published yet" from
    "spelled differently".
    """
    root = _fake_checkout(tmp_path, "z")

    with pytest.raises(LatticeError) as error:
        resolve_layout(root, "h", beam=1)
    message = str(error.value)
    assert "'h'" in message
    assert "optics_h.json" in message, "the message must name what it looked for"
    assert "'z'" in message, "and which configurations it did find"


def test_discover_reports_only_published_configurations(tmp_path: Path) -> None:
    root = _fake_checkout(tmp_path, "z")
    (root / "strengths" / "notes.txt").touch()  # not a strengths file

    assert discover_configurations(root) == ["z"]


def test_discover_requires_the_root(tmp_path: Path) -> None:
    with pytest.raises(LatticeError, match="does not exist"):
        discover_configurations(tmp_path / "absent")


# ── Real lattice ─────────────────────────────────────────────────────────────


def test_every_configuration_is_discovered(acc_models_root: Path) -> None:
    found = discover_configurations(acc_models_root)
    assert found, "no configuration found in the checkout"
    assert set(found) <= {"z", "w", "h", "t"}, f"unexpected configuration in {found}"


def test_line_is_unchanged_by_loading(loaded_lattices) -> None:
    """T3b / D5: loading and deriving must leave the line untouched."""
    assert loaded_lattices, "no lattice loaded"
    for configuration, loaded in loaded_lattices.items():
        loaded.assert_line_unchanged(f"after loading {configuration}")


def test_assert_line_unchanged_detects_a_modification(loaded_lattices) -> None:
    """The D5 guard must actually fire; a guard that cannot fail is not a guard.

    The line itself is never modified — only the recorded snapshot is perturbed,
    which is the same comparison from the other side.
    """
    loaded = next(iter(loaded_lattices.values()))
    original = loaded._element_names_at_load
    try:
        loaded._element_names_at_load = original + ("mid_iph",)
        with pytest.raises(LatticeError, match="must not insert, remove"):
            loaded.assert_line_unchanged("deliberate")
    finally:
        loaded._element_names_at_load = original
    loaded.assert_line_unchanged("restored")


def test_total_bending_angle_is_two_pi(loaded_lattices) -> None:
    """T12: the ring closes."""
    for configuration, loaded in loaded_lattices.items():
        table = loaded.line.get_table(attr=True)
        total = float(np.asarray(table["angle"], dtype=float).sum())
        assert total == pytest.approx(2 * np.pi, rel=1e-6), (
            f"{configuration}: total bending angle {total} != 2 pi"
        )


def test_brho_matches_the_reference_momentum(loaded_lattices) -> None:
    for configuration, loaded in loaded_lattices.items():
        particle = loaded.line.particle_ref
        expected = float(particle.p0c[0]) / float(particle.q0) / 299792458.0
        assert loaded.brho == pytest.approx(expected)
        assert loaded.brho > 0.0, f"{configuration}: non-physical rigidity"


def test_markers_are_present(loaded_lattices) -> None:
    """Part of T6: the topology markers the catalogue depends on exist.

    Full ring-order checking belongs to ``topology``; here it is enough that the
    four marker families exist for all eight straights, so a missing-marker
    failure is attributed to the lattice rather than to later logic.
    """
    expected_prefixes = (
        "end_ds_start_straight_",
        "end_straight_start_ds_",
        "end_ds_start_arc_",
        "end_arc_start_ds_",
    )
    for configuration, loaded in loaded_lattices.items():
        markers = marker_positions(loaded)
        assert markers, f"{configuration}: no markers at all"
        for prefix in expected_prefixes:
            matching = [name for name in markers if name.startswith(prefix)]
            assert len(matching) == 8, (
                f"{configuration}: expected 8 {prefix}* markers, "
                f"found {len(matching)}: {sorted(matching)}"
            )


def test_survey_origin_shift_puts_the_origin_at_zero(loaded_lattices) -> None:
    loaded = next(iter(loaded_lattices.values()))
    shifted = loaded.survey_shifted(theta0=15e-3, origin="ipa")
    index = loaded.survey_index(theta0=15e-3)["ipa"]
    for axis in ("X", "Y", "Z"):
        assert shifted[axis][index] == pytest.approx(0.0, abs=1e-9)


def test_survey_origin_must_exist(loaded_lattices) -> None:
    loaded = next(iter(loaded_lattices.values()))
    with pytest.raises(LatticeError, match="survey origin"):
        loaded.survey_shifted(theta0=15e-3, origin="not_an_element")
