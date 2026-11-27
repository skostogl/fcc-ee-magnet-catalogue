"""Coverage and validation reports, produced with every build.

Section 7 of the brief asks for the same sections every time, in text and HTML,
so two builds can be compared by eye and a regression is visible without
reading code:

1. **Boundaries** — the magnet before and after each region marker.
2. **Counts and circuit structure** — dipole, quadrupole and sextupole
   circuits, correctors, BPMs. What is *checked* comes from the shared
   `invariants.yaml` and holds for any FCC-ee lattice; the counts themselves
   are reported as what the lattice contains, with no stored expectation to
   maintain per version.
3. **Families** — count, length, field, naming code, circuit, description.
4. **Octant symmetry** — count per family and region type for all 8 octants.
5. **Devices** — cells without a corrector or BPM, orphan devices.
6. **Open items** — NOT YET DEFINED families, straddlers, flagged septa, names
   shared by more than three dipoles, active TEMPORARY workarounds.

A check is reported, not raised. ``--strict`` is what turns incompleteness into
an error, because a report that refuses to render is no use for diagnosing the
thing it is complaining about.
"""

from __future__ import annotations

import html
from dataclasses import dataclass, field
from typing import Any, Sequence

from catalogue import rules
from catalogue.circuits import (
    main_dipole_circuit_sizes,
    quad_half_circuit_sizes,
    sext_circuit_sizes,
    sext_circuit_sizes_by_family,
)
from catalogue.devices import cells_missing_devices, device_totals, orphan_devices
from catalogue.naming import UNDEFINED_TYPE, unreachable_description_rules

_RULES = rules.load()

#: Severity of a finding. ``info`` is context, ``warn`` is a known open item,
#: ``fail`` is something that should not be true.
INFO, WARN, FAIL = "info", "warn", "fail"


@dataclass
class Finding:
    section: str
    severity: str
    message: str
    rows: list[tuple[Any, ...]] = field(default_factory=list)
    headers: tuple[str, ...] = ()


@dataclass
class Report:
    configuration: str
    beam: int
    version: str
    rules_hash: str
    findings: list[Finding] = field(default_factory=list)

    def add(
        self,
        section: str,
        severity: str,
        message: str,
        rows: Sequence[tuple[Any, ...]] = (),
        headers: Sequence[str] = (),
    ) -> None:
        self.findings.append(
            Finding(section, severity, message, list(rows), tuple(headers))
        )

    @property
    def failures(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == FAIL]

    @property
    def warnings(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == WARN]

    def sections(self) -> dict[str, list[Finding]]:
        grouped: dict[str, list[Finding]] = {}
        for finding in self.findings:
            grouped.setdefault(finding.section, []).append(finding)
        return grouped


def _rule_value(path: Sequence[str]) -> Any:
    """A value from the shared invariants (``catalogue_rules/invariants.yaml``).

    Every lookup is required, and a missing key raises. There is no default and
    no second source: the invariants are the only thing the report compares
    against, every key in them is read by a check here, and a check that cannot
    find its reference value would otherwise pass silently -- the dipole check
    once reported "all 8 arc dipole circuits hold None dipoles" and passed.

    Measured counts are not looked up at all any more. They are reported as
    what the lattice contains; there is no hand-maintained file of expected
    numbers to keep in step with each new lattice version.
    """
    node: Any = _RULES.invariants
    for key in path:
        if not isinstance(node, dict) or key not in node:
            raise rules.RulesError(
                f"no invariant {'.'.join(path)} in "
                f"catalogue_rules/{rules.INVARIANTS_FILE}. It is required: a "
                f"check that cannot find its reference value would pass "
                f"silently."
            )
        node = node[key]
    return node


def build_report(catalogue: Any, rules_hash: str = "") -> Report:
    """Run every check against one build."""
    configuration = catalogue.configuration
    report = Report(
        configuration=configuration,
        beam=catalogue.beam,
        version=catalogue.version,
        rules_hash=rules_hash,
    )
    magnets = catalogue.magnets.to_dict("records")
    devices = catalogue.devices.to_dict("records")

    _check_boundaries(report, catalogue, magnets)
    _check_counts(report, catalogue, devices, configuration)
    _check_ring_closes(report, catalogue)
    _check_families(report, magnets)
    _check_octants(report, magnets)
    _check_devices(report, devices, magnets)
    _check_open_items(report, catalogue, magnets)
    return report


# ── 1. Boundaries ────────────────────────────────────────────────────────────


