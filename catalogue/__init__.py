"""FCC-ee magnet catalogue generator.

The package holds code only. Every piece of FCC-specific knowledge — family
names, prefixes, marker names, IP names, circuit membership — belongs in
``catalogue_rules/``. Code in here must stay readable as a
description of *how* the catalogue is built, never *what* the FCC-ee is called.

Modules, in dependency order:

``lattice``
    Load the line and derive the quantities everything else reads: element
    table, twiss, survey, magnetic rigidity. Never modifies the line.
``topology``
    Regions from the lattice markers; one implementation shared by labels,
    circuits and naming.
``naming``
    Cell numbering and the rule engine that turns an old name into a type code.
``strengths``
    Normalised strengths, fields and gradients.
``beams``
    Beam-2 hardware columns, by rule or by geometric match.
``devices``
    Correctors and BPMs.
``circuits``
    Circuit membership, by rule.
``validate``
    Invariants, coverage report and validation report.
``export``
    CSV and TFS tables (primary), Excel and text catalogues (views).
"""

from catalogue.lattice import LatticeLayout, LoadedLattice, load_lattice

__all__ = ["LatticeLayout", "LoadedLattice", "load_lattice"]
