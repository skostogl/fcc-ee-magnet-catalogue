"""Tests for ``catalogue.lattice``.

Covers the parts of the test plan that this module is responsible for:

* **T3b** the line is unchanged after a build (decision D5, bug B1)
* **T12** total bending angle is 2π
* layout detection for both acc-models file layouts, and a usable error for a
  beam-2 lattice that the ``LCC_*`` tags do not ship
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
)

# ── Fast tests, no lattice ───────────────────────────────────────────────────


def test_family_strips_trailing_index() -> None:
    assert family_of("mbd.1680") == "MBD"
    assert family_of("qd18f.0") == "QD18F"
    assert family_of("mbd1r_rf.2") == "MBD1R_RF"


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


def test_layout_detection_prefers_the_dev_beam1_file(tmp_path: Path) -> None:
    """When both layouts are present the per-beam file wins.

    The dev/* branches ship both ``fccee_<e>.json`` and the per-beam files; the
    per-beam one is the one whose beam is unambiguous.
    """
    root = tmp_path / "lattices" / "z"
    root.mkdir(parents=True)
    (root / "fccee_z.json").touch()
    (root / "fccee_z_beam_1_positrons.json").touch()

    layout = resolve_layout(tmp_path / "lattices", "z", beam=1)
    assert layout.source_name == "fccee_z_beam_1_positrons.json"
    assert layout.line_name == "fccee_p_ring"


def test_layout_falls_back_to_the_tagged_layout(tmp_path: Path) -> None:
    root = tmp_path / "lattices" / "t"
    root.mkdir(parents=True)
    (root / "fccee_t.json").touch()

    layout = resolve_layout(tmp_path / "lattices", "t", beam=1)
    assert layout.source_name == "fccee_t.json"
    assert layout.line_name == "fccee_p_ring"


def test_missing_beam2_lattice_explains_itself(tmp_path: Path) -> None:
    """A lattice shipping only beam 1 must explain itself, not just fail.

    The message names what it tried and what it found, so the reader can see
    whether the file is absent or merely named differently. It deliberately
    does not say where beam-2 lattices live: that depends on how acc-models
    publishes a given version, and a stale hint is worse than none.
    """
    root = tmp_path / "lattices" / "z"
    root.mkdir(parents=True)
    (root / "fccee_z.json").touch()

    with pytest.raises(LatticeError) as error:
        resolve_layout(tmp_path / "lattices", "z", beam=2)
    message = str(error.value)
    assert "no beam-2 lattice" in message
    assert "'z'" in message
    assert "Tried" in message, "the message must name what it looked for"
    assert "Present" in message, "and what it found instead"


def test_discover_skips_directories_without_a_lattice(tmp_path: Path) -> None:
    lattices = tmp_path / "lattices"
    (lattices / "z").mkdir(parents=True)
    (lattices / "z" / "fccee_z.json").touch()
    (lattices / "scratch").mkdir()  # no lattice file: must not be reported

    assert discover_configurations(lattices) == ["z"]


def test_discover_requires_the_root(tmp_path: Path) -> None:
    with pytest.raises(LatticeError, match="does not exist"):
        discover_configurations(tmp_path / "absent")


# ── Real lattice ─────────────────────────────────────────────────────────────


def test_every_configuration_is_discovered(acc_models_root: Path) -> None:
    found = discover_configurations(acc_models_root / "lattices")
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