def _check_boundaries(report: Report, catalogue: Any, magnets: list[dict]) -> None:
    section = "1. Region boundaries"
    table = catalogue.loaded.table
    names = [str(n) for n in table.name]
    index_of = {name: i for i, name in enumerate(names)}
    magnet_index = {row["name"]: index_of.get(row["name"], -1) for row in magnets}
    ordered = sorted(magnet_index.items(), key=lambda kv: kv[1])

    rows = []
    for transition in sorted(catalogue.topology.transitions, key=lambda t: t.index):
        before = next(
            (n for n, i in reversed(ordered) if 0 <= i < transition.index), "-"
        )
        after = next((n for n, i in ordered if i > transition.index), "-")
        by_name = {row["name"]: row for row in magnets}
        rows.append(
            (
                transition.display_label,
                transition.marker,
                before,
                by_name.get(before, {}).get("element_type", "-"),
                after,
                by_name.get(after, {}).get("element_type", "-"),
            )
        )

    report.add(
        section,
        INFO,
        f"{len(rows)} region boundaries, with the magnet either side",
        rows,
        ("region", "marker", "magnet before", "type", "magnet after", "type"),
    )

    # Derived from the architecture 
    declared = list(_rule_value(["topology", "ip_order"]))
    found_ips = []
    for transition in sorted(catalogue.topology.transitions, key=lambda t: t.index):
        if transition.ip not in found_ips:
            found_ips.append(transition.ip)

    # Beam 2 travels the other way, so it meets the straights in the opposite
    # order. Compared as a cycle in the beam's own direction: rotated to start
    # at the same straight, and reversed for beam 2.
    expected = declared if catalogue.beam == 1 else list(reversed(declared))
    if found_ips and found_ips[0] in expected:
        start = expected.index(found_ips[0])
        expected = expected[start:] + expected[:start]
    report.add(
        section,
        FAIL if found_ips != expected else INFO,
        f"straights in ring order for beam {catalogue.beam}: found {found_ips}, "
        f"expected {expected}" if found_ips != expected
        else f"all {len(found_ips)} straights present, in ring order",
    )

    expected_markers = _rule_value(["topology", "n_ips"]) * _rule_value(
        ["topology", "markers_per_ip"]
    )
    if len(rows) != expected_markers:
        report.add(
            section,
            FAIL,
            f"{len(rows)} region markers, expected {expected_markers}",
        )

    # The insertion-facing end of every DS must be a quadrupole, so
    # that no cell is split between an insertion and a DS. Judged from the
    # region each magnet is actually in, not from what sits next to the marker:
    # once the boundary moves onto the quadrupole, marker adjacency no longer
    # answers the question.
    by_region: dict[str, list[dict]] = {}
    for row in magnets:
        region = str(row["region"])
        if region.startswith("DS"):
            by_region.setdefault(region, []).append(row)

    split_cells = []
    for region, members in sorted(by_region.items()):
        members.sort(key=lambda row: row["s"])
        edge = members[0] if region.endswith("R") else members[-1]
        if edge["element_type"] != "Quadrupole":
            split_cells.append((region, edge["name"], edge["element_type"]))

    report.add(
        section,
        WARN if split_cells else INFO,
        f"{len(split_cells)} DS regions begin at something other than a "
        f"quadrupole, so a cell is split between an insertion and a DS. The "
        f"first DS dipoles then inherit an insertion cell number; "
        f"extend_ds_to_whole_cell, or the acc-models 001b proposal, moves "
        f"the boundary onto the "
        f"quadrupole that completes the cell." if split_cells
        else f"all {len(by_region)} DS regions begin and end with a whole "
             f"cell: the insertion-facing end of each is a quadrupole",
        split_cells,
        ("region", "edge magnet", "type"),
    )


# ── 2. Counts ────────────────────────────────────────────────────────────────


