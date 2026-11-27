"""Load a lattice and derive the quantities the rest of the catalogue reads.

This module is the only place that touches files and Xsuite loading. It is also
the place that enforces the rule that the catalogue never modifies the
line. The guard is :meth:`LoadedLattice.assert_line_unchanged`, which compares
``line.element_names`` against the snapshot taken at load time.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

C_LIGHT = 299792458.0

LAYOUT_PATTERNS: dict[int, tuple[tuple[str, str], ...]] = {
    1: (
        ("fccee_{configuration}_beam_1_positrons.json", "fccee_p_ring"),
        ("fccee_{configuration}.json", "fccee_p_ring"),
    ),
    2: (("fccee_{configuration}_beam_2_electrons.json", "fccee_e_ring"),),
}


class LatticeError(RuntimeError):
    """Raised when a lattice cannot be located or fails a precondition."""


@dataclass(frozen=True)
class LatticeLayout:
    """Where a configuration's lattice lives and what the line inside is called."""

    path: Path
    line_name: str
    configuration: str
    beam: int

    @property
    def source_name(self) -> str:
        return self.path.name


def discover_configurations(lattice_root: Path) -> list[str]:
    """Return the configurations for which a beam-1 lattice exists, sorted.

    A directory counts only when a file matching one of the beam-1 patterns is
    present, so an empty or half-populated energy directory is simply absent
    from the result rather than failing later.
    """
    if not lattice_root.is_dir():
        raise LatticeError(f"lattice root does not exist: {lattice_root}")

    found = []
    for entry in sorted(lattice_root.iterdir()):
        if not entry.is_dir():
            continue
        if _resolve_layout(lattice_root, entry.name, beam=1) is not None:
            found.append(entry.name)
    return found


def _resolve_layout(
    lattice_root: Path, configuration: str, beam: int
) -> LatticeLayout | None:
    """First matching layout for this configuration and beam, or ``None``."""
    try:
        patterns = LAYOUT_PATTERNS[beam]
    except KeyError:
        raise LatticeError(f"beam must be 1 or 2, got {beam!r}") from None

    for filename, line_name in patterns:
        candidate = lattice_root / configuration / filename.format(
            configuration=configuration
        )
        if candidate.exists():
            return LatticeLayout(
                path=candidate,
                line_name=line_name,
                configuration=configuration,
                beam=beam,
            )
    return None


def resolve_layout(lattice_root: Path, configuration: str, beam: int) -> LatticeLayout:
    """Like :func:`_resolve_layout` but raises a usable message when absent."""
    layout = _resolve_layout(lattice_root, configuration, beam)
    if layout is not None:
        return layout

    tried = [
        pattern.format(configuration=configuration)
        for pattern, _ in LAYOUT_PATTERNS.get(beam, ())
    ]
    directory = lattice_root / configuration
    available = sorted(p.name for p in directory.glob("*.json")) if directory.is_dir() else []
    raise LatticeError(
        f"no beam-{beam} lattice for configuration {configuration!r} under "
        f"{lattice_root}. Tried {tried}. Present: {available or 'nothing'}. "
    )


def read_version(acc_models_root: Path) -> str:
    """Lattice version string, e.g. ``LCC_107.0.3``, from the ``VERSION`` file."""
    version_file = acc_models_root / "VERSION"
    if not version_file.exists():
        raise LatticeError(f"no VERSION file at {version_file}")
    version = version_file.read_text().strip()
    if not version:
        raise LatticeError(f"VERSION file is empty: {version_file}")
    return version


def model_from_version(version: str) -> str:
    """``LCC_107.0.3`` -> ``LCC_107``; the model family without the patch level."""
    return version.rsplit(".", 2)[0]


