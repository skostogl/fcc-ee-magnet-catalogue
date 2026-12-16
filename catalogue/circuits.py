"""Circuit membership: which magnets are powered together.

* **main dipole circuits** — one per arc, spanning its DS, the arc and the next
  DS. Every MBD-type dipole belongs to its arc's circuit except ``MBD*_INJ``,
  which stays standalone. Membership comes from the region and element type,
  not from a family list: family names are an optics choice that varies with
  energy while the hardware does not.
* **arc quadrupole circuits** — the focusing and defocusing families of each
  arc, each split into two consecutive halves. The split mirrors
  ``fccee_tapering.regions.define_circuits`` so the two tools agree.
* **arc sextupole circuits** — one per chromaticity family per arc.

Everything else is ``STANDALONE::<name>``: individually powered.

A main-circuit dipole whose field differs from its circuit's others carries a
trim note in the ``comment`` column. The dipoles of the DS cells beside the RF
insertion are flagged as possible separation dipoles, selected by position so
the set does not depend on family names.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

import numpy as np

from catalogue import rules
from catalogue.rules import RulesError

# ─────────────────────────────────────────────────────────────────────────────
# All FCC-ee data below comes from catalogue_rules/<version>/circuits.yaml and
# machine.yaml.
# ─────────────────────────────────────────────────────────────────────────────

_RULES = rules.load()
#: One entry per kind of main circuit, read from circuits.yaml. Adding a kind
#: is an entry there; nothing here names a kind.
MAIN_CIRCUITS: tuple[dict[str, Any], ...] = tuple(
    _RULES.circuits["main_circuits"]
)

#: Selector and grouping keys an entry may use. An unknown key is a typo that
#: would otherwise widen the selection in silence.
_CIRCUIT_KEYS = frozenset({
    "id", "comment", "element_type", "regions", "family_prefix",
    "exclude_family_match", "families", "family_groups", "family_labels",
    "group_by", "split_halves", "name", "trim_reference_family",
})

#: Labels for the pieces `half` splits a group into.
_HALF_LABELS = ("l", "r")


_SEPTA = _RULES.circuits["rf_septa"]
_QUAD = _RULES.main_circuit("quadrupole")
_SEXT = _RULES.main_circuit("sextupole")

#: Kept as names for the report and the arc split, derived from the entries.
MAIN_QUAD_FAMILIES: dict[str, frozenset[str]] = {
    group: frozenset(families)
    for group, families in (_QUAD.get("family_groups") or {}).items()
}
MAIN_QUAD_SPLIT_HALVES: int = int(_QUAD.get("split_halves", 2))
MAIN_SEXT_FAMILIES: dict[str, str] = dict(_SEXT.get("family_labels") or {})

TRIM_RELATIVE_TOLERANCE: float = _RULES.machine["trim"]["relative_tolerance"]

#: The RF straight, and how many DS cells each side are possible septa.
RF_STRAIGHT_IP: str = _SEPTA["straight"]
RF_SEPTA_CELLS: int = _SEPTA["cells_each_side"]
RF_SEPTA_COMMENT: str = _SEPTA["comment"]

#: What a magnet with no type code is named.
UNDEFINED_TYPE: str = _RULES.naming["undefined_type"]

#: Trims carried on top of a main circuit, ordered, first match wins.
ADDITIONAL_CIRCUITS: tuple[dict[str, Any], ...] = tuple(
    _RULES.circuits.get("additional_circuits") or ()
)

_DIPOLE = _RULES.main_circuit("dipole")

_ADDITIONAL_KEYS = frozenset({
    "id", "comment", "name", "members_of", "element_type",
    "family_match", "exclude_family_match", "regions",
})

STANDALONE_PREFIX: str = _RULES.circuits["standalone_prefix"]

#: What a magnet with no type code is named. A trim keyed on the new name
#: cannot be built for such a magnet, and is reported rather than invented.
UNDEFINED_TYPE: str = _RULES.naming["undefined_type"]

#: Trims carried on top of a main circuit, ordered, first match wins.
ADDITIONAL_CIRCUITS: tuple[dict[str, Any], ...] = tuple(
    _RULES.circuits.get("additional_circuits") or ()
)

#: Selector keys an additional-circuit rule may use. An unknown key is a typo
#: that would otherwise be ignored and silently widen the selection.
_DIPOLE = _RULES.main_circuit("dipole")

_ADDITIONAL_KEYS = frozenset({
    "id", "comment", "name", "members_of", "element_type",
    "family_match", "exclude_family_match", "regions",
})

# ─────────────────────────────────────────────────────────────────────────────


def is_main_dipole_family(family: str) -> bool:
    """An MBD-type dipole outside the injection dipoles.

    The selector comes from the dipole entry in circuits.yaml, so a lattice
    that renames the family or changes the exclusion needs no code change.
    """
    upper = str(family).upper()
    prefix = str(_DIPOLE.get("family_prefix", "")).upper()
    if prefix and not upper.startswith(prefix):
        return False
    exclude = _DIPOLE.get("exclude_family_match")
    return not (exclude and re.search(exclude, upper))


def standalone_name(name: str) -> str:
    return f"{STANDALONE_PREFIX}{name}"


@dataclass
class CircuitAssignment:
    """Circuit of every magnet, plus the notes the circuits imply."""

    circuit_of: dict[str, str] = field(default_factory=dict)
    comments: dict[str, str] = field(default_factory=dict)
    septa: set[str] = field(default_factory=set)
    trims: dict[str, float] = field(default_factory=dict)

    def circuit(self, name: str) -> str:
        return self.circuit_of.get(name, standalone_name(name))

    def members(self, circuit: str) -> list[str]:
        return [n for n, c in self.circuit_of.items() if c == circuit]

    def sizes(self) -> dict[str, int]:
        sizes: dict[str, int] = {}
        for circuit in self.circuit_of.values():
            sizes[circuit] = sizes.get(circuit, 0) + 1
        return sizes


def arc_span(arc_label: str) -> tuple[str, str, str, str]:
    """``ARC_ipd_ipf`` -> (ip1, ip2, DS on the R of ip1, DS on the L of ip2)."""
    _, ip1, ip2 = arc_label.split("_", 2)
    return ip1, ip2, f"DS_{ip1}_r", f"DS_{ip2}_l"


def region_kind(circuit_region: str) -> str:
    """``DS_ipa_r`` -> ``DS_R``; the kind, without the straight it belongs to.

    The inverse of :func:`region_span`, for rules that test one magnet's region
    rather than building an arc's span.
    """
    parts = circuit_region.split("_")
    if len(parts) >= 3 and parts[0] == "DS":
        return f"DS_{parts[-1].upper()}"
    return parts[0].upper() if parts else ""


def region_span(kinds: Sequence[str], arc: str, ds_right: str, ds_left: str) -> set[str]:
    """Turn declared region kinds into this arc's actual region labels."""
    available = {"DS_R": ds_right, "ARC": arc, "DS_L": ds_left}
    unknown = [kind for kind in kinds if kind not in available]
    if unknown:
        raise ValueError(
            f"unknown region kinds {unknown} in circuits.yaml; expected "
            f"{sorted(available)}"
        )
    return {available[kind] for kind in kinds}