def _check_counts(
    report: Report, catalogue: Any, devices: list[dict], configuration: str
) -> None:
    section = "2. Counts and circuit structure"

    sizes = main_dipole_circuit_sizes(
        catalogue.assignment, catalogue.topology.arc_order
    )
    report.add(
        section,
        INFO,
        "arc dipole circuits",
        sorted(sizes.items()),
        ("circuit", "dipoles"),
    )

    # The invariant, checked with no baseline: one circuit per arc, and the
    # eight arcs agree with each other. This is what still holds on a lattice
    # nobody has measured, and it is what caught B2 -- two circuits held 839.
    expected_circuits = _rule_value(["topology", "n_arcs"]) * _rule_value(
        ["circuits", "main_dipole_circuits_per_arc"]
    )
    if len(sizes) != expected_circuits:
        report.add(
            section,
            FAIL,
            f"{len(sizes)} main dipole circuits, expected one per arc "
            f"({expected_circuits})",
        )
    if _rule_value(["circuits", "equal_size_within_kind"]) and sizes:
        distinct = sorted(set(sizes.values()))
        report.add(
            section,
            FAIL if len(distinct) > 1 else INFO,
            f"main dipole circuits hold different numbers of dipoles: "
            f"{distinct}" if len(distinct) > 1
            else f"all {len(sizes)} main dipole circuits hold "
                 f"{distinct[0]} dipoles",
            sorted(sizes.items()) if len(distinct) > 1 else [],
            ("circuit", "dipoles"),
        )


    halves = quad_half_circuit_sizes(
        catalogue.assignment, catalogue.topology.arc_order
    )
    uneven = []
    for arc in catalogue.topology.arc_order:
        _, ip1, ip2 = arc.split("_", 2)
        for polarity in ("qf", "qd"):
            left = halves.get(f"CIRCUIT_{ip1}_{ip2}_l_{polarity}", 0)
            right = halves.get(f"CIRCUIT_{ip1}_{ip2}_r_{polarity}", 0)
            if abs(left - right) > 1:
                uneven.append((arc, polarity, left, right))
    report.add(
        section,
        FAIL if uneven else INFO,
        f"{len(uneven)} quadrupole half-circuit pairs differ by more than one"
        if uneven
        else f"all {len(halves)} quadrupole half-circuits are balanced",
        uneven,
        ("arc", "polarity", "left", "right"),
    )

    # Main quadrupole and sextupole circuits structural check:
    # -- an empty circuit means the family scan missed its magnets, which is
    # the failure that bites when a prefix is one character from a main one.
    for kind, found in (
        ("quadrupole half-circuits", halves),
        ("sextupole circuits", sext_circuit_sizes(
            catalogue.assignment, catalogue.topology.arc_order
        )),
    ):
        empty = sorted(n for n, v in found.items() if v == 0)
        report.add(
            section,
            FAIL if empty else INFO,
            f"{len(empty)} of {len(found)} {kind} are empty" if empty
            else f"{len(found)} {kind}, none empty",
            [(n,) for n in empty],
            ("circuit",),
        )

    # The eight arcs are identical.
    if _rule_value(["circuits", "equal_size_within_kind"]):
        for label, per_arc in sorted(
            sext_circuit_sizes_by_family(
                catalogue.assignment, catalogue.topology.arc_order
            ).items()
        ):
            distinct = sorted(set(per_arc.values()))
            if len(distinct) > 1:
                report.add(
                    section,
                    FAIL,
                    f"sextupole family {label} holds different numbers of "
                    f"magnets in different arcs: {distinct}",
                    sorted(per_arc.items()),
                    ("circuit", "magnets"),
                )

    # Where each arc was split into R and L halves. Reported because the rule
    # names a polarity, not a family: the quadrupole it lands on is derived
    # from the main quadrupole circuits, so this is the line that shows what
    # the derivation actually chose. A split far from the arc centre, or on a
    # different family in different arcs, means the rule picked something the
    # lattice does not repeat.
    from catalogue.naming import ARC_SPLIT_QUAD_POLARITY, ARC_SPLIT_QUAD_PREFIXES

    split_rows = []
    for row in magnets_by_arc_split(catalogue):
        split_rows.append(row)
    report.add(
        section,
        INFO,
        f"arc split at the nearest {ARC_SPLIT_QUAD_POLARITY} main quadrupole "
        f"{list(ARC_SPLIT_QUAD_PREFIXES)}",
        split_rows,
        ("arc", "split at", "distance from arc centre (m)"),
    )
    families_used = {r[1].split(".")[0] for r in split_rows}
    if len(families_used) > 1:
        report.add(
            section,
            WARN,
            f"arcs are split on different families: {sorted(families_used)}. "
            f"The eight arcs are identical, so one family should serve all "
            f"eight; a mixture means the chosen polarity does not recur "
            f"uniformly through the arc.",
        )

    # Additional circuits: the trims carried on top of a main circuit. The
    # per-rule counts come from the build, which knows which rule matched each
    # magnet; deriving them back from the circuit names got both rules wrong.
    summary = catalogue.coverage.get("additional_circuits") or []
    silent = [r for r in summary if not r[1]]
    skipped = sum(r[3] for r in summary)
    report.add(
        section,
        WARN if silent else INFO,
        f"{len(silent)} of {len(summary)} additional-circuit rules matched "
        f"nothing" if silent
        else f"all {len(summary)} additional-circuit rules matched something"
             + (f"; {skipped} magnets have no trim because their family has no "
                f"type code yet" if skipped else ""),
        summary,
        ("rule", "magnets", "circuits", "no type code yet", "example"),
    )

    # Device totals are reported, never compared. Where devices sit is decided
    # by acc-models (002_insert_bpm_corr.py) and the catalogue reports what the
    # lattice contains, so a differing count says the lattice changed -- which
    # is information, not an error, and not something to hold a baseline for.
    totals = device_totals(devices)
    report.add(
        section,
        INFO,
        "device totals",
        [(k, v) for k, v in sorted(totals.items())],
        ("device", "count"),
    )


