"""Beam-2 hardware columns: which magnet of the other beam sits opposite.

The columns are always present, so a consumer never has to branch on whether
beam-2 information exists. With a beam-2 lattice available the entries come
from a **geometric match** (``partner_source = lattice``); without one they are
empty. A rule-based derivation for twin-aperture arc magnets is not yet written
and would report ``partner_source = rule``.

How the match works:

1. Survey both beams, each from its own initial angle — beam 2 runs the other
   way round the ring and starts at ``pi - theta0``.
2. Interpolate the beam-2 trajectory densely and index it with a KD-tree. This
   is used **only to locate** the nearest station on the other beam's path.
3. For each magnet, take its *centre*, find the nearest station, then look for a
   beam-2 magnet **of the same element type** whose span contains or nearly
   contains that station.
4. Report the separations between the two magnet *centres* — not between a
   centre and an interpolated point, which would be a different quantity.

Two details that matter:

* the longitudinal tolerance is deliberately *not* the inter-beam distance.
  Two beams can legitimately be metres apart in an insertion; what must be small
  is how far the candidate's span is from the located station.
* the assignment is **one-to-one**. Without that, two neighbouring magnets can
  both claim the same long beam-2 magnet when their nearest stations fall inside
  the same span.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

import numpy as np

from catalogue import rules
from catalogue.lattice import LoadedLattice, element_length
from catalogue.strengths import MAGNET_TYPES, survey_theta0

_RULES = rules.load()

#: Columns the match fills. Always present, empty when there is no partner beam.
PARTNER_COLUMNS = (
    "partner_beam",
    "partner_name",
    "partner_source",
    "partner_status",
    "partner_s",
    "partner_longitudinal_offset",
    "sep_h",
    "sep_v",
    "sep_3d",
    "partner_trajectory_distance",
)

#: Of those, the ones holding text rather than a number.
_TEXT_COLUMNS = frozenset({"partner_name", "partner_source", "partner_status"})

#: A candidate is accepted only if its span lies within this of the located
#: station. Not an inter-beam distance: see the module docstring.
MATCH_MAX_LONGITUDINAL_OFFSET = 0.25  # [m]

#: Stations used to interpolate the partner trajectory.
TRAJECTORY_POINTS = 360_000

NO_PARTNER = "PARTNER LATTICE NOT AVAILABLE"


@dataclass
class MatchSummary:
    """What the match achieved, for the build log and the report."""

    matched: int = 0
    by_status: dict[str, int] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.by_status is None:
            self.by_status = {}


def _survey_arrays(loaded: LoadedLattice) -> tuple[np.ndarray, np.ndarray, dict]:
    """Unique, increasing s and the matching XYZ, plus a name → index map.

    Interpolation needs strictly increasing s; a lattice has repeated positions
    at zero-length elements, so duplicates are collapsed.
    """
    survey = loaded.survey(survey_theta0(loaded.beam))
    s = np.asarray(survey["s"], dtype=float)
    xyz = np.column_stack(
        [np.asarray(survey[axis], dtype=float) for axis in ("X", "Y", "Z")]
    )
    unique_s, index = np.unique(s, return_index=True)
    names = {str(name): i for i, name in enumerate(survey["name"])}
    return unique_s, xyz[index], names


def _candidates_by_type(loaded: LoadedLattice) -> dict[str, "_Candidates"]:
    """Partner-beam magnets, grouped by element type, as scorable arrays."""
    table = loaded.table
    grouped: dict[str, list[dict[str, Any]]] = {}
    wanted = set(MAGNET_TYPES)
    for name, s, element_type in zip(table.name, table.s, table.element_type):
        element_type = str(element_type)
        if element_type not in wanted:
            continue
        name = str(name)
        grouped.setdefault(element_type, []).append(
            {"name": name, "s": float(s), "length": element_length(loaded, name)}
        )
    return {kind: _Candidates(entries) for kind, entries in grouped.items()}


class _Candidates:
    """Partner magnets of one element type, as arrays ready to score.

    Built once per element type rather than per magnet: scoring every candidate
    of every magnet in Python dominated the build. The arithmetic is the same
    as :func:`_offset_to_span`, done by numpy over the whole set at once.
    """

    __slots__ = ("names", "s", "length", "rows")

    def __init__(self, entries: list[dict[str, Any]]) -> None:
        self.rows = entries
        self.names = [entry["name"] for entry in entries]
        self.s = np.array([entry["s"] for entry in entries], dtype=float)
        self.length = np.array([entry["length"] for entry in entries], dtype=float)

    def __len__(self) -> int:
        return len(self.rows)

    def score(
        self, station: float, circumference: float
    ) -> tuple[np.ndarray, np.ndarray]:
        """``(offset, clamped_s)`` for every candidate, in candidate order.

        The three shifts handle a span wrapping s = 0, which the IP1 straight
        does. ``argmin`` takes the first minimum, matching the scalar version's
        strict ``<`` -- keep it that way or the chosen partner can change.
        """
        shifts = np.array([-circumference, 0.0, circumference])
        starts = self.s[:, None] + shifts[None, :]
        ends = starts + self.length[:, None]
        clamped = np.clip(station, starts, ends)
        offsets = np.abs(station - clamped)
        best = np.argmin(offsets, axis=1)
        index = np.arange(len(self.rows))
        return offsets[index, best], clamped[index, best] % circumference


def _offset_to_span(
    station: float, candidate: dict[str, Any], circumference: float
) -> tuple[float, float]:
    """Circular distance from ``station`` to a candidate's span.

    Returns ``(offset, clamped_s)``. The three shifts handle a span that wraps
    the start of the ring, which is not an edge case here: the IP1 straight
    crosses s = 0.
    """
    best_offset, best_s = np.inf, candidate["s"]
    for shift in (-circumference, 0.0, circumference):
        start = candidate["s"] + shift
        end = start + candidate["length"]
        clamped = min(max(station, start), end)
        offset = abs(station - clamped)
        if offset < best_offset:
            best_offset, best_s = offset, clamped % circumference
    return float(best_offset), float(best_s)


def match_partner_beam(
    loaded: LoadedLattice,
    partner: LoadedLattice,
    rows: Sequence[dict[str, Any]],
    *,
    max_offset: float = MATCH_MAX_LONGITUDINAL_OFFSET,
    points: int = TRAJECTORY_POINTS,
) -> MatchSummary:
    """Fill the beam-2 columns on ``rows`` by geometric match. Mutates ``rows``.

    ``loaded`` is the beam being catalogued and ``partner`` the other one.

    Column names are neutral -- ``partner_*``, not ``b2_*`` -- so both beams
    share one schema; ``partner_beam`` records which beam the counterpart is.
    The workbook headings do say B1/B2 and swap per beam.
    """
    own_s, own_xyz, own_names = _survey_arrays(loaded)
    partner_s, partner_xyz, partner_names = _survey_arrays(partner)

    from scipy.interpolate import interp1d
    from scipy.spatial import cKDTree

    dense_s = np.linspace(partner_s[0], partner_s[-1], points)
    dense_xyz = np.column_stack(
        [
            interp1d(partner_s, partner_xyz[:, axis], kind="linear")(dense_s)
            for axis in range(3)
        ]
    )
    tree = cKDTree(dense_xyz)

    candidates = _candidates_by_type(partner)
    partner_circumference = float(partner_s[-1])
    own_circumference = float(own_s[-1])
    claimed: set[str] = set()
    summary = MatchSummary()

    def centre_xyz(centre_s: float, grid: np.ndarray, xyz: np.ndarray) -> np.ndarray:
        return np.array(
            [np.interp(centre_s, grid, xyz[:, axis]) for axis in range(3)]
        )

    for row in rows:
        for column in PARTNER_COLUMNS:
            row.setdefault(
                column, "" if column in _TEXT_COLUMNS else float("nan")
            )

        if row["name"] not in own_names:
            row["partner_status"] = "SURVEY POINT NOT FOUND"
            summary.by_status["SURVEY POINT NOT FOUND"] = (
                summary.by_status.get("SURVEY POINT NOT FOUND", 0) + 1
            )
            continue

        centre = (row["s"] + 0.5 * row["length"]) % own_circumference
        xyz = centre_xyz(centre, own_s, own_xyz)
        trajectory_distance, station_index = tree.query(xyz)
        station = float(dense_s[station_index])
        row["partner_trajectory_distance"] = float(trajectory_distance)

        same_type = candidates.get(row["element_type"], ())
        if not same_type:
            row["partner_status"] = "NO PARTNER MAGNET OF SAME TYPE"
            summary.by_status["NO PARTNER MAGNET OF SAME TYPE"] = (
                summary.by_status.get("NO PARTNER MAGNET OF SAME TYPE", 0) + 1
            )
            continue

        offsets, clamped_all = same_type.score(station, partner_circumference)
        # Stable, so candidates at equal offset keep their lattice order, which
        # is what the previous list sort did.
        order = np.argsort(offsets, kind="stable")
        # One-to-one: prefer a partner nothing else has taken.
        chosen = next(
            (i for i in order if same_type.names[i] not in claimed),
            order[0],
        )
        candidate = same_type.rows[chosen]
        offset = float(offsets[chosen])
        clamped_s = float(clamped_all[chosen])

        row["partner_s"] = float(candidate["s"])
        row["partner_longitudinal_offset"] = float(offset)

        if offset > max_offset:
            status = f"NO MATCH WITHIN {max_offset:g} m"
            row["partner_status"] = status
            summary.by_status[status] = summary.by_status.get(status, 0) + 1
            continue

        partner_centre = (
            candidate["s"] + 0.5 * candidate["length"]
        ) % partner_circumference
        delta = centre_xyz(partner_centre, partner_s, partner_xyz) - xyz

        row["partner_beam"] = partner.beam
        row["partner_name"] = candidate["name"]
        row["partner_source"] = "lattice"
        row["partner_status"] = "OK"
        row["sep_h"] = float(np.hypot(delta[0], delta[2]))
        row["sep_v"] = float(abs(delta[1]))
        row["sep_3d"] = float(np.linalg.norm(delta))
        claimed.add(candidate["name"])
        summary.matched += 1
        summary.by_status["OK"] = summary.by_status.get("OK", 0) + 1

    return summary


def blank_partner_columns(rows: Sequence[dict[str, Any]]) -> None:
    """Add the beam-2 columns, empty, when there is no partner lattice.

    The columns are always present so a consumer never has to branch on whether
    a beam-2 lattice happened to be available.
    """
    for row in rows:
        for column in PARTNER_COLUMNS:
            row[column] = "" if column in _TEXT_COLUMNS else float("nan")
        row["partner_status"] = NO_PARTNER


def assert_one_to_one(rows: Sequence[dict[str, Any]]) -> None:
    """An accepted match must be unique. Raises if two magnets share one.

    The old generator refused to write the workbook in this case, and it is
    right to: a duplicated assignment means the separations are being reported
    against the wrong magnet.
    """
    seen: dict[str, str] = {}
    duplicates: list[tuple[str, str, str]] = []
    for row in rows:
        if row.get("partner_status") != "OK":
            continue
        partner = row["partner_name"]
        if partner in seen:
            duplicates.append((partner, seen[partner], row["name"]))
        else:
            seen[partner] = row["name"]
    if duplicates:
        raise RuntimeError(
            f"{len(duplicates)} partner magnets matched more than once, so the "
            f"separations would be reported against the wrong magnet: "
            f"{duplicates[:5]}"
        )