def ds_cells_next_to_insertion(
    rows: Sequence[dict[str, Any]], ds_label: str, n_cells: int
) -> set[str]:
    """Dipoles of the first ``n_cells`` cells of a DS, counted from the insertion.

    A cell is a group of consecutive dipoles delimited by quadrupoles. Counting
    outward from the insertion means the R-side DS is read in increasing s and
    the L-side DS in decreasing s, which is why the sort direction depends on
    the label.
    """
    subset = [
        row
        for row in rows
        if row.get("circuit_region") == ds_label
        and row["element_type"] in ("RBend", "Quadrupole")
    ]
    subset.sort(key=lambda row: row["s"], reverse=not ds_label.endswith("_r"))

    cells: list[list[str]] = []
    current: list[str] = []
    for row in subset:
        if row["element_type"] == "RBend":
            current.append(row["name"])
        elif current:
            cells.append(current)
            current = []
    if current:
        cells.append(current)

    return {name for cell in cells[:n_cells] for name in cell}


def assign_circuits(
    rows: Sequence[dict[str, Any]],
    arc_order: Sequence[str],
    *,
    rf_straight_ip: str = RF_STRAIGHT_IP,
    rf_septa_cells: int = RF_SEPTA_CELLS,
    trim_tolerance: float = TRIM_RELATIVE_TOLERANCE,
) -> CircuitAssignment:
    """Assign every magnet to a circuit, or leave it standalone.

    ``rows`` must already carry ``circuit_region`` (from ``topology``) and
    ``bfield`` (from ``strengths``).
    """
    assignment = CircuitAssignment()
    by_name = {row["name"]: row for row in rows}

    # The possible septa, selected by position in the two DS regions next
    # to the RF straight, so the set does not depend on family names.
    assignment.septa = ds_cells_next_to_insertion(
        rows, f"DS_{rf_straight_ip}_r", rf_septa_cells
    ) | ds_cells_next_to_insertion(
        rows, f"DS_{rf_straight_ip}_l", rf_septa_cells
    )

    for spec in MAIN_CIRCUITS:
        unknown = sorted(set(spec) - _CIRCUIT_KEYS)
        if unknown:
            raise RulesError(
                f"main_circuits entry {spec.get('id', '?')!r} declares "
                f"{unknown}, which nothing reads. Supported: "
                f"{sorted(_CIRCUIT_KEYS)}"
            )
        _assign_kind(spec, rows, arc_order, assignment, trim_tolerance)

    return assignment