# ── 3. Families ──────────────────────────────────────────────────────────────


def magnets_by_arc_split(catalogue: Any) -> list[tuple[Any, ...]]:
    """One row per arc: where it was split, and how far that is from its centre."""
    from catalogue.naming import _Walker, circular_distance, circular_midpoint

    walker = _Walker(catalogue.loaded, catalogue.topology)
    circumference = catalogue.loaded.circumference
    rows = []
    for arc in catalogue.topology.arc_order:
        _, ip1, ip2 = arc.split("_", 2)
        _, quads, s0, s1, _ = walker.arc_span(
            catalogue.topology.boundary_s("ARC", ip1),
            catalogue.topology.boundary_s("DS_L", ip2),
        )
        try:
            name, s = walker.central_quad(quads, s0, s1)
        except ValueError as error:
            rows.append((arc, f"FAILED: {error}", "-"))
            continue
        middle = circular_midpoint(s0, s1, circumference)
        rows.append((arc, name, round(circular_distance(s, middle, circumference), 3)))
    return rows


def _check_ring_closes(report: Report, catalogue: Any) -> None:
    """The bending angles sum to 2 pi.

    The strongest version-independent check there is: it depends on no rule,
    no name and no count, and it fails if the catalogue has mis-read the
    lattice at all badly. Lives in the report as well as in the test suite so
    that someone building a brand-new version sees it without running pytest.
    """
    import math

    section = "2. Counts and circuit structure"
    angles = catalogue.magnets["angle"].astype(float)
    total = float(angles.sum())
    turns = _rule_value(["magnets", "total_bending_angle_over_2pi"])
    rtol = _rule_value(["magnets", "total_bending_angle_rtol"])
    # The sign follows the direction of travel: beam 2 bends the other way, so
    # its angles sum to -2 pi. What has to hold is the magnitude.
    expected = turns * 2.0 * math.pi
    closes = abs(abs(total) - abs(expected)) <= rtol * abs(expected)
    report.add(
        section,
        INFO if closes else FAIL,
        f"total bending angle {total:.9f} rad = {total / (2 * math.pi):+.9f} "
        f"turns, expected {turns:g} in magnitude within {rtol:g} relative"
        + ("" if closes else " -- THE RING DOES NOT CLOSE"),
    )


def _check_families(report: Report, magnets: list[dict]) -> None:
    section = "3. Families"
    grouped: dict[tuple[str, str], list[dict]] = {}
    for row in magnets:
        grouped.setdefault((row["family"], row["element_type"]), []).append(row)

    rows = []
    for (family, element_type), members in sorted(grouped.items()):
        first = members[0]
        code = str(first["new_name"]).split(".")[0]
        circuits = {str(m["circuit"]).split("::")[0] for m in members}
        rows.append(
            (
                family,
                element_type,
                len(members),
                round(first["length"], 4),
                round(first["bfield"], 6),
                code,
                "standalone" if circuits == {"STANDALONE"} else ", ".join(sorted(circuits))[:40],
                (first.get("description") or "")[:60],
            )
        )
    report.add(
        section,
        INFO,
        f"{len(rows)} families. An empty naming code or description is a gap.",
        rows,
        ("family", "type", "count", "length", "bfield", "code", "circuit", "description"),
    )


# ── 4. Octant symmetry ───────────────────────────────────────────────────────