@dataclass
class LoadedLattice:
    """A loaded line plus the derived quantities the catalogue reads.

    Attributes are populated once at construction. Nothing in this class, or
    anywhere downstream, may mutate ``line``.
    """

    layout: LatticeLayout
    version: str
    line: Any
    table: Any
    twiss: Any
    brho: float
    circumference: float
    _element_names_at_load: tuple[str, ...] = field(repr=False, default=())
    _survey_cache: dict[float, Any] = field(
        default_factory=dict, repr=False, compare=False
    )

    @property
    def configuration(self) -> str:
        return self.layout.configuration

    @property
    def beam(self) -> int:
        return self.layout.beam

    @property
    def model(self) -> str:
        return model_from_version(self.version)

    def assert_line_unchanged(self, context: str = "") -> None:
        """Check the line is untouched. Call after any stage that walks it.

        Raises
        ------
        LatticeError
            If elements were inserted, removed, renamed or reordered.
        """
        current = tuple(self.line.element_names)
        if current == self._element_names_at_load:
            return

        before = set(self._element_names_at_load)
        after = set(current)
        added = sorted(after - before)
        removed = sorted(before - after)
        where = f" ({context})" if context else ""
        raise LatticeError(
            f"the lattice line was modified{where}: "
            f"{len(self._element_names_at_load)} -> {len(current)} elements, "
            f"added={added[:5]}{'...' if len(added) > 5 else ''}, "
            f"removed={removed[:5]}{'...' if len(removed) > 5 else ''}. "
            f"The catalogue must not insert, remove, slice or replace "
            f"elements: inserting at a position inside a thick element makes "
            f"xtrack slice it, and the magnet then drops out of the catalogue."
        )

    def survey(self, theta0: float) -> Any:
        """Survey with a given initial angle, cached per ``theta0``.

        ``line.survey()`` does not modify the line, but it is expensive enough
        on a 90 km ring to be worth computing once per angle.
        """
        key = float(theta0)
        if key not in self._survey_cache:
            self._survey_cache[key] = self.line.survey(theta0=key)
        return self._survey_cache[key]

    def survey_shifted(self, theta0: float, origin: str) -> dict[str, np.ndarray]:
        """Survey coordinates translated so ``origin`` sits at (0, 0, 0).

        Returns a mapping axis -> array aligned with the survey element order.
        """
        sv = self.survey(theta0)
        names = [str(n) for n in sv["name"]]
        try:
            index = names.index(origin)
        except ValueError:
            raise LatticeError(
                f"survey origin {origin!r} is not an element of the "
                f"{self.configuration} beam-{self.beam} line"
            ) from None

        shifted = {}
        for axis in ("X", "Y", "Z"):
            coord = np.asarray(sv[axis], dtype=float)
            shifted[axis] = coord - coord[index]
        return shifted

    def survey_index(self, theta0: float) -> dict[str, int]:
        sv = self.survey(theta0)
        return {str(n): i for i, n in enumerate(sv["name"])}

    def twiss_at(self, name: str, column: str) -> float:
        """Twiss value at an element entrance, or NaN when absent.

        Markers and devices are not in every twiss table; a missing row is a
        legitimate absence, reported as NaN rather than raised, because the
        catalogue lists hardware that optics does not always see.
        """
        index = self._twiss_index.get(name)
        if index is None:
            return float("nan")
        try:
            return float(self.twiss[column][index])
        except (KeyError, IndexError, TypeError, ValueError):
            return float("nan")

    def __post_init__(self) -> None:
        self._twiss_index = {name: i for i, name in enumerate(self.twiss.name)}


def load_lattice(
    acc_models_root: Path,
    configuration: str,
    beam: int = 1,
    *,
    twiss_4d: bool = True,
) -> LoadedLattice:
    """Load one configuration and beam, and derive table, twiss and Bρ.

    Parameters
    ----------
    acc_models_root
        Root of an ``acc-models-fcc-ee`` checkout (the directory with
        ``VERSION`` and ``lattices/``).
    configuration
        Energy configuration directory name, e.g. ``z``, ``w``, ``h``, ``t``.
    beam
        1 or 2. Beam 2 exists only on the acc-models ``dev/*`` branches.
    twiss_4d
        Use ``twiss4d()``. The catalogue describes hardware, so the transverse
        solution is what it reads; 6D is not needed and is slower.

    Notes
    -----
    Imports xtrack lazily so that the rule-only tests and the YAML checks run
    without an Xsuite installation.
    """
    import xtrack as xt

    acc_models_root = Path(acc_models_root)
    version = read_version(acc_models_root)
    layout = resolve_layout(acc_models_root / "lattices", configuration, beam)

    loaded = xt.load(str(layout.path))
    try:
        line = loaded.lines[layout.line_name]
    except (AttributeError, KeyError):
        available = sorted(getattr(loaded, "lines", {}) or {})
        raise LatticeError(
            f"line {layout.line_name!r} not found in {layout.path}. "
            f"Available: {available}"
        ) from None

    element_names_at_load = tuple(line.element_names)
    table = line.get_table()
    twiss = line.twiss4d() if twiss_4d else line.twiss()

    particle = line.particle_ref
    brho = float(particle.p0c[0]) / float(particle.q0) / C_LIGHT

    return LoadedLattice(
        layout=layout,
        version=version,
        line=line,
        table=table,
        twiss=twiss,
        brho=brho,
        circumference=float(table.s[-1]),
        _element_names_at_load=element_names_at_load,
    )


def marker_positions(loaded: LoadedLattice) -> dict[str, float]:
    """Every marker in the line, name -> s.

    Markers are the only topology input the catalogue trusts, so this is
    deliberately a plain unfiltered dump; selecting which markers matter is the
    job of ``topology`` driven by ``topology.yaml``.
    """
    return {
        str(name): float(s)
        for name, s, element_type in zip(
            loaded.table.name, loaded.table.s, loaded.table.element_type
        )
        if str(element_type).lower() == "marker"
    }


def element_length(loaded: LoadedLattice, name: str) -> float:
    """Length of an element, 0.0 for anything thin or length-less."""
    return float(getattr(loaded.line[name], "length", 0.0) or 0.0)


_TRAILING_INDEX = re.compile(r"[_\.]?\d+$")


def family_of(name: str) -> str:
    """Family of an element: its name with the trailing running index removed.

    ``mbd.1680`` -> ``MBD``, ``qd18f.0`` -> ``QD18F``. This is the old code's
    definition, kept so the reference tables stay comparable. Note that a family
    is an *optics* grouping that can change with energy, which is why circuit
    membership must not be driven by a hand-written family list.
    """
    return _TRAILING_INDEX.sub("", name).upper()