def _selects(spec: dict[str, Any], row: dict[str, Any], span: set[str]) -> bool:
    """Whether this magnet belongs to this kind of circuit, in this arc."""
    if row.get("circuit_region") not in span:
        return False
    if row["element_type"] != spec.get("element_type"):
        return False
    family = str(row["family"]).upper()
    if "family_prefix" in spec:
        if not family.startswith(str(spec["family_prefix"]).upper()):
            return False
    if "exclude_family_match" in spec and re.search(
        spec["exclude_family_match"], family
    ):
        return False
    if "families" in spec and row["family"] not in spec["families"]:
        return False
    if "family_groups" in spec and not any(
        row["family"] in families for families in spec["family_groups"].values()
    ):
        return False
    # Exact equality, never a prefix: some DS families begin with the name of a
    # main family and must not be swept in.
    if "family_labels" in spec and row["family"] not in spec["family_labels"]:
        return False
    return True


def _group_key(spec: dict[str, Any], row: dict[str, Any]) -> tuple:
    """The grouping dimensions of this magnet, excluding ``half``."""
    key = []
    for dimension in spec.get("group_by", ()):
        if dimension == "arc":
            continue
        if dimension == "family":
            key.append(("family", row["family"]))
        elif dimension == "family_label":
            key.append(("family_label", spec["family_labels"][row["family"]]))
        elif dimension == "family_group":
            group = next(
                name
                for name, families in spec["family_groups"].items()
                if row["family"] in families
            )
            key.append(("family_group", group))
        elif dimension == "half":
            continue
        else:
            raise RulesError(
                f"main_circuits {spec.get('id', '?')!r}: group_by "
                f"{dimension!r} is unknown. Supported: arc, family, "
                f"family_label, family_group, half"
            )
    return tuple(key)