def _check_octants(report: Report, magnets: list[dict]) -> None:
    section = "4. Octant symmetry"

    def region_kind(region: str) -> str:
        for kind in ("INS", "DS", "ARC"):
            if str(region).startswith(kind):
                return kind
        return "?"

    counts: dict[tuple[str, str], dict[str, int]] = {}
    octants = set()
    for row in magnets:
        region = str(row["region"])
        digits = [c for c in region if c.isdigit()]
        if not digits:
            continue
        octant = digits[0]
        octants.add(octant)
        key = (row["family"], region_kind(region))
        counts.setdefault(key, {})[octant] = counts.setdefault(key, {}).get(octant, 0) + 1

    ordered_octants = sorted(octants)
    rows = []
    asymmetric = 0
    for (family, kind), per_octant in sorted(counts.items()):
        values = [per_octant.get(o, 0) for o in ordered_octants]
        present = [v for v in values if v]
        if len(set(present)) > 1 or (present and len(present) < len(ordered_octants)):
            asymmetric += 1
        rows.append((family, kind, *values))

    report.add(
        section,
        INFO,
        f"{asymmetric} of {len(rows)} family/region-type combinations are not "
        f"identical across the 8 octants. Asymmetry is expected where the "
        f"layout differs by design (the RF straight, the injection insertion).",
        rows,
        ("family", "region", *(f"oct {o}" for o in ordered_octants)),
    )


# ── 5. Devices ───────────────────────────────────────────────────────────────


def _check_devices(
    report: Report, devices: list[dict], magnets: list[dict]
) -> None:
    section = "5. Devices"

    orphans = orphan_devices(devices, (row["name"] for row in magnets))
    report.add(
        section,
        FAIL if orphans else INFO,
        f"{len(orphans)} devices whose associated quadrupole is not in the "
        f"magnet list" if orphans
        else "every device's associated quadrupole is in the magnet list",
        [(row["name"], row["associated_quad"], row["device_type"]) for row in orphans],
        ("device", "associated quad", "type"),
    )

    missing = cells_missing_devices(devices, magnets)
    report.add(
        section,
        WARN if missing else INFO,
        f"{len(missing)} quadrupoles missing a device their family is not "
        f"exempt from" if missing
        else "no unexplained missing devices; the per-kind exclusions in "
             "devices.yaml account for every gap",
        [(quad, ", ".join(kinds)) for quad, kinds in sorted(missing.items())],
        ("quadrupole", "missing"),
    )


# ── 6. Open items ────────────────────────────────────────────────────────────


def _check_open_items(report: Report, catalogue: Any, magnets: list[dict]) -> None:
    section = "6. Open items"
    coverage = catalogue.coverage

    undefined = coverage["undefined_families"]
    report.add(
        section,
        WARN if undefined else INFO,
        f"{sum(e['count'] for e in undefined.values())} magnets in "
        f"{len(undefined)} families have no type code. "
        f"Codes are owned by the naming-scheme owner; the catalogue reports "
        f"them as {UNDEFINED_TYPE} and never invents one.",
        [
            (family, entry["count"], ", ".join(sorted(entry["element_types"])),
             ", ".join(sorted(entry["regions"]))[:48])
            for family, entry in sorted(undefined.items())
        ],
        ("family", "count", "types", "regions"),
    )

    undescribed = coverage["undescribed_families"]
    report.add(
        section,
        WARN if undescribed else INFO,
        f"{len(undescribed)} families have no description rule",
        [
            (family, entry["count"], ", ".join(sorted(entry["element_types"])))
            for family, entry in sorted(undescribed.items())
        ],
        ("family", "count", "types"),
    )

    straddlers = coverage["straddlers"]
    report.add(
        section,
        INFO,
        f"{len(straddlers)} magnets straddle a straight centre and are "
        f"numbered on the R side",
        [(name,) for name in straddlers],
        ("magnet",),
    )

    septa = coverage["septa"]
    report.add(
        section,
        INFO,
        f"{len(septa)} RF-adjacent DS dipoles flagged as possible separation "
        f"dipoles, selected by position so the set is the same at every "
        f"energy. Whether they are septa is not yet decided",
        [(name,) for name in septa],
        ("magnet",),
    )

    report.add(
        section,
        INFO,
        f"{coverage['trims']} main-circuit dipoles carry a dedicated trim "
        f"note. The note is a temporary stand-in for a trim "
        f"column.",
    )

    # Names shared by more than three dipoles.
    shared: dict[str, list[str]] = {}
    for row in magnets:
        if row["element_type"] == "RBend":
            shared.setdefault(str(row["new_name"]), []).append(row["name"])
    over = {k: v for k, v in shared.items() if len(v) > 3}
    report.add(
        section,
        WARN if over else INFO,
        f"{len(over)} new names are shared by more than three dipoles. One name "
        f"per half-cell normally means three.",
        [(name, len(members), ", ".join(sorted(members))[:60]) for name, members in sorted(over.items())],
        ("new name", "count", "magnets"),
    )

    shadowed = unreachable_description_rules()
    report.add(
        section,
        FAIL if shadowed else INFO,
        f"{len(shadowed)} description rules can never match because an earlier "
        f"rule shadows them" if shadowed
        else "no description rule is shadowed",
        [(pattern,) for pattern in shadowed],
        ("pattern",),
    )

    active = []
    if _RULES.topology.get("extend_ds_to_whole_cell"):
        active.append(
            (
                "topology.yaml: extend_ds_to_whole_cell",
                "the DS boundary is moved by one quadrupole here so that each "
                "DS begins and ends with a whole cell; the proper fix belongs "
                "in acc-models 001b_insert_markers.py",
            )
        )
    if _RULES.machine["trim"]["relative_tolerance"]:
        active.append(
            (
                "machine.yaml: trim.relative_tolerance",
                "a dipole whose strength differs from its family reference "
                "gets a note in the comment column; a dedicated trim column "
                "would be better once the convention is agreed",
            )
        )
    report.add(
        section,
        INFO,
        f"{len(active)} TEMPORARY workarounds active",
        active,
        ("decision", "workaround"),
    )


