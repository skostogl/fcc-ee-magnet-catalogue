"""Regions of the ring, derived from the lattice markers.

The ring is divided into insertions (INS), dispersion suppressors (DS) and arcs
(ARC) by four families of marker placed by the acc-models script
``generate_models/001b_insert_markers.py``:

``end_ds_start_straight_<ip>``
    exit of the DS on the L side -> the insertion begins
``end_straight_start_ds_<ip>``
    the insertion ends -> the DS on the R side begins
``end_ds_start_arc_<ip>``
    the DS on the R side ends -> the arc begins
``end_arc_start_ds_<ip>``
    the arc ends -> the DS on the L side of the next IP begins

A missing marker, or markers out of ring order, stops the build before anything
is computed.

Two label styles, both produced from one set of transitions so they cannot
disagree:

* ``circuit`` — ``INS_ipd``, ``DS_ipd_r``, ``ARC_ipd_ipf``; a stable key.
* ``display`` — ``INS3``, ``DS3R``, ``ARC34``; for the readable catalogues.

Regions are assigned by walking the element list and switching at each boundary
marker: see :func:`assign_regions_by_order`. :func:`assign_region_legacy` is the
older position-based rule, kept because its failure mode is instructive.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence

from catalogue import rules
from catalogue.lattice import (
    LoadedLattice,
    element_length,
    is_mirrored,
    marker_positions,
    strip_beam_suffix,
)

# FCC-ee data below comes from topology.yaml and machine.yaml, read once.

_RULES = rules.load()

#: Marker name fragment -> the region kind that *starts* at that marker.
MARKER_PATTERNS: dict[str, str] = dict(_RULES.topology["marker_patterns"])

#: IP name -> sector number, for the display labels.
IP_SECTOR: dict[str, int] = dict(_RULES.topology["ip_sector"])

#: Markers delimiting a straight, used to compute its centre.
STRAIGHT_START_PATTERN: str = _RULES.topology["straight_markers"]["start"]
STRAIGHT_END_PATTERN: str = _RULES.topology["straight_markers"]["end"]

#: Tolerance of the legacy position-based assignment. Only that rule needs it;
#: order-based assignment has no tie to break.
LEGACY_REGION_EPS: float = _RULES.machine["tolerances"]["legacy_region_eps"]

#: Element types that can straddle a straight centre, and so need a side.
STRADDLE_TYPES: tuple[str, ...] = tuple(_RULES.topology["straddle_types"])

# ─────────────────────────────────────────────────────────────────────────────


class TopologyError(RuntimeError):
    """Raised when the lattice does not carry the markers the regions need."""


@dataclass(frozen=True)
class Transition:
    """A region boundary: the region that starts at this point of the ring."""

    s: float
    index: int
    marker: str
    ip: str
    kind: str
    circuit_label: str
    display_label: str


@dataclass
class Topology:
    """The region skeleton of one configuration."""

    transitions: list[Transition]
    straight_centres: dict[str, float]
    straddlers: dict[str, list[tuple[str, float, str]]]
    circumference: float
    arc_order: list[str] = field(default_factory=list)

    def straddler_names(self, ip: str) -> set[str]:
        return {name for name, _, _ in self.straddlers.get(ip, ())}

    def boundary(self, kind: str, ip: str) -> Transition:
        """The transition that opens region ``kind`` at ``ip``.

        Region assignment and cell numbering both ask through here, so moving a
        boundary moves it for every consumer at once.
        """
        for transition in self.transitions:
            if transition.kind == kind and transition.ip == ip:
                return transition
        raise TopologyError(
            f"no {kind!r} boundary at {ip!r}; the marker set is incomplete. "
            f"Every straight needs all four boundary markers."
        )

    def boundary_s(self, kind: str, ip: str) -> float:
        return self.boundary(kind, ip).s

    @property
    def all_straddlers(self) -> list[tuple[str, str, float]]:
        """Every straddler as (ip, name, s_centre), for the build log."""
        return [
            (ip, name, self.straight_centres[ip])
            for ip, entries in sorted(self.straddlers.items())
            for name, _, _ in entries
        ]


# ── Marker interpretation ────────────────────────────────────────────────────


def marker_kind(name: str) -> str | None:
    """Which marker family a name belongs to, or ``None``.

    Longest fragment first: ``end_ds_start_straight`` and ``end_ds_start_arc``
    share a prefix, so a shortest-first scan would mislabel them.
    """
    for pattern in sorted(MARKER_PATTERNS, key=len, reverse=True):
        if pattern in name:
            return MARKER_PATTERNS[pattern]
    return None


def ip_of(marker: str) -> str:
    """``end_ds_start_arc_ipd.p`` -> ``ipd``; the IP a marker belongs to.

    The IP is found among the names declared in ``ip_sector`` rather than taken
    as the last word, because a marker may carry a qualifier after it:
    ``end_ds_start_straight_iph_high_energy`` belongs to ``iph``, and reading
    the tail would invent an IP called ``energy``.
    """
    tokens = strip_beam_suffix(marker).split("_")
    for token in reversed(tokens):
        if token in IP_SECTOR:
            return token
    raise TopologyError(
        f"marker {marker!r} names no known IP; topology.yaml declares "
        f"{sorted(IP_SECTOR)}"
    )


#: Region kind -> the marker fragment that opens it, inverted from the rules.
_FRAGMENT_OF_KIND: dict[str, str] = {
    kind: fragment for fragment, kind in MARKER_PATTERNS.items()
}


def marker_name(kind: str, ip: str) -> str:
    """Name of the marker that opens region ``kind`` at ``ip``.

    Built from ``marker_patterns`` in the rules, so no marker name is spelled
    out in the code. ``kind`` is one of the region kinds declared there.
    """
    try:
        fragment = _FRAGMENT_OF_KIND[kind]
    except KeyError:
        raise TopologyError(
            f"unknown region kind {kind!r}; topology.yaml declares "
            f"{sorted(_FRAGMENT_OF_KIND)}"
        ) from None
    return f"{fragment}_{ip}"


def build_transitions(
    marker_s: dict[str, float],
    element_index: dict[str, int],
    *,
    mirrored: bool = False,
) -> list[Transition]:
    """Sorted region boundaries from the marker positions.

    With ``mirrored``, the display labels swap L and R (``DS1R`` <-> ``DS1L``,
    ``ARC21`` -> ``ARC12``), so that both beams give a place the same label.
    The circuit labels stay in the beam's own direction.

    An ARC label needs the IP at the far end, taken from the next
    ``end_arc_start_ds`` marker: that is how the arc sequence comes from the
    lattice rather than from a beam-dependent table.
    """
    candidates = [
        (name, float(s), kind)
        for name, s in marker_s.items()
        if (kind := marker_kind(name)) is not None
    ]
    if not candidates:
        raise TopologyError(
            "no region markers found. Expected names containing one of "
            f"{sorted(MARKER_PATTERNS)}; the catalogue cannot build regions "
            "without them."
        )

    # Sort by s, then by position in the line, so two markers sharing an s keep
    # their ring order rather than an arbitrary dictionary order.
    candidates.sort(key=lambda item: (item[1], element_index.get(item[0], 0)))
    ordered_names = [name for name, _, _ in candidates]

    transitions: list[Transition] = []
    for position, (name, s, kind) in enumerate(candidates):
        ip = ip_of(name)
        sector = IP_SECTOR.get(ip, "?")

        if kind == "ARC":
            far_ip = _next_arc_end_ip(ordered_names, position)
            circuit_label = f"ARC_{ip}_{far_ip}"
            ends = [sector, IP_SECTOR.get(far_ip, "?")]
            if mirrored:
                ends.reverse()
            display_label = f"ARC{ends[0]}{ends[1]}"
        elif kind == "DS_R":
            circuit_label = f"DS_{ip}_r"
            display_label = f"DS{sector}{'L' if mirrored else 'R'}"
        elif kind == "DS_L":
            circuit_label = f"DS_{ip}_l"
            display_label = f"DS{sector}{'R' if mirrored else 'L'}"
        else:
            circuit_label, display_label = f"INS_{ip}", f"INS{sector}"

        transitions.append(
            Transition(
                s=s,
                index=element_index.get(name, -1),
                marker=name,
                ip=ip,
                kind=kind,
                circuit_label=circuit_label,
                display_label=display_label,
            )
        )
    return transitions


def _next_arc_end_ip(ordered_names: Sequence[str], position: int) -> str:
    """IP of the next ``end_arc_start_ds`` marker, wrapping over the ring."""
    rotated = list(ordered_names[position + 1 :]) + list(ordered_names[: position + 1])
    for name in rotated:
        if marker_kind(name) == "DS_L":
            return ip_of(name)
    raise TopologyError(
        "an arc starts but no end_arc_start_ds marker follows it anywhere in "
        "the ring; the marker set is incomplete."
    )


def check_marker_preconditions(transitions: Sequence[Transition]) -> None:
    """Verify the markers before anything is computed.

    Checks that every IP has all four markers, and that around the ring the
    kinds follow the expected cycle for each straight. Raising here turns a
    silently mislabelled catalogue into an actionable lattice complaint.
    """
    if not transitions:
        raise TopologyError("no region transitions to check")

    by_ip: dict[str, set[str]] = {}
    for transition in transitions:
        by_ip.setdefault(transition.ip, set()).add(transition.kind)

    expected_kinds = set(MARKER_PATTERNS.values())
    incomplete = {
        ip: sorted(expected_kinds - kinds)
        for ip, kinds in by_ip.items()
        if kinds != expected_kinds
    }
    if incomplete:
        raise TopologyError(
            f"incomplete marker set. Missing kinds per IP: "
            f"{incomplete}. Expected all of {sorted(expected_kinds)} at every IP."
        )

    # Ring order: an insertion must be followed by its own DS_R, and an arc must
    # be entered from a DS_R and left into a DS_L.
    sequence = [(t.ip, t.kind) for t in transitions]
    for position, (ip, kind) in enumerate(sequence):
        following = sequence[(position + 1) % len(sequence)]
        if kind == "INS" and following != (ip, "DS_R"):
            raise TopologyError(
                f"markers out of ring order: the insertion at "
                f"{ip} is followed by {following}, expected ({ip}, 'DS_R'). "
                f"Each straight must read INS -> DS_R -> ARC."
            )
        if kind == "DS_R" and following != (ip, "ARC"):
            raise TopologyError(
                f"markers out of ring order: the right-side DS "
                f"at {ip} is followed by {following}, expected ({ip}, 'ARC')."
            )


def arc_order(transitions: Sequence[Transition]) -> list[str]:
    """Arc circuit labels in ring order, each once."""
    seen: set[str] = set()
    ordered = []
    for transition in transitions:
        if transition.kind == "ARC" and transition.circuit_label not in seen:
            ordered.append(transition.circuit_label)
            seen.add(transition.circuit_label)
    return ordered


# ── Straight centres and straddlers ─────────────────────────────────


def circular_midpoint(s_start: float, s_end: float, circumference: float) -> float:
    """Midpoint between two s positions, going forwards from start to end."""
    if s_end >= s_start:
        return 0.5 * (s_start + s_end)
    return ((s_start + s_end + circumference) * 0.5) % circumference


def circular_distance(s1: float, s2: float, circumference: float) -> float:
    """Shortest distance between two s positions around the ring."""
    d = abs(s1 - s2)
    return min(d, circumference - d)


def straight_centres(
    marker_s: dict[str, float], circumference: float
) -> dict[str, float]:
    """Centre of each straight, computed and never inserted.

    Computed, never inserted: inserting at a position inside a thick element
    makes xtrack slice it and the magnet drops out of the catalogue. The centre
    is only a numbering origin.
    """
    bounds: dict[str, dict[str, float]] = {}
    for name, s in marker_s.items():
        if STRAIGHT_START_PATTERN in name:
            bounds.setdefault(ip_of(name), {})["start"] = float(s)
        elif STRAIGHT_END_PATTERN in name:
            bounds.setdefault(ip_of(name), {})["end"] = float(s)

    return {
        ip: circular_midpoint(edges["start"], edges["end"], circumference)
        for ip, edges in sorted(bounds.items())
        if "start" in edges and "end" in edges
    }


def find_straddlers(
    loaded: LoadedLattice, centres: dict[str, float]
) -> dict[str, list[tuple[str, float, str]]]:
    """Magnets containing a straight centre strictly inside their body.

    Such a magnet has no side by position alone. It goes to the R side, so
    both sides carry the same number of cells.
    """
    straddlers: dict[str, list[tuple[str, float, str]]] = {}
    table = loaded.table
    rows = [
        (str(name), float(s), str(element_type))
        for name, s, element_type in zip(table.name, table.s, table.element_type)
        if str(element_type) in STRADDLE_TYPES
    ]

    for ip, centre in centres.items():
        for name, s, element_type in rows:
            if s < centre < s + element_length(loaded, name):
                straddlers.setdefault(ip, []).append((name, s, element_type))
    return straddlers


# ── Region assignment ────────────────────────────────────────────────────────


def assign_region_legacy(
    s_element: float,
    transitions: Sequence[Transition],
    *,
    style: str = "circuit",
    eps: float = LEGACY_REGION_EPS,
) -> str:
    """The old position-based assignment, reproduced exactly. **Buggy.**

    An element takes the region of the last transition at or before it, within
    ``eps``, starting from the last region so the insertion crossing s = 0
    wraps.

    It compares two different sources of s -- transitions from the twiss table,
    elements from the element table -- which disagree by a few times 1e-9 m.
    With ``eps`` below that, a magnet on its marker tests as *before* the
    transition, the boundary slips by one element and the adjacent circuit
    loses a magnet. Kept for reproducibility; nothing uses it.
    """
    attribute = "circuit_label" if style == "circuit" else "display_label"
    region = getattr(transitions[-1], attribute)
    for transition in transitions:
        if s_element >= transition.s - eps:
            region = getattr(transition, attribute)
        else:
            break
    return region


def assign_regions_by_order(
    loaded: LoadedLattice,
    transitions: Sequence[Transition],
    *,
    style: str = "circuit",
) -> dict[str, str]:
    """Region of every element, by position in the line.

    Each element belongs to the region of the last boundary before it in
    ``line.get_table()`` order, cycling over the end of the line so the
    insertion crossing s = 0 wraps.

    No position comparison, so no tolerance and no tie. Returns name -> region
    for the whole ring, computed once.
    """
    attribute = "circuit_label" if style == "circuit" else "display_label"
    ordered = sorted(transitions, key=lambda t: t.index)
    if not ordered:
        raise TopologyError("no transitions to assign regions from")
    if ordered[0].index < 0:
        raise TopologyError(
            "a region marker is not present in the element table, so regions "
            "cannot be assigned by order"
        )

    boundaries = [(t.index, getattr(t, attribute)) for t in ordered]
    # Elements before the first boundary belong to the ring's last region.
    current = boundaries[-1][1]
    next_boundary = 0

    regions: dict[str, str] = {}
    for index, name in enumerate(loaded.table.name):
        while (
            next_boundary < len(boundaries)
            and boundaries[next_boundary][0] <= index
        ):
            current = boundaries[next_boundary][1]
            next_boundary += 1
        regions[str(name)] = current
    return regions


def extend_ds_to_whole_cell(
    loaded: LoadedLattice, transitions: Sequence[Transition]
) -> list[Transition]:
    """**TEMPORARY.** Move each DS boundary by one quadrupole.

    A dispersion suppressor should begin and end with a whole cell: its first
    magnet is the quadrupole just before its first dipole, and on the L side the
    quadrupole on the IP side of its last dipole. No cell is
    then split between an insertion and a DS.

    acc-models places the marker at the first dipole, leaving that quadrupole
    in the insertion; since a dipole takes the cell of its adjoining quadrupole,
    the first dipoles of each DS inherit an insertion cell number.

    The proper fix is to move the marker in acc-models
    ``001b_insert_markers.py``. When that lands, set
    ``extend_ds_to_whole_cell: false`` and delete this.

    Returns a new transition list; nothing is modified in place.
    """
    table = loaded.table
    names = [str(n) for n in table.name]
    positions = [float(s) for s in table.s]
    types = [str(t) for t in table.element_type]

    def step(start: int, direction: int, wanted: str) -> int | None:
        index = start + direction
        while 0 <= index < len(names):
            if types[index] == wanted:
                return index
            index += direction
        return None

    adjusted: list[Transition] = []
    for transition in transitions:
        if transition.kind not in ("DS_R", "INS") or transition.index < 0:
            adjusted.append(transition)
            continue

        if transition.kind == "DS_R":
            # The DS opens here. Pull the boundary back to the quadrupole that
            # precedes its first dipole, so that quadrupole joins the DS.
            dipole = step(transition.index, +1, "RBend")
            quad = step(dipole, -1, "Quadrupole") if dipole is not None else None
            if quad is None:
                adjusted.append(transition)
                continue
            new_index, new_s = quad, positions[quad]
        else:
            # The insertion opens here, so the DS on the L side ends here. Push
            # the boundary past the quadrupole that follows its last dipole.
            dipole = step(transition.index, -1, "RBend")
            quad = step(dipole, +1, "Quadrupole") if dipole is not None else None
            if quad is None:
                adjusted.append(transition)
                continue
            new_index = quad + 1
            new_s = positions[quad] + element_length(loaded, names[quad])

        adjusted.append(
            Transition(
                s=new_s,
                index=new_index,
                marker=transition.marker,
                ip=transition.ip,
                kind=transition.kind,
                circuit_label=transition.circuit_label,
                display_label=transition.display_label,
            )
        )

    adjusted.sort(key=lambda t: t.index)
    return adjusted


def build_topology(
    loaded: LoadedLattice,
    *,
    check: bool = True,
    extend_ds: bool | None = None,
) -> Topology:
    """Assemble the region skeleton of one configuration.

    Parameters
    ----------
    loaded
        A lattice from :func:`catalogue.lattice.load_lattice`.
    check
        Verify that the markers are present and in ring order. Only switch
        this off to inspect a lattice known to be incomplete.
    extend_ds
        Override ``extend_ds_to_whole_cell`` from the rules. ``None`` uses the
        rule; ``False`` gives the skeleton as the markers place it.

    Transition positions come from the twiss table, which only
    :func:`assign_region_legacy` depends on.
    """
    marker_s_table = marker_positions(loaded)
    element_index = {str(name): i for i, name in enumerate(loaded.table.name)}

    marker_s_twiss = {
        name: loaded.twiss_at(name, "s") for name in marker_s_table
    }
    marker_s_twiss = {
        name: s if s == s else marker_s_table[name]  # NaN -> fall back to table
        for name, s in marker_s_twiss.items()
    }

    transitions = build_transitions(
        marker_s_twiss, element_index, mirrored=is_mirrored(loaded.beam)
    )
    if check:
        check_marker_preconditions(transitions)

    # TEMPORARY. Checked before the adjustment, since the adjustment moves
    # boundaries off their markers on purpose. `extend_ds` overrides the rule,
    # which lets a caller build the un-adjusted skeleton for comparison.
    extend_whole_cell = (
        _RULES.topology.get("extend_ds_to_whole_cell", False)
        if extend_ds is None
        else extend_ds
    )
    if extend_whole_cell:
        transitions = extend_ds_to_whole_cell(loaded, transitions)

    centres = straight_centres(marker_s_twiss, loaded.circumference)
    topology = Topology(
        transitions=transitions,
        straight_centres=centres,
        straddlers=find_straddlers(loaded, centres),
        circumference=loaded.circumference,
        arc_order=arc_order(transitions),
    )

    loaded.assert_line_unchanged("after building the topology")
    return topology
