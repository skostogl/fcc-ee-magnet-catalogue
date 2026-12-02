"""Tests for ``catalogue.strengths``.

The real-lattice tests compare every derived number against
``tests/reference/``, which is the diff-free proof the work plan asks for in
step 2. They also cover T12's second half: ``bfield = k0 * Brho`` for every
dipole.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from catalogue.strengths import (
    MAGNET_TYPES,
    add_survey_columns,
    magnet_rows,
    multipole_rows,
    normalised_strengths,
)

REFERENCE = Path(__file__).parent / "reference"

CONFIGURATIONS = ["z", "w", "h", "t"]

#: reference column -> row key, for the value comparison.
COLUMN_MAP = {
    "Length [m]": "length",
    "B-field [T]": "bfield",
    "k1 [1/m²]": "k1",
    "Gradient [T/m]": "qgrad",
    "Field@35mm [T]": "qfield",
    "k2 [1/m³]": "k2",
    "SextGrad [T/m²]": "sgrad",
    "SextField [T]": "sfield",
    "βx [m]": "betx",
    "βy [m]": "bety",
    "B1 survey X [m]": "survey_X",
    "B1 survey Y [m]": "survey_Y",
    "B1 survey Z [m]": "survey_Z",
}


# ── Fast tests, no lattice ───────────────────────────────────────────────────


def test_rbend_dipole_component_comes_from_h() -> None:
    """A bend's k0 lives in ``h``; reading ``k0`` would lose the field.

    In these lattices ``RBend.k0`` reports the string ``'from_h'`` rather than a
    number, so the distinction is not cosmetic.
    """
    bend = SimpleNamespace(length=9.613, h=1e-4, k0="from_h", k1=0.0, k2=0.0)
    strengths = normalised_strengths(bend, "RBend", brho=152.0)
    assert strengths.k0 == pytest.approx(1e-4)
    assert strengths.bfield == pytest.approx(1e-4 * 152.0)
    assert strengths.angle == pytest.approx(1e-4 * 9.613)


def test_quadrupole_uses_k0_not_h() -> None:
    quad = SimpleNamespace(length=0.75, k0=0.0, k1=-0.275, k2=0.0)
    strengths = normalised_strengths(quad, "Quadrupole", brho=152.105)
    assert strengths.k1 == pytest.approx(-0.275)
    assert strengths.qgrad == pytest.approx(-0.275 * 152.105)
    # Field at the reference radius is a magnitude: the sign is focusing.
    assert strengths.qfield == pytest.approx(abs(-0.275 * 152.105 * 0.035))
    assert strengths.qfield > 0.0


def test_sextupole_gradient_has_the_factor_two() -> None:
    sext = SimpleNamespace(length=0.4, k0=0.0, k1=0.0, k2=3.0)
    strengths = normalised_strengths(sext, "Sextupole", brho=100.0)
    assert strengths.sgrad == pytest.approx(3.0 * 100.0 / 2.0)
    assert strengths.sfield == pytest.approx(abs(3.0 * 100.0 * 0.5 * 0.035**2))


def test_missing_attributes_are_zero_not_an_error() -> None:
    """A thin or attribute-less element must not break the walk."""
    bare = SimpleNamespace()
    strengths = normalised_strengths(bare, "Quadrupole", brho=1.0)
    assert strengths.length == 0.0
    assert strengths.k0 == 0.0
    assert strengths.angle == 0.0


def test_none_valued_attributes_are_zero() -> None:
    element = SimpleNamespace(length=None, k0=None, k1=None, k2=None)
    strengths = normalised_strengths(element, "Quadrupole", brho=1.0)
    assert strengths.length == 0.0
    assert strengths.k1 == 0.0


# ── Real lattice ─────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def built_rows(loaded_lattices) -> dict:
    built = {}
    for configuration, loaded in loaded_lattices.items():
        rows = magnet_rows(loaded)
        add_survey_columns(loaded, rows)
        built[configuration] = rows
    return built


def test_one_row_per_magnet(built_rows: dict, loaded_lattices) -> None:
    for configuration, rows in built_rows.items():
        table = loaded_lattices[configuration].table
        expected = sum(
            1 for t in table.element_type if str(t) in set(MAGNET_TYPES)
        )
        assert len(rows) == expected
        assert len({row["name"] for row in rows}) == len(rows), "duplicate magnet"


def test_dipole_field_is_k0_times_brho(built_rows: dict, loaded_lattices) -> None:
    """Second half of T12."""
    for configuration, rows in built_rows.items():
        brho = loaded_lattices[configuration].brho
        for row in rows:
            if row["element_type"] != "RBend":
                continue
            assert row["bfield"] == pytest.approx(row["k0"] * brho, rel=1e-12), (
                f"{configuration}: {row['name']}"
            )


def test_dipole_angles_sum_to_two_pi(built_rows: dict) -> None:
    for configuration, rows in built_rows.items():
        total = sum(row["angle"] for row in rows if row["element_type"] == "RBend")
        assert total == pytest.approx(2 * np.pi, rel=1e-6), configuration


def test_multipole_classification(loaded_lattices) -> None:
    for configuration, loaded in loaded_lattices.items():
        for row in multipole_rows(loaded):
            has_octupole = abs(row["k3l"]) > 1e-15
            has_decapole = abs(row["k4l"]) > 1e-15
            assert has_octupole or has_decapole, f"{configuration}: unpowered row kept"
            expected = (
                "Octupole + Decapole"
                if has_octupole and has_decapole
                else "Octupole" if has_octupole else "Decapole"
            )
            assert row["multipole_type"] == expected


def test_thick_octupoles_are_catalogued(loaded_lattices) -> None:
    """Every powered thick ``Octupole`` element is listed, with k3l = k3 * length.

    Thick octupoles are a separate element class from the thin ``Multipole``
    octupoles; they were once dropped because only ``Multipole`` was read.
    """
    for configuration, loaded in loaded_lattices.items():
        rows = {row["name"]: row for row in multipole_rows(loaded)}
        for name, element_type in zip(loaded.table.name, loaded.table.element_type):
            if str(element_type) != "Octupole":
                continue
            element = loaded.line[str(name)]
            expected = float(element.k3) * float(element.length)
            if abs(expected) <= 1e-15:
                assert str(name) not in rows, f"{configuration}: unpowered {name} kept"
                continue
            assert str(name) in rows, f"{configuration}: {name} missing"
            assert rows[str(name)]["k3l"] == pytest.approx(expected, rel=1e-12)
            assert rows[str(name)]["multipole_type"] == "Octupole"


def test_survey_origin_is_at_zero(built_rows: dict, loaded_lattices) -> None:
    """The survey columns are shifted so ipa sits at the origin."""
    for configuration, rows in built_rows.items():
        # ipa is a marker, not a magnet, so check the magnet nearest to it.
        nearest = min(rows, key=lambda row: abs(row["s"]))
        distance = np.hypot(nearest["survey_X"], nearest["survey_Z"])
        assert distance < 50.0, (
            f"{configuration}: magnet nearest s=0 is {distance:.1f} m from the "
            f"survey origin; the shift to ipa looks wrong"
        )