# ── Rendering ────────────────────────────────────────────────────────────────

_SEVERITY_LABEL = {INFO: "   ", WARN: "WARN", FAIL: "FAIL"}


def to_text(report: Report, *, max_rows: int = 40) -> str:
    lines = [
        "=" * 78,
        f"FCC-ee magnet catalogue - validation report",
        f"configuration {report.configuration.upper()}  beam {report.beam}  "
        f"lattice {report.version}  rules {report.rules_hash}",
        "=" * 78,
        "",
        f"{len(report.failures)} failures, {len(report.warnings)} warnings",
        "",
    ]
    for section, findings in report.sections().items():
        lines += [section, "-" * len(section)]
        for finding in findings:
            lines.append(f"[{_SEVERITY_LABEL[finding.severity]}] {finding.message}")
            if finding.rows:
                if finding.headers:
                    lines.append("        " + " | ".join(str(h) for h in finding.headers))
                for row in finding.rows[:max_rows]:
                    lines.append("        " + " | ".join(str(c) for c in row))
                if len(finding.rows) > max_rows:
                    lines.append(f"        ... {len(finding.rows) - max_rows} more rows")
            lines.append("")
    return "\n".join(lines)


def to_html(report: Report) -> str:
    def escape(value: Any) -> str:
        return html.escape(str(value))

    parts = [
        "<h1>FCC-ee magnet catalogue &mdash; validation report</h1>",
        f"<p><b>configuration</b> {escape(report.configuration.upper())} &middot; "
        f"<b>beam</b> {report.beam} &middot; "
        f"<b>lattice</b> {escape(report.version)} &middot; "
        f"<b>rules</b> {escape(report.rules_hash)}</p>",
        f"<p>{len(report.failures)} failures, {len(report.warnings)} warnings</p>",
        "<style>"
        "body{font-family:system-ui,sans-serif;margin:2rem;max-width:80rem}"
        "table{border-collapse:collapse;margin:.5rem 0;font-size:.85rem}"
        "th,td{border:1px solid #ccc;padding:.2rem .5rem;text-align:left}"
        "th{background:#f0f0f0}"
        ".fail{color:#b00;font-weight:bold}.warn{color:#a60}.info{color:#333}"
        "div.f{overflow-x:auto}"
        "</style>",
    ]
    for section, findings in report.sections().items():
        parts.append(f"<h2>{escape(section)}</h2>")
        for finding in findings:
            parts.append(
                f'<p class="{finding.severity}">{escape(finding.message)}</p>'
            )
            if finding.rows:
                parts.append('<div class="f"><table>')
                if finding.headers:
                    parts.append(
                        "<tr>"
                        + "".join(f"<th>{escape(h)}</th>" for h in finding.headers)
                        + "</tr>"
                    )
                for row in finding.rows:
                    parts.append(
                        "<tr>"
                        + "".join(f"<td>{escape(c)}</td>" for c in row)
                        + "</tr>"
                    )
                parts.append("</table></div>")
    return "\n".join(parts)
