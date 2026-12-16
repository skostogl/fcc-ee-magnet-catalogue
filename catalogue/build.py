"""One build of the catalogue: lattice in, tables out.

``build()`` is the single entry point. It is deliberately a straight sequence
with no branching on beam or configuration: the beam is a parameter, the
arc order comes from the markers, and there is no forked second script.

The stages are, in order:

1. load the lattice, never modifying it;
2. derive the region skeleton from the markers;
3. number cells and assign type codes;
4. compute strengths, fields and survey coordinates;
5. attribute correctors and BPMs to their quadrupoles;
6. assign circuits and the notes they imply;
7. describe every magnet.

The line is re-checked for modification after the stages that walk it, so any
regression fails the build rather than silently dropping a magnet.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from catalogue import beams as beams_module
from catalogue import circuits as circuits_module
from catalogue import rules
from catalogue import rules as rules_module
from catalogue import export as export_module
from catalogue.devices import device_rows
from catalogue.lattice import LatticeError, LoadedLattice, load_lattice
from catalogue.naming import (
    UNDEFINED_TYPE,
    build_names,
    describe,
    undefined_families,
    undescribed_families,
)
from catalogue.strengths import (
    add_survey_columns,
    magnet_rows,
    multipole_rows,
    qualifier_note,
    survey_theta0,
)
from catalogue import validate as validate_module
from catalogue import views as views_module
from catalogue.topology import (
    Topology,
    assign_region_legacy,
    assign_regions_by_order,
    build_topology,
)

#: The rule set this module read at import time. Stage modules do the same, so
#: ``rules.use()`` has to be called *before* importing them — see
#: ``generate_catalogue.py``.
_RULES = rules.load()

#: Comment on a multipole with no length in the lattice.
THIN_MULTIPOLE_NOTE = (
    "Thin element: no length in the optics. Its type code is provisional until "
    "the optics authors give it a length."
)


class StrictModeError(RuntimeError):
    """Raised in ``--strict`` when coverage is incomplete."""


@dataclass
class Catalogue:
    """The result of one build."""

    loaded: LoadedLattice
    topology: Topology
    names: dict[str, str]
    magnets: pd.DataFrame
    devices: pd.DataFrame
    multipoles: pd.DataFrame
    circuits: pd.DataFrame
    assignment: circuits_module.CircuitAssignment
    coverage: dict[str, Any] = field(default_factory=dict)
    #: Scalar machine parameters for the workbook cover. Computed here, not in
    #: the view, so the presentation layer stays free of physics.
    machine_parameters: dict[str, Any] = field(default_factory=dict)

    @property
    def configuration(self) -> str:
        return self.loaded.configuration

    @property
    def beam(self) -> int:
        return self.loaded.beam

    @property
    def version(self) -> str:
        return self.loaded.version


def _region_lookups(loaded, topology, log):
    """Region lookups for this build, honouring the assignment switch.

    Returns two callables ``(name, s) -> label``, one for the display label and
    one for the circuit label. Both take the name *and* the position so either
    rule can answer: order-based assignment is keyed by name, the legacy
    s-based rule by position.
    """
    if _RULES.topology.get("assign_regions_by_order", False):
        log("    regions assigned by element order")
        display = assign_regions_by_order(loaded, topology.transitions, style="display")
        circuit = assign_regions_by_order(loaded, topology.transitions, style="circuit")
        return (
            lambda name, s, _d=display: _d[name],
            lambda name, s, _c=circuit: _c[name],
        )

    log("    regions assigned by position with a tolerance (legacy rule)")
    return (
        lambda name, s: assign_region_legacy(
            s, topology.transitions, style="display"
        ),
        lambda name, s: assign_region_legacy(
            s, topology.transitions, style="circuit"
        ),
    )


def build(
    acc_models_root: Path,
    configuration: str,
    beam: int = 1,
    *,
    strict: bool = False,
    verbose: bool = False,
    loaded: LoadedLattice | None = None,
) -> Catalogue:
    """Build the catalogue for one configuration and beam.

    ``loaded`` reuses a lattice already loaded and twissed, which is the
    expensive part. Safe to share, because nothing here modifies the line;
    it is checked against ``configuration`` and ``beam`` so a reused lattice
    cannot silently be the wrong one.
    """
    def log(message: str) -> None:
        if verbose:
            print(message)

    if loaded is None:
        log(f"  loading {configuration} beam {beam}")
        loaded = load_lattice(acc_models_root, configuration, beam)
    else:
        if (loaded.layout.configuration, loaded.layout.beam) != (configuration, beam):
            raise LatticeError(
                f"reused lattice is {loaded.layout.configuration} beam "
                f"{loaded.layout.beam}, "
                f"but the build asked for {configuration} beam {beam}"
            )
        log(f"  reusing loaded {configuration} beam {beam}")
    log(
        f"    {loaded.version}, {loaded.layout.source_name}, "
        f"circumference {loaded.circumference:.3f} m, "
        f"brho {loaded.brho:.3f} Tm"
    )

    log("  building region skeleton")
    topology = build_topology(loaded)
    for ip, name, s_centre in topology.all_straddlers:
        # Every straddler is named in the log: which side it lands on
        # changes a cell number, so it should never be silent.
        log(
            f"    NOTE: {name} straddles the centre of straight {ip} "
            f"(s = {s_centre:.3f} m); numbered on the R side"
        )

    log("  naming")
    names = build_names(loaded, topology, verbose=verbose)

    log("  strengths and survey")
    rows = magnet_rows(loaded)
    add_survey_columns(loaded, rows, theta0=survey_theta0(loaded.beam))

    region_of, circuit_region_of = _region_lookups(loaded, topology, log)

    for row in rows:
        row["new_name"] = names.get(row["name"], UNDEFINED_TYPE)
        row["region"] = region_of(row["name"], row["s"])
        row["circuit_region"] = circuit_region_of(row["name"], row["s"])
        row["description"] = describe(row["family"], row["element_type"])
        row["comment"] = qualifier_note(row["name"])

    log("  circuits")
    assignment = circuits_module.assign_circuits(rows, topology.arc_order)
    additional, additional_rule, additional_unnamed = (
        circuits_module.assign_additional_circuits(
            rows, assignment, topology.arc_order, beam
        )
    )
    for row in rows:
        row["circuit"] = assignment.circuit(row["name"])
        row["additional_circuit"] = additional.get(row["name"], "")
        note = assignment.comments.get(row["name"])
        if note:
            # Both can apply at once: the RF-adjacent septa candidates sit in
            # the qualified straight, so a note must join the other rather
            # than replace it.
            row["comment"] = f"{row['comment']}; {note}" if row["comment"] else note

    log("  devices")
    devices = device_rows(loaded, names, lambda s: "")
    # A device belongs to the region of its quadrupole. Assigned by its own
    # position in the line, a device that shares s with the first quadrupole
    # of an arc comes before the arc boundary and lands in the dispersion
    # suppressor, while its cell number (200) is an arc cell.
    magnet_region = {row["name"]: row["region"] for row in rows}
    for row in devices:
        row["region"] = magnet_region.get(
            row["associated_quad"], region_of(row["name"], row["s"])
        )
        # Every corrector is powered on its own; a BPM is not powered.
        row["circuit"] = (
            circuits_module.standalone_name(row["name"])
            if row["device_type"].endswith("Corrector")
            else ""
        )

    log("  partner beam")
    partner_beam = 2 if beam == 1 else 1
    try:
        partner = load_lattice(acc_models_root, configuration, partner_beam)
    except LatticeError as error:
        # The columns are always present, so a consumer never branches on
        # whether the other beam happened to be available.
        log(f"    no beam-{partner_beam} lattice ({error.args[0].split('.')[0]})")
        beams_module.blank_partner_columns(rows)
    else:
        log(f"    matching against beam {partner_beam} ({partner.layout.source_name})")
        summary = beams_module.match_partner_beam(loaded, partner, rows)
        beams_module.assert_one_to_one(rows)
        for status, count in sorted(summary.by_status.items()):
            log(f"      {count:6d}  {status}")

    log("  multipoles")
    multipoles = multipole_rows(loaded)
    for row in multipoles:
        row["new_name"] = names.get(row["name"], UNDEFINED_TYPE)
        row["region"] = region_of(row["name"], row["s"])
        # Every octupole and decapole is powered on its own.
        row["circuit"] = circuits_module.standalone_name(row["name"])
        # A thin element has no length to compare with, so its type code rests
        # on the optics family alone. Say so, to be revisited when it has one.
        row["comment"] = THIN_MULTIPOLE_NOTE if row["length"] == 0 else ""

    loaded.assert_line_unchanged("at the end of the build")

    magnets_frame = export_module.order_columns(
        pd.DataFrame(rows), export_module.MAGNET_COLUMNS
    )
    devices_frame = export_module.order_columns(
        pd.DataFrame(devices), export_module.DEVICE_COLUMNS
    )
    multipoles_frame = export_module.order_columns(
        pd.DataFrame(multipoles)
        if multipoles
        else pd.DataFrame(columns=export_module.MULTIPOLE_COLUMNS),
        export_module.MULTIPOLE_COLUMNS,
    )
    circuits_frame = export_module.circuit_summary(rows, assignment.circuit_of)

    coverage = _coverage(
        rows, names, assignment, topology, additional, additional_rule,
        additional_unnamed,
    )
    if strict:
        _enforce_strict(coverage)

    machine_parameters = _machine_parameters(
        loaded, magnets_frame, devices_frame, multipoles_frame
    )

    return Catalogue(
        loaded=loaded,
        topology=topology,
        names=names,
        magnets=magnets_frame,
        devices=devices_frame,
        multipoles=multipoles_frame,
        circuits=circuits_frame,
        assignment=assignment,
        coverage=coverage,
        machine_parameters=machine_parameters,
    )


def _machine_parameters(
    loaded: LoadedLattice,
    magnets: pd.DataFrame,
    devices: pd.DataFrame,
    multipoles: pd.DataFrame,
) -> dict[str, Any]:
    """Scalars the workbook cover shows: optics, rigidity and totals.

    Computed here rather than in ``views`` so the presentation layer never
    reads a twiss table or counts anything physical. A missing optics
    quantity becomes NaN rather than an error: the catalogue describes hardware
    and must still build if an optics column is absent.
    """
    def scalar(name: str) -> float:
        try:
            return float(getattr(loaded.twiss, name))
        except (AttributeError, TypeError, ValueError):
            return float("nan")

    by_type = magnets["element_type"].value_counts()
    by_device = devices["device_type"].value_counts() if len(devices) else {}
    multipole_kinds = (
        multipoles["multipole_type"].astype(str) if len(multipoles) else []
    )

    return {
        "Machine": "FCC-ee",
        "Lattice model": loaded.model,
        "Lattice version": loaded.version,
        "Configuration": loaded.configuration.upper(),
        "Beam": loaded.beam,
        "Lattice file": loaded.layout.source_name,
        "Line": loaded.layout.line_name,
        "Circumference [m]": round(loaded.circumference, 4),
        "Brho [T.m]": round(loaded.brho, 6),
        "Reference radius [m]": _RULES.machine["reference_radius"],
        "Qx": round(scalar("qx"), 6),
        "Qy": round(scalar("qy"), 6),
        "Qx'": round(scalar("dqx"), 4),
        "Qy'": round(scalar("dqy"), 4),
        "Total dipoles": int(by_type.get("RBend", 0)),
        "Total quadrupoles": int(by_type.get("Quadrupole", 0)),
        "Total sextupoles": int(by_type.get("Sextupole", 0)),
        "Thin octupoles": int(sum("Octupole" in k for k in multipole_kinds)),
        "Thin decapoles": int(sum("Decapole" in k for k in multipole_kinds)),
        "Beam-position monitors": int(by_device.get("BPM", 0)),
        "Horizontal correctors": int(by_device.get("Horizontal Corrector", 0)),
        "Vertical correctors": int(by_device.get("Vertical Corrector", 0)),
    }


def _coverage(
    rows: list[dict[str, Any]],
    names: dict[str, str],
    assignment: circuits_module.CircuitAssignment,
    topology: Topology,
    additional: dict[str, str],
    additional_rule: dict[str, str],
    additional_unnamed: dict[str, list[str]],
) -> dict[str, Any]:
    """What the build could not name, describe or power."""
    return {
        "n_magnets": len(rows),
        "undefined_families": undefined_families(names, rows),
        "undescribed_families": undescribed_families(rows),
        "dipoles_outside_a_circuit": circuits_module.dipoles_outside_a_circuit(
            rows, assignment
        ),
        "main_dipole_circuit_sizes": circuits_module.main_dipole_circuit_sizes(
            assignment, topology.arc_order
        ),
        "straddlers": [name for _, name, _ in topology.all_straddlers],
        "septa": sorted(assignment.septa),
        "additional_circuits": circuits_module.additional_circuit_summary(
            additional, additional_rule, additional_unnamed
        ),
        "trims": len(assignment.trims),
    }


def _enforce_strict(coverage: dict[str, Any]) -> None:
    problems = []
    if coverage["undefined_families"]:
        problems.append(
            f"{len(coverage['undefined_families'])} families with no type code "
            f": {sorted(coverage['undefined_families'])[:5]}"
        )
    if coverage["undescribed_families"]:
        problems.append(
            f"{len(coverage['undescribed_families'])} families with no "
            f"description: {sorted(coverage['undescribed_families'])[:5]}"
        )
    if coverage["dipoles_outside_a_circuit"]:
        problems.append(
            f"{len(coverage['dipoles_outside_a_circuit'])} MBD-type dipoles "
            f"outside a circuit: "
            f"{coverage['dipoles_outside_a_circuit'][:5]}"
        )
    if problems:
        raise StrictModeError(
            "strict mode: incomplete coverage.\n  - " + "\n  - ".join(problems)
        )


def write(
    catalogue: Catalogue,
    output_dir: Path,
    *,
    rules_dir: Path | None = None,
    formats: tuple[str, ...] = ("csv", "tfs"),
    views: tuple[str, ...] = (),
    verbose: bool = False,
) -> list[Path]:
    """Write the primary tables for one build, and any requested views.

    ``views`` may contain ``xlsx`` and ``txt``. They are built from the tables
    this function writes, never recomputed.
    """
    # Default to whatever rule set is actually loaded, so the stamped hash can
    # never describe a different set from the one that built the rows.
    if rules_dir is None:
        rules_dir = rules_module.active_directory()
    rules = export_module.rules_hash(rules_dir)
    configuration = catalogue.configuration
    beam = catalogue.beam
    written: list[Path] = []

    report = validate_module.build_report(catalogue, rules_hash=rules)
    report_text = output_dir / f"validation_{configuration}_beam_{beam}.txt"
    report_html = output_dir / f"validation_{configuration}_beam_{beam}.html"
    output_dir.mkdir(parents=True, exist_ok=True)
    report_text.write_text(validate_module.to_text(report))
    report_html.write_text(validate_module.to_html(report))
    written.extend([report_text, report_html])
    if verbose:
        print(
            f"    validation: {len(report.failures)} failures, "
            f"{len(report.warnings)} warnings -> {report_text.name}"
        )

    for table_name, frame in (
        ("magnets", catalogue.magnets),
        ("devices", catalogue.devices),
        ("multipoles", catalogue.multipoles),
        ("circuits", catalogue.circuits),
    ):
        metadata = export_module.build_metadata(
            table=table_name,
            version=catalogue.version,
            configuration=configuration,
            line=catalogue.loaded.layout.line_name,
            beam=beam,
            rules=rules,
        )
        stem = f"{table_name}_{configuration}_beam_{beam}"
        paths = export_module.write_table(
            frame, output_dir, stem, metadata, formats=formats
        )
        written.extend(paths)
        if verbose:
            for path in paths:
                print(f"    {len(frame):6d} rows -> {path.name}")

    if views:
        view_metadata = export_module.build_metadata(
            table="views",
            version=catalogue.version,
            configuration=configuration,
            line=catalogue.loaded.layout.line_name,
            beam=beam,
            rules=rules,
        )
        view_paths = views_module.write_views(
            catalogue, output_dir, metadata=view_metadata, formats=views
        )
        written.extend(view_paths)
        if verbose:
            for path in view_paths:
                print(f"    {'view':>6s} -> {path.name}")

    return written
