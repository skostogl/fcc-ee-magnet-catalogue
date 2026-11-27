"""T14: the beam-2 hardware columns (D4).

Needs a lattice that ships both beams, so these skip on the ``LCC_*`` tags,
which carry beam 1 only. On a ``dev/*`` branch they exercise the geometric
match.

The strongest check here is **reciprocity**: build beam 1, build beam 2, and the
pairing should agree. Nothing in the matcher enforces that — each build
interpolates the *other* beam's trajectory independently — so agreement is
evidence the match is finding real twin-aperture partners rather than merely
nearby points.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from catalogue.beams import (
    PARTNER_COLUMNS,
    NO_PARTNER,
    assert_one_to_one,
    blank_partner_columns,
)
from catalogue.build import build
from catalogue.lattice import LatticeError, resolve_layout


@pytest.fixture(scope="module")
def both_beams(acc_models_root: Path, catalogue_builds) -> dict:
    try:
        resolve_layout(acc_models_root / "lattices", "z", beam=2)
    except LatticeError:
        pytest.skip(
            "no beam-2 lattice in this checkout; the LCC_* tags ship beam 1 only"
        )
    return {beam: catalogue_builds("z", beam) for beam in (1, 2)}


# ── Fast tests, no lattice ───────────────────────────────────────────────────


def test_blank_columns_are_present_without_a_partner() -> None:
    """D4: the columns exist either way, so a consumer never branches."""
    rows = [{"name": "a"}, {"name": "b"}]
    blank_partner_columns(rows)
    for row in rows:
        for column in PARTNER_COLUMNS:
            assert column in row
        assert row["partner_status"] == NO_PARTNER
        assert row["partner_name"] == ""


def test_one_to_one_check_detects_a_duplicate() -> None:
    """A duplicated partner means separations reported against the wrong magnet."""
    rows = [
        {"name": "a", "partner_status": "OK", "partner_name": "x"},
        {"name": "b", "partner_status": "OK", "partner_name": "x"},
    ]
    with pytest.raises(RuntimeError, match="matched more than once"):
        assert_one_to_one(rows)

    rows[1]["partner_name"] = "y"
    assert_one_to_one(rows) is None

    # A rejected match may repeat; only accepted ones must be unique.
    rows.append({"name": "c", "partner_status": "NO MATCH WITHIN 0.25 m", "partner_name": ""})
    assert_one_to_one(rows) is None


# ── Real lattice, both beams ─────────────────────────────────────────────────


def test_both_beams_build(both_beams: dict) -> None:
    for beam, catalogue in both_beams.items():
        assert len(catalogue.magnets) > 10000, beam
        assert catalogue.beam == beam


def test_partner_columns_are_filled(both_beams: dict) -> None:
    for beam, catalogue in both_beams.items():
        magnets = catalogue.magnets
        matched = magnets[magnets["partner_status"] == "OK"]
        assert len(matched) > 0.9 * len(magnets), (
            f"beam {beam}: only {len(matched)}/{len(magnets)} matched"
        )
        for column in ("partner_name", "sep_h", "sep_v", "sep_3d"):
            assert matched[column].notna().all(), f"beam {beam}: {column} has gaps"
        assert (matched["partner_source"] == "lattice").all(), (
            f"beam {beam}: partner_source should record where the match came from"
        )


def test_the_match_is_one_to_one(both_beams: dict) -> None:
    """T14. ``build`` already asserts this; checked again on the table."""
    for beam, catalogue in both_beams.items():
        magnets = catalogue.magnets
        accepted = magnets[magnets["partner_status"] == "OK"]["partner_name"]
        duplicated = accepted[accepted.duplicated(keep=False)]
        assert duplicated.empty, (
            f"beam {beam}: {duplicated.nunique()} partners matched twice, "
            f"e.g. {sorted(duplicated.unique())[:5]}"
        )


def test_separations_are_physical(both_beams: dict) -> None:
    """Arc magnets sit at the twin-aperture spacing, coplanar.

    Measured on dev/LCC_107.0.2 z: the arc dipoles are 0.35 m apart
    horizontally and zero to floating point vertically. These are properties of
    the machine, not of the code, so they are a real check on the match.
    """
    for beam, catalogue in both_beams.items():
        magnets = catalogue.magnets
        arcs = magnets[
            (magnets["partner_status"] == "OK")
            & (magnets["family"] == "MBD")
            & magnets["region"].astype(str).str.startswith("ARC")
        ]
        assert len(arcs) > 1000, f"beam {beam}: only {len(arcs)} arc dipoles matched"
        assert arcs["sep_h"].median() == pytest.approx(0.35, abs=5e-3), (
            f"beam {beam}: arc separation {arcs['sep_h'].median()} is not the "
            f"twin-aperture spacing"
        )
        assert arcs["sep_v"].abs().max() < 1e-9, (
            f"beam {beam}: arc beams should be coplanar, got "
            f"{arcs['sep_v'].abs().max()}"
        )
        # 3D separation can never be smaller than either projection.
        assert (
            arcs["sep_3d"] >= arcs["sep_h"] - 1e-9
        ).all(), f"beam {beam}: 3D separation below its horizontal component"


def test_the_pairing_is_reciprocal(both_beams: dict) -> None:
    """The independent check: A->B from one build, B->A from the other.

    Nothing enforces this. Each build interpolates the other beam's trajectory
    separately, so agreement is evidence the match finds real partners rather
    than merely nearby points. Measured 99.8% on dev/LCC_107.0.2 z; the
    exceptions are in the experimental insertions, where the two beams' element
    sets genuinely differ.
    """
    forward = {
        row["name"]: row["partner_name"]
        for row in both_beams[1].magnets.to_dict("records")
        if row["partner_status"] == "OK"
    }
    backward = {
        row["name"]: row["partner_name"]
        for row in both_beams[2].magnets.to_dict("records")
        if row["partner_status"] == "OK"
    }
    assert forward and backward

    reciprocal = [a for a, b in forward.items() if backward.get(b) == a]
    fraction = len(reciprocal) / len(forward)
    assert fraction > 0.99, (
        f"only {fraction:.1%} of matches are reciprocal "
        f"({len(reciprocal)}/{len(forward)}); the match may be picking nearby "
        f"points rather than counterparts"
    )


def test_separations_agree_between_the_two_builds(both_beams: dict) -> None:
    """A reciprocal pair must report the same distance from either side.

    Each build evaluates the geometry from the opposite end, so this is a
    numerical consistency check on the interpolation rather than a tautology.
    """
    forward = {
        row["name"]: (row["partner_name"], row["sep_3d"])
        for row in both_beams[1].magnets.to_dict("records")
        if row["partner_status"] == "OK"
    }
    backward = {
        row["name"]: (row["partner_name"], row["sep_3d"])
        for row in both_beams[2].magnets.to_dict("records")
        if row["partner_status"] == "OK"
    }

    differences = [
        abs(separation - backward[partner][1])
        for name, (partner, separation) in forward.items()
        if backward.get(partner, (None,))[0] == name
    ]
    assert differences, "no reciprocal pair to compare"
    worst = max(differences)
    assert worst < 1e-3, (
        f"separations disagree between the two builds by up to {worst:.2e} m; "
        f"the two interpolations are not consistent"
    )


def test_unmatched_magnets_are_named_not_silent(both_beams: dict) -> None:
    """An unmatched magnet must say so.

    This is the invariant half: whatever the lattice looks like, a magnet with
    no partner carries a status explaining that and names no partner. Where
    such magnets are is a property of the lattice and is checked separately.
    """
    for beam, catalogue in both_beams.items():
        magnets = catalogue.magnets
        unmatched = magnets[magnets["partner_status"] != "OK"]
        assert (unmatched["partner_status"].astype(str).str.len() > 0).all(), (
            f"beam {beam}: an unmatched magnet has no status"
        )
        assert (unmatched["partner_name"].fillna("") == "").all(), (
            f"beam {beam}: an unmatched magnet still names a partner"
        )
        assert (unmatched["region"].astype(str).str.len() > 0).all(), (
            f"beam {beam}: an unmatched magnet has no region"
        )