def _assign_kind(
    spec: dict[str, Any],
    rows: Sequence[dict[str, Any]],
    arc_order: Sequence[str],
    assignment: CircuitAssignment,
    trim_tolerance: float,
) -> None:
    """Build every circuit of one declared kind, arc by arc."""
    for arc in arc_order:
        ip1, ip2, ds1, ds2 = arc_span(arc)
        span = region_span(spec.get("regions") or (), arc, ds1, ds2)

        groups: dict[tuple, list[dict[str, Any]]] = {}
        for row in rows:
            if _selects(spec, row, span):
                groups.setdefault(_group_key(spec, row), []).append(row)

        split = "half" in (spec.get("group_by") or ())
        for key, members in groups.items():
            fields = {"arc": f"{ip1}_{ip2}", "ip1": ip1, "ip2": ip2}
            fields.update(dict(key))
            # Row order, not s order: this is the split the tapering tool uses.
            pieces = (
                np.array_split(
                    np.arange(len(members)), int(spec.get("split_halves", 2))
                )
                if split
                else [np.arange(len(members))]
            )
            for label, indices in zip(_HALF_LABELS, pieces) if split else [
                (None, pieces[0])
            ]:
                named = dict(fields)
                if label is not None:
                    named["half"] = label
                try:
                    name = str(spec["name"]).format(**named)
                except KeyError as error:
                    raise RulesError(
                        f"main_circuits {spec.get('id', '?')!r} name "
                        f"{spec['name']!r} uses {error.args[0]!r}, which is "
                        f"not available. Available: {sorted(named)}"
                    ) from None
                piece = [members[i] for i in indices]
                for row in piece:
                    assignment.circuit_of[row["name"]] = name
                _note_trims(spec, piece, assignment, trim_tolerance)


def _note_trims(
    spec: dict[str, Any],
    members: Sequence[dict[str, Any]],
    assignment: CircuitAssignment,
    trim_tolerance: float,
) -> None:
    """Flag a magnet whose strength differs from its circuit's nominal.

    Only for a kind that declares ``trim_reference_family``: the nominal is the
    median strength of that family inside the circuit.
    """
    reference_family = spec.get("trim_reference_family")
    septa_note = [
        row for row in members if row["name"] in assignment.septa
    ]
    if reference_family is None:
        for row in septa_note:
            assignment.comments[row["name"]] = RF_SEPTA_COMMENT
        return

    reference = [
        row["bfield"]
        for row in members
        if str(row["family"]).upper() == str(reference_family).upper()
    ]
    nominal = float(np.median(reference)) if reference else float("nan")
    for row in members:
        notes = []
        if row["name"] in assignment.septa:
            notes.append(RF_SEPTA_COMMENT)
        if nominal and not np.isnan(nominal):
            ratio = row["bfield"] / nominal
            if abs(ratio - 1.0) > trim_tolerance:
                assignment.trims[row["name"]] = ratio
                notes.append(
                    f"main circuit with dedicated trim, B/B_main = {ratio:.4f}"
                )
        if notes:
            assignment.comments[row["name"]] = "; ".join(notes)


# ── Checks the validation report uses ────────────────────────────────────────


def main_dipole_circuit_sizes(
    assignment: CircuitAssignment, arc_order: Sequence[str]
) -> dict[str, int]:
    """Size of each arc's main dipole circuit, in ring order."""
    sizes = assignment.sizes()
    out = {}
    for arc in arc_order:
        ip1, ip2, _, _ = arc_span(arc)
        name = f"CIRCUIT_{ip1}_{ip2}"
        out[name] = sizes.get(name, 0)
    return out


def dipoles_outside_a_circuit(
    rows: Iterable[dict[str, Any]], assignment: CircuitAssignment
) -> list[str]:
    """MBD-type dipoles that should be in a main circuit but are not."""
    return [
        row["name"]
        for row in rows
        if row["element_type"] == "RBend"
        and is_main_dipole_family(row["family"])
        and row["name"] not in assignment.circuit_of
    ]


