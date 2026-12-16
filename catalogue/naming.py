"""Scheme-3 names: a type code, a cell number, a side and a sector.

A new name looks like ``MQD.200R3.P`` or ``MB.A41R1.E``:

``MQD`` / ``MB``
    the type code, decided by a rule on the old (lattice) name;
``A``
    an optional letter, for dipoles and crab sextupoles. The dipoles of a
    half-cell are lettered A, B, C by position, each lettered type on its own
    (the main dipoles and the insertion types named in ``dipoles.lettered_types``
    of naming.yaml);
``200``
    the cell number — the index of the quadrupole the magnet belongs to;
``R`` / ``L``
    the side of the straight the magnet sits on;
``3``
    the sector number;
``P`` / ``E``
    the beam, positrons or electrons.

L and R follow the LHC: they are those of the positron beam, which runs
clockwise, for both beams. Magnets side by side differ only in the suffix.

Cell numbers are counted **outward from the IP**, with one offset per region so
the region is readable from the number: insertion from 1, DS from 100, arc from
200. Every non-quadrupole magnet takes the cell of its adjoining quadrupole. The
main dipoles of a half-cell are told apart by their letter, counted outward
from the IP on both sides: A is the closest to the IP.

Unmatched magnets
-----------------
A magnet whose old name matches no type rule is named ``NOT YET DEFINED``. This
is deliberate: type codes are owned by the naming-scheme owner and the
catalogue will not invent one, so the gap stays visible in the output and in the
coverage report until it is filled in. 

A dipole takes its cell number from the quadrupole upstream of it. That is why
the DS boundary matters here: when a DS began at a dipole, its first dipoles
inherited the cell of the last insertion quadrupole. Extending the boundary to
the nearest quadrupole fixes it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable, Sequence

from catalogue import rules
from catalogue.lattice import LoadedLattice, beam_label, is_mirrored
from catalogue.topology import (
    IP_SECTOR,
    Topology,
    circular_distance,
    circular_midpoint,
)

# ─────────────────────────────────────────────────────────────────────────────
# All FCC-ee data below comes from catalogue_rules/<version>/naming.yaml and machine.yaml
#. The prefix lists there are ordered longest-prefix-first, which
# the loader enforces, so first-match-wins and longest-prefix agree.
# ─────────────────────────────────────────────────────────────────────────────

_RULES = rules.load()
_CELLS = _RULES.naming["cells"]
_DIPOLES = _RULES.naming["dipoles"]
_CRAB = _RULES.naming["crab_sextupoles"]

#: Cell number offsets per region. The region is readable from the number.
INSERTION_FIRST_CELL: int = _CELLS["insertion_first"]
DS_CELL_OFFSET: int = _CELLS["ds_offset"]
ARC_CELL_OFFSET: int = _CELLS["arc_offset"]

#: A sextupole or octupole within this distance of a quadrupole shares its
#: girder, and takes that quadrupole's cell rather than the upstream one.
SAME_GIRDER_MAX_DISTANCE: float = _RULES.machine["tolerances"][
    "same_girder_max_distance"
]

#: Element types that take part in cell numbering.
CELL_NUMBERING_TYPES = frozenset(_RULES.naming["cell_numbering_types"])

#: Devices are named after their quadrupole, not numbered independently,
#: so they are skipped when walking a segment to number its cells.
DEVICE_PREFIXES_TO_SKIP: tuple[str, ...] = tuple(
    _RULES.naming["device_prefixes_to_skip"]
)

#: Comparison tolerance of the legacy s-based segment cuts. Preserved for
#: fidelity; order-based assignment does not need it.
S_TOLERANCE: float = _RULES.machine["tolerances"]["segment_s"]

#: Polarity of the main quadrupole at which an arc is split into its R and L
#: halves. The families themselves come from the main quadrupole circuits, so
#: this rule survives a lattice version renaming or dropping one of them -- it
#: previously named a single family, and that family does not exist in every
#: lattice.
#:
#: Note the coupling it buys in exchange: changing which families are main
#: quadrupoles of this polarity moves the split, and therefore moves cell
#: numbers and magnet names. That is intended -- such a change means the arc
#: structure changed -- but it is not obvious, so the validation report names
#: the quadrupole each arc was actually split at.
ARC_SPLIT_QUAD_POLARITY: str = _RULES.naming["arc_split_quad_polarity"]

#: Candidate prefixes, lowercased to match element names.
ARC_SPLIT_QUAD_PREFIXES: tuple[str, ...] = tuple(
    sorted(
        family.lower()
        for family in _RULES.main_circuit("quadrupole")["family_groups"][
            ARC_SPLIT_QUAD_POLARITY
        ]
    )
)

#: Label used when no type rule matches. Never invent a code.
UNDEFINED_TYPE: str = _RULES.naming["undefined_type"]

#: Family prefix -> type code, one map per element kind. Each constant is named
#: after the rule file key it comes from, so a maintainer editing
#: naming.yaml can find the code that reads it by searching the same word.
#:
#: The quadrupole and sextupole maps cover every region -- arc, DS and
#: insertion -- so they carry no region in their name. 
QUADRUPOLE_TYPES: dict[str, str] = _RULES.prefix_map("quadrupole_types")
SEXTUPOLE_TYPES: dict[str, str] = _RULES.prefix_map("sextupole_types")
INSERTION_DIPOLE_TYPES: dict[str, str] = _RULES.prefix_map("insertion_dipole_types")

#: Main dipoles. Those of one half-cell are lettered in order of position with
#: the letters of letter_choices; default_letter holds the place until then.
DIPOLE_PREFIXES: tuple[str, ...] = tuple(_DIPOLES["prefixes"])
DIPOLE_DEFAULT_LETTER: str = _DIPOLES["default_letter"]
DIPOLE_LETTER_CHOICES: str = _DIPOLES["letter_choices"]
DIPOLE_TYPE: str = _DIPOLES["type"]

#: Every type whose dipoles are lettered by position inside their half-cell: the
#: main dipole type, plus the insertion types listed as lettered_types.
LETTERED_DIPOLE_TYPES: frozenset[str] = frozenset(
    {DIPOLE_TYPE, *_DIPOLES.get("lettered_types", ())}
)

#: Every code a lettered dipole can end up with, spacing_codes included. Used to
#: drop the letter again when only the type is wanted.
LETTERED_CODES: frozenset[str] = LETTERED_DIPOLE_TYPES | frozenset(
    new
    for rule in _RULES.naming.get("spacing_codes", ())
    for old, new in rule["codes"].items()
    if old in LETTERED_DIPOLE_TYPES
)

#: Crab sextupoles are lettered by their index modulo 4.
SC_PREFIXES: tuple[str, ...] = tuple(_CRAB["prefixes"])
SC_TYPE: str = _CRAB["type"]
SC_LETTERS: dict[int, str] = {int(k): v for k, v in _CRAB["letters"].items()}

# ─────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ArcDefinition:
    """One arc and the two straights it connects, derived from the markers."""

    label: str
    right_ip: str
    left_ip: str

    @property
    def right_sector(self) -> int | str:
        return IP_SECTOR.get(self.right_ip, "?")

    @property
    def left_sector(self) -> int | str:
        return IP_SECTOR.get(self.left_ip, "?")


def arc_definitions(topology: Topology) -> list[ArcDefinition]:
    """Arcs in ring order, with their bounding IPs taken from the markers.

    The old generator carried a hand-written table of eight arcs that had to be
    reversed for beam 2. Reading it from the marker order instead is what lets
    one code path serve both beams.
    """
    definitions = []
    for label in topology.arc_order:
        _, right_ip, left_ip = label.split("_", 2)
        definitions.append(
            ArcDefinition(label=label, right_ip=right_ip, left_ip=left_ip)
        )
    return definitions


# ── Type codes ───────────────────────────────────────────────────────────────


def type_from_prefix(name: str, prefix_map: dict[str, str]) -> str | None:
    """Longest matching prefix wins.

    Longest-first matters: ``qd0a`` must not be matched by a shorter ``qd0``
    entry. When these maps become ordered regex rules in ``naming.yaml`` the
    rules must be written longest-first to preserve this.
    """
    for prefix in sorted(prefix_map, key=len, reverse=True):
        if name.startswith(prefix):
            return prefix_map[prefix]
    return None


def crab_sextupole_type(name: str) -> tuple[str, str] | None:
    """``(type, letter)`` for a crab sextupole, or ``None``.

    The letter cycles A-D with the element index, so the four sextupoles of a
    crab group are distinguishable. A name without a parsable index falls back
    to 'A' rather than failing, matching the old behaviour.
    """
    for prefix in SC_PREFIXES:
        if name.startswith(prefix):
            try:
                index = int(name.split(".")[1])
            except (IndexError, ValueError):
                return (SC_TYPE, SC_LETTERS[0])
            return (SC_TYPE, SC_LETTERS[index % 4])
    return None


def letter_dipoles(
    names: dict[str, str], ordered_old_names: Iterable[str]
) -> dict[str, str]:
    """Letter the dipoles of each half-cell A, B, C, ...

    ``ordered_old_names`` gives the order along the ring in which the letters
    are handed out. Each lettered type counts on its own, so two types in one
    cell both start at A. Names of anything else are returned unchanged.
    """
    letters = DIPOLE_LETTER_CHOICES.upper()
    used: dict[tuple[str, str], int] = {}
    lettered = dict(names)
    for old_name in ordered_old_names:
        new_name = names.get(old_name, "")
        type_code, _, rest = new_name.partition(".")
        if type_code not in LETTERED_DIPOLE_TYPES:
            continue
        if not rest.startswith(DIPOLE_DEFAULT_LETTER):
            continue
        half_cell = rest[len(DIPOLE_DEFAULT_LETTER) :]
        index = used.get((type_code, half_cell), 0)
        if index >= len(letters):
            raise ValueError(
                f"more than {len(letters)} {type_code} dipoles in half-cell "
                f"{half_cell}: add letters to dipoles.letter_choices in "
                f"naming.yaml"
            )
        lettered[old_name] = f"{type_code}.{letters[index]}{half_cell}"
        used[(type_code, half_cell)] = index + 1
    return lettered


_CODE_CELL = re.compile(r"^([A-Z]+)\.[A-H]?(\d+)[LR](\d+)$")


def spacing_codes(names: dict[str, str], configuration: str) -> dict[str, str]:
    """Swap the type code of the magnets listed in ``spacing_codes``.

    Each rule picks a configuration, a sector and a range of cells, and maps
    old codes to new ones. The first matching rule wins.
    """
    rules_here = [
        rule for rule in _RULES.naming.get("spacing_codes", ())
        if rule["configuration"] == configuration
    ]
    renamed = dict(names)
    for old_name, new_name in names.items():
        match = _CODE_CELL.match(new_name)
        if not match:
            continue
        code, cell, sector = match.group(1), int(match.group(2)), int(match.group(3))
        for rule in rules_here:
            low, high = rule["cells"]
            if sector == rule["sector"] and low <= cell <= high and code in rule["codes"]:
                renamed[old_name] = rule["codes"][code] + new_name[len(code):]
                break
    return renamed


def format_name(
    type_code: str,
    cell: int,
    side: str,
    sector: int | str,
    letter: str | None = None,
) -> str:
    if letter:
        return f"{type_code}.{letter}{cell}{side}{sector}"
    return f"{type_code}.{cell}{side}{sector}"


def scheme3_name(
    old_name: str,
    element_type: str,
    cell: int,
    side: str,
    sector: int | str,
) -> str:
    """The new name of one magnet, or ``NOT YET DEFINED``."""
    if element_type == "Quadrupole":
        type_code = type_from_prefix(old_name, QUADRUPOLE_TYPES)
        if type_code is None:
            return format_name(UNDEFINED_TYPE, cell, side, sector)
        return format_name(type_code, cell, side, sector)

    if element_type == "RBend":
        insertion_type = type_from_prefix(old_name, INSERTION_DIPOLE_TYPES)
        if insertion_type is not None:
            # A lettered type carries the placeholder letter until
            # letter_dipoles hands out the real ones.
            letter = (
                DIPOLE_DEFAULT_LETTER
                if insertion_type in LETTERED_DIPOLE_TYPES
                else None
            )
            return format_name(insertion_type, cell, side, sector, letter)
        if any(old_name.startswith(prefix) for prefix in DIPOLE_PREFIXES):
            return format_name(
                DIPOLE_TYPE, cell, side, sector, DIPOLE_DEFAULT_LETTER
            )
        return format_name(UNDEFINED_TYPE, cell, side, sector)

    if element_type in ("Sextupole", "Multipole", "Octupole"):
        crab = crab_sextupole_type(old_name)
        if crab is not None:
            type_code, letter = crab
            return format_name(type_code, cell, side, sector, letter)
        type_code = type_from_prefix(old_name, SEXTUPOLE_TYPES)
        if type_code is None:
            return format_name(UNDEFINED_TYPE, cell, side, sector)
        return format_name(type_code, cell, side, sector)

    return format_name(UNDEFINED_TYPE, cell, side, sector)


# ── Segment walking ──────────────────────────────────────────────────────────

Element = tuple[str, float, str]


class _Walker:
    """Positions and segments of one configuration, in the legacy s convention.

    Kept as a small object rather than module state so two configurations can be
    built in one process, which the cross-configuration test needs.
    """

    def __init__(self, loaded: LoadedLattice, topology: Topology) -> None:
        self.loaded = loaded
        self.topology = topology
        self.circumference = loaded.circumference
        table = loaded.table
        self.elements: list[Element] = [
            (str(name), float(s), str(element_type))
            for name, s, element_type in zip(
                table.name, table.s, table.element_type
            )
            if str(element_type) in CELL_NUMBERING_TYPES
            and not str(name).startswith(DEVICE_PREFIXES_TO_SKIP)
        ]

    def marker_s(self, name: str) -> float:
        """Marker position in the twiss convention, as the old code used."""
        return self.loaded.twiss_at(name, "s")

    def shifted(self, s: float, s_reference: float, wrap: bool) -> float:
        return s + self.circumference if (wrap and s < s_reference) else s

    def in_range(self, s_low: float, s_high: float, wrap: bool) -> list[Element]:
        result = []
        for name, s, element_type in self.elements:
            if wrap:
                if s >= s_low - S_TOLERANCE or s <= s_high + S_TOLERANCE:
                    result.append((name, s, element_type))
            elif s_low - S_TOLERANCE <= s <= s_high + S_TOLERANCE:
                result.append((name, s, element_type))
        return result

    def arc_span(
        self, s0: float, s1: float
    ) -> tuple[list[Element], list[tuple[str, float]], float, float, bool]:
        """Elements of one arc, between two boundary positions."""
        wrap = s1 < s0
        elements = sorted(
            self.in_range(s0, s1, wrap),
            key=lambda item: self.shifted(item[1], s0, wrap),
        )
        quads = [(n, s) for n, s, t in elements if t == "Quadrupole"]
        return elements, quads, s0, s1, wrap

    def central_quad(
        self, quads: Sequence[tuple[str, float]], s0: float, s1: float
    ) -> tuple[str, float]:
        """The arc is split at the main quadrupole nearest its midpoint.

        Only quadrupoles of the declared polarity are considered, so that every
        arc is cut at an equivalent point in the cell structure and the two
        halves have the same composition. Taking the nearest quadrupole of any
        family would cut one arc after a focusing quad and another after a
        defocusing one.
        """
        s_mid = circular_midpoint(s0, s1, self.circumference)
        candidates = [
            (n, s)
            for n, s in quads
            if any(n.startswith(p) for p in ARC_SPLIT_QUAD_PREFIXES)
        ]
        if not candidates:
            raise ValueError(
                f"no quadrupole of any {ARC_SPLIT_QUAD_POLARITY} main family "
                f"{list(ARC_SPLIT_QUAD_PREFIXES)} in the arc between s={s0} "
                f"and s={s1}, so it cannot be split into R and L halves. "
                f"Either the quadrupole entry's family_groups."
                f"{ARC_SPLIT_QUAD_POLARITY} in circuits.yaml lists no family "
                f"that "
                f"recurs through the arc, or naming.yaml "
                f"arc_split_quad_polarity names the wrong polarity."
            )
        return min(
            candidates,
            key=lambda item: circular_distance(item[1], s_mid, self.circumference),
        )


def _upstream_quad_right(
    s: float, quads: Sequence[tuple[str, float]]
) -> tuple[str, float] | None:
    """Nearest quadrupole at or before ``s`` — towards the IP on the R side."""
    candidates = [(n, qs) for n, qs in quads if qs <= s + S_TOLERANCE]
    return max(candidates, key=lambda item: item[1]) if candidates else None


def _upstream_quad_left(
    s: float, quads: Sequence[tuple[str, float]]
) -> tuple[str, float] | None:
    """Nearest quadrupole at or after ``s`` — towards the IP on the L side."""
    candidates = [(n, qs) for n, qs in quads if qs >= s - S_TOLERANCE]
    return min(candidates, key=lambda item: item[1]) if candidates else None


def _nearest_quad(
    s: float, quads: Sequence[tuple[str, float]], circumference: float
) -> tuple[str, float] | None:
    if not quads:
        return None
    return min(
        quads, key=lambda item: circular_distance(s, item[1], circumference)
    )


def _assign_cells(
    walker: _Walker,
    elements: Sequence[Element],
    quads: Sequence[tuple[str, float]],
    cell_of_quad: dict[str, int],
    side: str,
    sector: int | str,
) -> dict[str, str]:
    """Name every non-quadrupole magnet after its adjoining quadrupole.

    A sextupole or an octupole takes the *nearest* quadrupole when one is within
    the girder distance, because it sits on the same girder as its quadrupole and
    can be on either side of it. Everything else takes the quadrupole towards
    the IP, or the first one out from it if there is none in between.
    """
    names: dict[str, str] = {}
    for name, s, element_type in elements:
        if element_type in ("Quadrupole", "Marker"):
            continue

        quad = None
        if element_type in ("Sextupole", "Octupole"):
            candidate = _nearest_quad(s, quads, walker.circumference)
            if candidate is not None and (
                circular_distance(s, candidate[1], walker.circumference)
                <= SAME_GIRDER_MAX_DISTANCE + S_TOLERANCE
            ):
                quad = candidate

        if quad is None:
            quad = (
                _upstream_quad_right(s, quads)
                if side == "R"
                else _upstream_quad_left(s, quads)
            )
        if quad is None and quads:
            # Between the IP and the first quadrupole: take that quadrupole. It
            # has the lowest s on the R side and the highest on the L side.
            closest_to_ip = min if side == "R" else max
            quad = closest_to_ip(quads, key=lambda item: item[1])

        names[name] = (
            scheme3_name(name, element_type, cell_of_quad[quad[0]], side, sector)
            if quad is not None
            else "NOT FOUND"
        )
    return names


def name_arc(
    walker: _Walker, arc: ArcDefinition, topology: Topology
) -> dict[str, str]:
    """New names for every magnet between the centres of two straights.

    The span runs from the centre of the right-hand straight, outward through
    its insertion and DS, across the arc to its midpoint, and symmetrically back
    in to the centre of the left-hand straight. Cells are numbered from the IP
    outward on each side, with a different offset per region.
    """
    right_ip, left_ip = arc.right_ip, arc.left_ip

    s_ip_r = topology.straight_centres[right_ip]
    s_ip_l = topology.straight_centres[left_ip]
    # Boundaries come from the topology, not from the marker positions, so a
    # decision that moves a boundary moves it for cell numbering too.
    s_ds_r = topology.boundary_s("DS_R", right_ip)
    s_arc_r = topology.boundary_s("ARC", right_ip)
    s_arc_l = topology.boundary_s("DS_L", left_ip)
    s_ds_l = topology.boundary_s("INS", left_ip)

    wrap_ins_r = s_ds_r < s_ip_r
    wrap_ds_r = s_arc_r < s_ds_r
    wrap_ins_l = s_ip_l < s_ds_l
    wrap_ds_l = s_ds_l < s_arc_l

    elements_arc, quads_arc, s0, s1, _ = walker.arc_span(s_arc_r, s_arc_l)
    central_name, central_s = walker.central_quad(quads_arc, s0, s1)

    # ── right side, numbered outward from the IP ──
    ins_r = sorted(
        [
            item
            for item in walker.in_range(s_ip_r, s_ds_r, wrap_ins_r)
            if (
                not wrap_ins_r
                and item[1] > s_ip_r + S_TOLERANCE
                and item[1] < s_ds_r - S_TOLERANCE
            )
            or (
                wrap_ins_r
                and (
                    item[1] > s_ip_r + S_TOLERANCE
                    or item[1] < s_ds_r - S_TOLERANCE
                )
            )
        ],
        key=lambda item: item[1],
    )
    # A magnet straddling the straight centre belongs to the R side.
    already = {name for name, _, _ in ins_r}
    ins_r = sorted(
        ins_r
        + [
            entry
            for entry in topology.straddlers.get(right_ip, ())
            if entry[0] not in already
        ],
        key=lambda item: item[1],
    )
    quads_ins_r = [(n, s) for n, s, t in ins_r if t == "Quadrupole"]

    ds_r = sorted(
        [
            item
            for item in walker.in_range(s_ds_r, s_arc_r, wrap_ds_r)
            if (
                not wrap_ds_r
                and item[1] >= s_ds_r - S_TOLERANCE
                and item[1] < s_arc_r - S_TOLERANCE
            )
            or (
                wrap_ds_r
                and (
                    item[1] >= s_ds_r - S_TOLERANCE
                    or item[1] < s_arc_r - S_TOLERANCE
                )
            )
        ],
        key=lambda item: item[1],
    )
    quads_ds_r = [(n, s) for n, s, t in ds_r if t == "Quadrupole"]

    # The central quadrupole goes to the right-hand side as beam 1 sees it,
    # whichever beam is being named, so that both give it the same cell. For a
    # mirrored beam that is its own left-hand side.
    central_is_right = not is_mirrored(walker.loaded.beam)
    # A sextupole sharing the central girder stays with it, even from the other
    # side of the cut: it takes that quadrupole's cell.
    central_girder = {central_name} | {
        name
        for name, s, element_type in elements_arc
        if element_type == "Sextupole"
        and circular_distance(s, central_s, walker.circumference)
        <= SAME_GIRDER_MAX_DISTANCE + S_TOLERANCE
    }

    def is_right(item: Element) -> bool:
        if item[0] in central_girder:
            return central_is_right
        return item[1] < central_s

    arc_r = sorted(
        [
            item
            for item in elements_arc
            if item[1] >= s_arc_r - S_TOLERANCE and is_right(item)
        ],
        key=lambda item: item[1],
    )
    quads_arc_r = [(n, s) for n, s, t in arc_r if t == "Quadrupole"]

    cell_r: dict[str, int] = {}
    for offset, quad_list in (
        (INSERTION_FIRST_CELL, quads_ins_r),
        (DS_CELL_OFFSET, quads_ds_r),
        (ARC_CELL_OFFSET, quads_arc_r),
    ):
        for position, (name, _) in enumerate(quad_list):
            cell_r[name] = offset + position

    # ── left side, numbered outward from the IP, i.e. reversed in s ──
    arc_l = sorted(
        [
            item
            for item in elements_arc
            if not is_right(item) and item[1] <= s_arc_l + S_TOLERANCE
        ],
        key=lambda item: item[1],
    )
    quads_arc_l = [(n, s) for n, s, t in arc_l if t == "Quadrupole"]

    ds_l = sorted(
        [
            item
            for item in walker.in_range(s_arc_l, s_ds_l, wrap_ds_l)
            if (
                not wrap_ds_l
                and item[1] > s_arc_l + S_TOLERANCE
                and item[1] <= s_ds_l + S_TOLERANCE
            )
            or (
                wrap_ds_l
                and (
                    item[1] > s_arc_l + S_TOLERANCE
                    or item[1] <= s_ds_l + S_TOLERANCE
                )
            )
        ],
        key=lambda item: item[1],
    )
    quads_ds_l = [(n, s) for n, s, t in ds_l if t == "Quadrupole"]

    ins_l = sorted(
        [
            item
            for item in walker.in_range(s_ds_l, s_ip_l, wrap_ins_l)
            if (
                not wrap_ins_l
                and item[1] > s_ds_l + S_TOLERANCE
                and item[1] < s_ip_l - S_TOLERANCE
            )
            or (
                wrap_ins_l
                and (
                    item[1] > s_ds_l + S_TOLERANCE
                    or item[1] < s_ip_l - S_TOLERANCE
                )
            )
        ],
        key=lambda item: item[1],
    )
    # The straddler was claimed by the R side, so drop it here.
    straddling = topology.straddler_names(left_ip)
    ins_l = [item for item in ins_l if item[0] not in straddling]
    quads_ins_l = [(n, s) for n, s, t in ins_l if t == "Quadrupole"]

    cell_l: dict[str, int] = {}
    for offset, quad_list in (
        (INSERTION_FIRST_CELL, quads_ins_l),
        (DS_CELL_OFFSET, quads_ds_l),
        (ARC_CELL_OFFSET, quads_arc_l),
    ):
        for position, (name, _) in enumerate(reversed(quad_list)):
            cell_l[name] = offset + position

    # ── names ──
    names: dict[str, str] = {}
    for quad_name, cell in cell_r.items():
        names[quad_name] = scheme3_name(
            quad_name, "Quadrupole", cell, "R", arc.right_sector
        )
    for quad_name, cell in cell_l.items():
        names[quad_name] = scheme3_name(
            quad_name, "Quadrupole", cell, "L", arc.left_sector
        )

    names.update(
        _assign_cells(
            walker,
            ins_r + ds_r + arc_r,
            quads_ins_r + quads_ds_r + quads_arc_r,
            cell_r,
            "R",
            arc.right_sector,
        )
    )
    names.update(
        _assign_cells(
            walker,
            arc_l + ds_l + ins_l,
            quads_arc_l + quads_ds_l + quads_ins_l,
            cell_l,
            "L",
            arc.left_sector,
        )
    )
    return names


#: The side letter of a name, between its cell number and its sector.
_SIDE = re.compile(r"(?<=\d)[LR](?=\d+$)")


def _outward_from_the_ip(walker: _Walker, names: dict[str, str]) -> list[str]:
    """The dipoles, ordered so that each half-cell starts nearest its IP.

    Takes names still in the beam's own direction: right of the IP the distance
    from it grows with s, left of it the distance shrinks.
    """
    along = [name for name, _, kind in walker.elements if kind == "RBend"]

    def side(old_name: str) -> str:
        match = _SIDE.search(names.get(old_name, ""))
        return match.group(0) if match else ""

    return [n for n in along if side(n) == "R"] + [
        n for n in reversed(along) if side(n) == "L"
    ]


def beam_name(name: str, beam: int) -> str:
    """The final name: L and R as beam 1 sees them, plus the beam suffix.

    ``name`` is written from the beam's own direction. A name without a cell,
    such as an unnamed one, is returned unchanged.
    """
    match = _SIDE.search(name)
    if not match:
        return name
    if is_mirrored(beam):
        other = {"L": "R", "R": "L"}[match.group(0)]
        name = name[: match.start()] + other + name[match.end() :]
    return f"{name}.{beam_label(beam)}"


def build_names(
    loaded: LoadedLattice, topology: Topology, *, verbose: bool = False
) -> dict[str, str]:
    """New name for every magnet in the ring, keyed by old (lattice) name."""
    walker = _Walker(loaded, topology)
    names: dict[str, str] = {}
    for arc in arc_definitions(topology):
        names.update(name_arc(walker, arc, topology))
        if verbose:
            print(f"  {arc.label} done")
    names = letter_dipoles(names, _outward_from_the_ip(walker, names))
    names = spacing_codes(names, loaded.layout.configuration)
    names = {old: beam_name(new, loaded.beam) for old, new in names.items()}
    loaded.assert_line_unchanged("after naming")
    return names


# ── Descriptions ─────────────────────────────────────────────────────────────


def describe(family: str, element_type: str) -> str:
    """Description of a magnet, or ``''`` when no rule matches.

    Rules come from ``catalogue_rules/<version>/descriptions.yaml``, are scoped by element
    type, and are tried in order: **first match wins**. An empty result is a
    gap, not a default -- every magnet must get a description or be
    listed as undescribed in the coverage report.

    The rule file currently declares ``ordering: legacy``, which reproduces bug
    B6: its generic ``^MBD`` rule precedes the specific RF ones, so every
    ``MBD*_RF`` and ``MBD*_INJ`` dipole is described as "Main dipole". Those
    shadowed rules are marked ``unreachable: true`` in the file so the reorder
    is a visible change.
    """
    upper = family.upper()
    for rule in _RULES.descriptions:
        if rule.element_type != element_type:
            continue
        if rule.pattern.search(upper):
            return rule.text
    return ""


def unreachable_description_rules() -> list[str]:
    """Rules that can never match because an earlier rule shadows them.

    Computed, not trusted: the ``unreachable`` flag in the rule file is a claim,
    and this checks it. Reported by the coverage report so a shadowed rule
    cannot sit unnoticed: every rule must match something.
    """
    shadowed = []
    for index, rule in enumerate(_RULES.descriptions):
        for earlier in _RULES.descriptions[:index]:
            if earlier.element_type != rule.element_type:
                continue
            # A rule is shadowed when everything it matches, an earlier rule
            # matches too. Tested on the rule's own pattern source, which is
            # exact for the prefix-style rules used here.
            if rule.pattern.pattern.startswith(
                earlier.pattern.pattern.rstrip("$")
            ) and earlier.pattern.pattern.rstrip("$") != rule.pattern.pattern:
                shadowed.append(rule.pattern.pattern)
                break
    return shadowed


def undescribed_families(
    rows: Iterable[dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    """Families no description rule matches, for the coverage report."""
    summary: dict[str, dict[str, Any]] = {}
    for row in rows:
        if describe(row["family"], row["element_type"]):
            continue
        entry = summary.setdefault(
            row["family"], {"count": 0, "element_types": set()}
        )
        entry["count"] += 1
        entry["element_types"].add(row["element_type"])
    return summary


def undefined_families(
    names: dict[str, str], rows: Iterable[dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    """Families that received no type code, for the coverage report.

    Returns family -> count, element types and regions, so the gap is reported
    with enough context for the naming-scheme owner to act on it.
    """
    summary: dict[str, dict[str, Any]] = {}
    for row in rows:
        new_name = names.get(row["name"], "")
        if not new_name.startswith(UNDEFINED_TYPE):
            continue
        entry = summary.setdefault(
            row["family"],
            {"count": 0, "element_types": set(), "regions": set()},
        )
        entry["count"] += 1
        entry["element_types"].add(row["element_type"])
        if "region" in row:
            entry["regions"].add(row["region"])
    return summary
