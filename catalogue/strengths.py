"""Normalised strengths, fields and gradients, one row per physical magnet.

Everything here is a local conversion between a lattice attribute and an
engineering quantity, using the magnetic rigidity Bρ of the configuration. The
only subtlety is where ``k0`` comes from, which is documented on
:func:`normalised_strengths`.

Conventions follow the old generator so the tables stay comparable:

* positions and optics are taken at the magnet **entrance**;
* a field at a reference radius uses ``r_ref`` from the machine rules
  (35 mm today);
* ``field_rref`` is reported as a magnitude, since its sign is a focusing
  convention rather than a hardware property.

Thin higher-order multipoles (octupoles, decapoles) are listed separately: they
are integrated strengths ``k3l``/``k4l`` on zero-length elements, so a gradient
is not defined for them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

import numpy as np

from catalogue import rules
from catalogue.lattice import LoadedLattice, family_of, strip_beam_suffix

# ─────────────────────────────────────────────────────────────────────────────
# All FCC-ee data below comes from catalogue_rules/<version>/machine.yaml.
# ─────────────────────────────────────────────────────────────────────────────

_RULES = rules.load()

#: Element types that are physical magnets, one catalogue row each.
MAGNET_TYPES: tuple[str, ...] = tuple(_RULES.machine["magnet_types"])

#: Radius at which a field is quoted for quadrupoles and sextupoles [m].
REFERENCE_RADIUS: float = _RULES.machine["reference_radius"]

#: Integrated strength below which a thin multipole counts as unpowered.
MULTIPOLE_ZERO: float = _RULES.machine["multipole_zero"]

#: Survey settings for the geometric columns.
SURVEY_THETA0: float = _RULES.machine["survey"]["theta0"]
SURVEY_ORIGIN: str = _RULES.machine["survey"]["origin"]
SURVEY_BEAM_2_MIRRORED: bool = bool(
    _RULES.machine["survey"].get("beam_2_mirrored", True)
)

#: Trailing name parts that say where a magnet sits, not what it is. Removed
#: before the family is derived, so a magnet in a qualified region joins the
#: family it is identical to instead of forming one of its own. Each carries
#: the note that records the distinction in the comment column.
_QUALIFIER_RULES: tuple[dict[str, str], ...] = tuple(
    _RULES.naming.get("name_qualifiers", ())
)
NAME_QUALIFIERS: tuple[str, ...] = tuple(rule["name"] for rule in _QUALIFIER_RULES)
QUALIFIER_NOTES: dict[str, str] = {
    rule["name"]: rule["note"] for rule in _QUALIFIER_RULES
}


def qualifier_note(name: str) -> str:
    """The note for a qualified element name, or empty when it carries none.

    Stripping a qualifier makes the magnet's family right but loses what the
    lattice was saying by qualifying it, so the reason is put back here. The
    element's own name still carries the qualifier; this makes it legible
    without having to know the naming convention.
    """
    bare = strip_beam_suffix(name)
    for qualifier, note in QUALIFIER_NOTES.items():
        if bare.endswith(f"_{qualifier}"):
            return note
    return ""


def survey_theta0(beam: int, *, theta0: float = SURVEY_THETA0) -> float:
    """Initial survey angle for a beam.

    Beam 2 circulates the other way round the ring and is surveyed from
    ``pi - theta0``, which is what acc-models' own
    ``009_check_survey_ips.py`` does. Surveying beam 2 from ``+theta0`` instead
    produces coordinates that look plausible and are wrong, so this is not a
    detail that can be left to the caller.
    """
    if beam == 2 and SURVEY_BEAM_2_MIRRORED:
        return float(np.pi) - theta0
    return theta0

# ─────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Strengths:
    """Derived magnetic quantities of one magnet."""

    length: float
    k0: float
    k1: float
    k2: float
    angle: float
    bfield: float
    qgrad: float
    qfield: float
    sgrad: float
    sfield: float


def normalised_strengths(
    element: Any,
    element_type: str,
    brho: float,
    reference_radius: float = REFERENCE_RADIUS,
) -> Strengths:
    """Convert one element's lattice attributes into engineering quantities.

    ``k0`` is read from ``h`` for an ``RBend`` and from ``k0`` otherwise. In
    these lattices a bend's dipole component is expressed as the curvature of
    its reference trajectory, and its ``k0`` attribute reports ``'from_h'``
    rather than a number — so reading ``k0`` directly would lose the field.

    Returns magnitudes for ``qfield`` and ``sfield``: the sign encodes focusing,
    not a property of the magnet.
    """
    length = float(getattr(element, "length", 0.0) or 0.0)

    if element_type == "RBend":
        k0 = float(getattr(element, "h", 0.0) or 0.0)
    else:
        k0 = float(getattr(element, "k0", 0.0) or 0.0)
    k1 = float(getattr(element, "k1", 0.0) or 0.0)
    k2 = float(getattr(element, "k2", 0.0) or 0.0)

    return Strengths(
        length=length,
        k0=k0,
        k1=k1,
        k2=k2,
        angle=k0 * length,
        bfield=k0 * brho,
        qgrad=k1 * brho,
        qfield=abs(k1 * brho * reference_radius),
        sgrad=k2 * brho / 2.0,
        sfield=abs(k2 * brho * 0.5 * reference_radius**2),
    )


def magnet_rows(
    loaded: LoadedLattice,
    *,
    reference_radius: float = REFERENCE_RADIUS,
    magnet_types: Iterable[str] = MAGNET_TYPES,
) -> list[dict[str, Any]]:
    """One record per physical magnet, in ring order.

    Optics values are NaN for a magnet the twiss table does not contain; the
    catalogue lists hardware, which is not always visible to optics.
    """
    wanted = set(magnet_types)
    table = loaded.table
    rows: list[dict[str, Any]] = []

    for name, s, element_type in zip(table.name, table.s, table.element_type):
        element_type = str(element_type)
        if element_type not in wanted:
            continue
        name = str(name)
        strengths = normalised_strengths(
            loaded.line[name], element_type, loaded.brho, reference_radius
        )
        rows.append(
            {
                "name": name,
                "family": family_of(name, NAME_QUALIFIERS),
                "element_type": element_type,
                "s": float(s),
                "length": strengths.length,
                "angle": strengths.angle,
                "k0": strengths.k0,
                "bfield": strengths.bfield,
                "k1": strengths.k1,
                "qgrad": strengths.qgrad,
                "qfield": strengths.qfield,
                "k2": strengths.k2,
                "sgrad": strengths.sgrad,
                "sfield": strengths.sfield,
                "betx": loaded.twiss_at(name, "betx"),
                "bety": loaded.twiss_at(name, "bety"),
            }
        )
    return rows


def multipole_rows(
    loaded: LoadedLattice, *, zero: float = MULTIPOLE_ZERO
) -> list[dict[str, Any]]:
    """Octupoles and decapoles that are actually powered.

    Two kinds of element are catalogued. Thin ``Multipole`` elements carry
    integrated strengths in ``knl``: the octupole (``knl[3]``) and decapole
    (``knl[4]``) orders are taken. Thick ``Octupole`` elements (introduced in
    LCC_108) carry a gradient ``k3``; their integrated strength is
    ``k3 * length``. An element with no strength is a placeholder and is
    skipped.
    """
    table = loaded.table
    rows: list[dict[str, Any]] = []

    for name, s, element_type in zip(table.name, table.s, table.element_type):
        element_type = str(element_type)
        if element_type not in ("Multipole", "Octupole"):
            continue
        name = str(name)
        element = loaded.line[name]
        if element_type == "Octupole":
            length = float(getattr(element, "length", 0.0) or 0.0)
            k3l = float(getattr(element, "k3", 0.0) or 0.0) * length
            k4l = 0.0
        else:
            knl = np.asarray(getattr(element, "knl", []), dtype=float)
            k3l = float(knl[3]) if len(knl) > 3 else 0.0
            k4l = float(knl[4]) if len(knl) > 4 else 0.0

        if abs(k3l) <= zero and abs(k4l) <= zero:
            continue

        if abs(k3l) > zero and abs(k4l) > zero:
            multipole_type = "Octupole + Decapole"
        elif abs(k3l) > zero:
            multipole_type = "Octupole"
        else:
            multipole_type = "Decapole"

        rows.append(
            {
                "name": name,
                "family": family_of(name, NAME_QUALIFIERS),
                "multipole_type": multipole_type,
                "s": float(s),
                "length": float(getattr(element, "length", 0.0) or 0.0),
                "k3l": k3l,
                "k4l": k4l,
            }
        )
    return rows


def add_survey_columns(
    loaded: LoadedLattice,
    rows: list[dict[str, Any]],
    *,
    theta0: float = SURVEY_THETA0,
    origin: str = SURVEY_ORIGIN,
) -> list[dict[str, Any]]:
    """Add survey X, Y, Z at each magnet entrance, with ``origin`` at (0,0,0).

    Mutates and returns ``rows``. The survey is a property of the line and does
    not modify it; ``theta0`` matches the angle used by the optics survey plots
    so the coordinates are comparable with them.
    """
    shifted = loaded.survey_shifted(theta0, origin)
    index = loaded.survey_index(theta0)

    for row in rows:
        position = index.get(row["name"])
        for axis in ("X", "Y", "Z"):
            row[f"survey_{axis}"] = (
                float(shifted[axis][position]) if position is not None else float("nan")
            )
    return rows