def quad_half_circuit_sizes(
    assignment: CircuitAssignment, arc_order: Sequence[str]
) -> dict[str, int]:
    sizes = assignment.sizes()
    out = {}
    for arc in arc_order:
        ip1, ip2, _, _ = arc_span(arc)
        for polarity in MAIN_QUAD_FAMILIES:
            for side in ("l", "r"):
                name = f"CIRCUIT_{ip1}_{ip2}_{side}_{polarity}"
                out[name] = sizes.get(name, 0)
    return out


def sext_circuit_sizes_by_family(
    assignment: CircuitAssignment, arc_order: Sequence[str]
) -> dict[str, dict[str, int]]:
    """Main sextupole circuit sizes, grouped by family then by arc.

    Grouped, not flat, because the comparison that means something is *within*
    a family across the eight arcs — the arcs are identical, so one family's
    eight circuits must agree. Between families they need not: a lattice can
    carry both a dense family and a handful of standalone sextupoles, and
    comparing those to each other would report a difference that is simply the
    design.
    """
    sizes = assignment.sizes()
    out: dict[str, dict[str, int]] = {}
    for label in MAIN_SEXT_FAMILIES.values():
        per_arc: dict[str, int] = {}
        for arc in arc_order:
            ip1, ip2, _, _ = arc_span(arc)
            name = f"CIRCUIT_{ip1}_{ip2}_{label}"
            per_arc[name] = sizes.get(name, 0)
        out[label] = per_arc
    return out


def sext_circuit_sizes(
    assignment: CircuitAssignment, arc_order: Sequence[str]
) -> dict[str, int]:
    """Size of each main sextupole circuit, in ring order.

    Mirrors :func:`quad_half_circuit_sizes`. Reported per circuit rather than
    as a total because the question that matters is whether the scan picked up
    only the main sextupoles: a family whose prefix is one character from a
    main one joins or leaves a circuit silently, and that shows up as one
    circuit of the wrong size rather than as a wrong total.
    """
    out: dict[str, int] = {}
    for per_arc in sext_circuit_sizes_by_family(assignment, arc_order).values():
        out.update(per_arc)
    return out


# ── Additional circuits ──────────────────────────────────────────────────────


def main_dipole_circuit_names(arc_order: Sequence[str]) -> set[str]:
    """The names of the main dipole circuits, one per arc."""
    names = set()
    for arc in arc_order:
        ip1, ip2, _, _ = arc_span(arc)
        names.add(f"CIRCUIT_{ip1}_{ip2}")
    return names


#: What ``members_of`` may refer to: a circuit kind -> the names it produced.
_MEMBER_SOURCES = {"main_dipole": main_dipole_circuit_names}


