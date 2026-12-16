"""Correctors and BPMs, attributed to the quadrupole named in the device name.

A device is named after the quadrupole it belongs to: ``hcor_qd1a.0`` belongs to
``qd1a.0``. The catalogue reads that association out of the name rather than
guessing it from position, so a device is never attributed to a magnet it is not
wired to.

Where devices sit is an acc-models matter (``002_insert_bpm_corr.py``). The catalogue keeps the
name-based association and *reports* the consequences rather than repairing
them:

* cells with no H corrector, no V corrector or no BPM, minus the families the
  configuration declares as deliberately excluded;
* devices whose associated quadrupole is not in the magnet list at all — the
  orphan case, which is how the ``qd18f.0`` devices behaved while the old
  generator was slicing the line.

``quad_distance`` records how far the device actually is from its quadrupole,
which distinguishes a device on the same girder from one merely sharing a name.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable

import numpy as np

from catalogue import rules
from catalogue.lattice import LoadedLattice, beam_label
from catalogue.topology import circular_distance

# ─────────────────────────────────────────────────────────────────────────────
# All FCC-ee data below comes from catalogue_rules/<version>/devices.yaml.
# ─────────────────────────────────────────────────────────────────────────────

_RULES = rules.load()

#: Device name prefix -> (human-readable type, new-name type code).
DEVICE_PREFIXES: dict[str, tuple[str, str]] = {
    prefix: (entry["type"], entry["code"])
    for prefix, entry in _RULES.devices["prefixes"].items()
}

#: A device within this distance of its quadrupole is on the same girder.
SAME_GIRDER_MAX_DISTANCE: float = _RULES.devices["same_girder_max_distance"]

#: Quadrupole families that deliberately carry no device of a given kind, keyed
#: BY DEVICE KIND: a family may lack a corrector while still carrying a BPM.
#: See the file's own comment for the measured justification.
EXCLUDED_QUAD_PREFIXES: dict[str, tuple[str, ...]] = {
    kind: tuple(prefixes)
    for kind, prefixes in _RULES.devices["excluded_quad_prefixes"].items()
}

#: Kept as a name for the corrector case, which is the one that comes up.
CORRECTOR_EXCLUDED_QUAD_PREFIXES = EXCLUDED_QUAD_PREFIXES["Horizontal Corrector"]

UNDEFINED = "NOT YET DEFINED"

# ─────────────────────────────────────────────────────────────────────────────

#: Trailing ``<cell><side><sector>`` of a scheme-3 name, before its beam suffix.
_CELL_PARTS = re.compile(r"\.?[A-Z]?(\d+)([LR])(\d+)(?:\.[A-Z])?$")
_TRAILING_INDEX = re.compile(r"[_\.]?\d+$")


@dataclass(frozen=True)
class CellParts:
    cell: float
    side: str
    sector: float

    @property
    def is_complete(self) -> bool:
        return (
            not np.isnan(self.cell) and bool(self.side) and not np.isnan(self.sector)
        )

    @property
    def suffix(self) -> str:
        if not self.is_complete:
            return UNDEFINED
        return f"{int(self.cell)}{self.side}{int(self.sector)}"


def cell_parts(new_name: str) -> CellParts:
    """Cell number, side and sector read back out of a scheme-3 name.

    Returns NaNs and an empty side for a name that does not carry them, such as
    an unnamed magnet, rather than raising: the device still exists and must be
    listed, flagged as undefined.
    """
    match = _CELL_PARTS.search(str(new_name))
    if not match:
        return CellParts(float("nan"), "", float("nan"))
    return CellParts(int(match.group(1)), match.group(2), int(match.group(3)))


def device_family(name: str, prefix: str) -> str:
    """``hcor_qd1a.0`` -> ``HCOR_QD1A``."""
    base = name[len(prefix) :]
    return f"{prefix[:-1].upper()}_{_TRAILING_INDEX.sub('', base).upper()}"


def device_prefix_of(name: str) -> str | None:
    return next((p for p in DEVICE_PREFIXES if name.startswith(p)), None)


def device_rows(
    loaded: LoadedLattice,
    names: dict[str, str],
    region_of: Any,
) -> list[dict[str, Any]]:
    """One record per corrector and BPM, sorted as the old generator sorted.

    Parameters
    ----------
    names
        Magnet new-name map from :func:`catalogue.naming.build_names`; the
        device inherits the cell of its associated quadrupole.
    region_of
        Callable ``s -> display region label``.
    """
    table = loaded.table
    s_of = {str(n): float(s) for n, s in zip(table.name, table.s)}

    rows: list[dict[str, Any]] = []
    for name, s, _element_type in zip(table.name, table.s, table.element_type):
        name = str(name)
        prefix = device_prefix_of(name)
        if prefix is None:
            continue

        device_type, type_code = DEVICE_PREFIXES[prefix]
        associated_quad = name[len(prefix) :]
        parts = cell_parts(names.get(associated_quad, UNDEFINED))

        element = loaded.line[name]
        knl = np.asarray(getattr(element, "knl", []), dtype=float)
        ksl = np.asarray(getattr(element, "ksl", []), dtype=float)

        quad_s = s_of.get(associated_quad)
        distance = (
            circular_distance(float(s), quad_s, loaded.circumference)
            if quad_s is not None
            else float("nan")
        )
        same_girder = (
            not np.isnan(distance)
            and distance <= SAME_GIRDER_MAX_DISTANCE + 1e-6
        )

        rows.append(
            {
                "name": name,
                "new_name": f"{type_code}.{parts.suffix}"
                + (f".{beam_label(loaded.beam)}" if parts.is_complete else ""),
                "family": device_family(name, prefix),
                "device_type": device_type,
                "region": region_of(float(s)),
                "s": float(s),
                "length": float(getattr(element, "length", 0.0) or 0.0),
                "cell": parts.cell,
                "side": parts.side,
                "sector": parts.sector,
                "cell_attribution": (
                    "Associated quadrupole — same girder"
                    if same_girder
                    else "Associated quadrupole — name-linked long girder"
                ),
                "associated_quad": associated_quad,
                "quad_distance": distance,
                "k0l": float(knl[0]) if len(knl) else 0.0,
                "k0sl": float(ksl[0]) if len(ksl) else 0.0,
                "comment": f"{device_type} associated with {associated_quad}",
            }
        )

    rows.sort(key=lambda row: (row["s"], row["device_type"], row["name"]))
    return rows


def compact_region(region: str) -> str:
    """Collapse the two DS halves, and label an arc by its starting sector.

    ``DS3R`` and ``DS3L`` both become ``DS3``; ``ARC34`` becomes ``ARC3``. Used
    only for the per-region device totals.
    """
    match = re.fullmatch(r"DS(\d+)[LR]", str(region))
    if match:
        return f"DS{match.group(1)}"
    match = re.fullmatch(r"ARC(\d)(\d)", str(region))
    if match:
        return f"ARC{match.group(1)}"
    return str(region)


def device_totals(rows: Iterable[dict[str, Any]]) -> dict[str, int]:
    totals: dict[str, int] = {}
    for row in rows:
        totals[row["device_type"]] = totals.get(row["device_type"], 0) + 1
    return totals


# ── Validation ─────────────────────────────────────────────────────────


def orphan_devices(
    rows: Iterable[dict[str, Any]], magnet_names: Iterable[str]
) -> list[dict[str, Any]]:
    """Devices whose associated quadrupole is not in the magnet list.

    While the old generator was slicing the line, the ``qd18f.0`` devices were
    orphans of exactly this kind: the device existed, its quadrupole
    did not. A non-empty result means either a lattice problem or a regression
    of B1.
    """
    known = set(magnet_names)
    return [row for row in rows if row["associated_quad"] not in known]


def cells_missing_devices(
    rows: Iterable[dict[str, Any]],
    magnet_rows_: Iterable[dict[str, Any]],
    names: dict[str, str] | None = None,
    *,
    excluded: dict[str, tuple[str, ...]] | None = None,
) -> dict[str, list[str]]:
    """Quadrupoles without a BPM, an H corrector or a V corrector.

    The exclusions are **per device kind**: a family may legitimately lack a
    corrector while still carrying a BPM, and vice versa. Only genuinely
    unexplained gaps are returned, so a non-empty result is something to act on.
    """
    excluded = EXCLUDED_QUAD_PREFIXES if excluded is None else excluded

    present: dict[str, set[str]] = {}
    for row in rows:
        present.setdefault(row["associated_quad"], set()).add(row["device_type"])

    missing: dict[str, list[str]] = {}
    for magnet in magnet_rows_:
        if magnet["element_type"] != "Quadrupole":
            continue
        quad = magnet["name"]
        have = present.get(quad, set())
        absent = [
            kind
            for kind in ("BPM", "Horizontal Corrector", "Vertical Corrector")
            if kind not in have
            and not quad.startswith(excluded.get(kind, ()))
        ]
        if absent:
            missing[quad] = absent
    return missing