def assign_additional_circuits(
    rows: Sequence[dict[str, Any]],
    assignment: CircuitAssignment,
    arc_order: Sequence[str],
    beam: int,
    *,
    specifications: Sequence[dict[str, Any]] = ADDITIONAL_CIRCUITS,
) -> tuple[dict[str, str], dict[str, str]]:
    """Trim circuit of every magnet that has one, keyed by lattice name.

    Returns ``(circuit_of, rule_of)``: the circuit each magnet carries, and the
    id of the rule that gave it. The second is what lets the validation report
    say how many magnets each rule matched, instead of guessing it back from
    the circuit names.

    Ordered, first match wins: a magnet gets at most one additional circuit.
    Where two rules could overlap the rules say so explicitly with
    ``exclude_family_match``, so that reordering them cannot change the answer
    silently.
    """
    for spec in specifications:
        unknown = sorted(set(spec) - _ADDITIONAL_KEYS)
        if unknown:
            raise RulesError(
                f"additional_circuits entry {spec.get('id', '?')!r} declares "
                f"{unknown}, which nothing reads. Supported: "
                f"{sorted(_ADDITIONAL_KEYS)}"
            )
        if "name" not in spec:
            raise RulesError(
                f"additional_circuits entry {spec.get('id', '?')!r} has no "
                f"`name` template"
            )

    out: dict[str, str] = {}
    rule_of: dict[str, str] = {}
    unnamed: dict[str, list[str]] = {}
    for row in rows:
        family = str(row.get("family", "")).upper()
        for spec in specifications:
            if "members_of" in spec:
                source = _MEMBER_SOURCES.get(spec["members_of"])
                if source is None:
                    raise RulesError(
                        f"additional_circuits {spec.get('id', '?')!r}: "
                        f"members_of {spec['members_of']!r} is unknown. "
                        f"Supported: {sorted(_MEMBER_SOURCES)}"
                    )
                if assignment.circuit_of.get(row["name"]) not in source(arc_order):
                    continue
            if "element_type" in spec and row.get("element_type") != spec["element_type"]:
                continue
            if "family_match" in spec and not re.search(spec["family_match"], family):
                continue
            if "exclude_family_match" in spec and re.search(
                spec["exclude_family_match"], family
            ):
                continue
            if "regions" in spec and region_kind(
                str(row.get("circuit_region", ""))
            ) not in set(spec["regions"]):
                continue
            identifier = str(spec.get("id", "?"))
            name = _format_additional_name(spec, row, beam, assignment)
            if UNDEFINED_TYPE in name:
                # The template keys on something this magnet does not have yet
                # -- a new name, for a family with no type code. Emitting
                # "CIRCUIT_NOT YET DEFINED.4L6_trim" would put a placeholder in
                # the powering data, so the trim is left blank and reported.
                # It appears on its own once the type code is assigned.
                unnamed.setdefault(identifier, []).append(str(row["name"]))
                break
            out[row["name"]] = name
            rule_of[row["name"]] = identifier
            break
    return out, rule_of, unnamed


def additional_circuit_summary(
    circuit_of: dict[str, str],
    rule_of: dict[str, str],
    unnamed: dict[str, list[str]] | None = None,
    specifications: Sequence[dict[str, Any]] = ADDITIONAL_CIRCUITS,
) -> list[tuple[str, int, int, int, str]]:
    """Per rule: magnets matched, distinct circuits, magnets skipped, example."""
    unnamed = unnamed or {}
    summary = []
    for spec in specifications:
        identifier = str(spec.get("id", "?"))
        names = [circuit_of[m] for m, r in rule_of.items() if r == identifier]
        summary.append(
            (identifier, len(names), len(set(names)),
             len(unnamed.get(identifier, ())),
             sorted(set(names))[0] if names else "-")
        )
    return summary


def _format_additional_name(
    spec: dict[str, Any],
    row: dict[str, Any],
    beam: int,
    assignment: CircuitAssignment,
) -> str:
    fields = {
        # From the assignment, not from row["circuit"]: these names are built
        # before the rows carry their circuit column, and reading the column
        # here produced "_tapering_B1" for every arc instead of one name each.
        "circuit": assignment.circuit_of.get(row["name"], ""),
        "family": str(row.get("family", "")),
        "new_name": str(row.get("new_name", "")),
        # The new name without its dipole letter, MB.A41R1 -> MB.41R1: what the
        # dipoles of one half-cell have in common.
        "half_cell_name": re.sub(
            r"\.[A-Z](?=\d)", ".", str(row.get("new_name", ""))
        ),
        "region": str(row.get("region", "")),
        "name": str(row.get("name", "")),
        "beam": beam,
    }
    try:
        return str(spec["name"]).format(**fields)
    except KeyError as error:
        raise RulesError(
            f"additional_circuits {spec.get('id', '?')!r} name template "
            f"{spec['name']!r} uses {error.args[0]!r}, which is not available. "
            f"Available: {sorted(fields)}"
        ) from None
