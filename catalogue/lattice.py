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
from collections.abc import Sequence
from typing import Any

import numpy as np

C_LIGHT = 299792458.0

#: The whole machine is one file: an Environment holding every energy and both
#: beams, as lines named ``<configuration>_<beam token>``.
LATTICE_FILE = "fccee.json"

#: Strengths are stored apart from the geometry and must be loaded on top of
#: it. Skipping this leaves the geometry intact and every gradient at zero, so
#: :func:`load_lattice` refuses a line whose quadrupoles are all dead.
OPTICS_PATTERN = "strengths/optics_{configuration}.json"

#: Beam -> the token naming its line and suffixing its element names.
BEAM_TOKENS: dict[int, str] = {1: "p", 2: "e"}


def beam_label(beam: int) -> str:
    """The suffix of a new name: ``P`` for beam 1, ``E`` for beam 2."""
    return BEAM_TOKENS[beam].upper()


def is_mirrored(beam: int) -> bool:
    """Whether the beam travels against beam 1, so that its right is our left.

    L and R follow the LHC convention: they are those of the positron beam
    (beam 1, clockwise), for both beams.
    """
    return beam == 2


class LatticeError(RuntimeError):
    """Raised when a lattice cannot be located or fails a precondition."""


@dataclass(frozen=True)
class LatticeLayout:
    """Where a configuration's lattice lives and what the line inside is called."""

    path: Path
    line_name: str
    configuration: str
    beam: int
    optics_path: Path
    #: Every element of this line carries this suffix, e.g. ``qd0ar.0.p``.
    name_suffix: str

    @property
    def source_name(self) -> str:
        return self.path.name


def discover_configurations(acc_models_root: Path) -> list[str]:
    """Return the configurations with a loadable lattice, sorted.

    A configuration exists when its strengths file does, since the geometry
    file is shared by all of them. An energy whose strengths are not published
    yet is simply absent from the result rather than failing later.
    """
    if not acc_models_root.is_dir():
        raise LatticeError(f"acc-models root does not exist: {acc_models_root}")

    pattern = OPTICS_PATTERN.format(configuration="*")
    found = []
    for optics in sorted(acc_models_root.glob(pattern)):
        configuration = optics.stem.split("_", 1)[-1]
        if _resolve_layout(acc_models_root, configuration, beam=1) is not None:
            found.append(configuration)
    return found


def _resolve_layout(
    acc_models_root: Path, configuration: str, beam: int
) -> LatticeLayout | None:
    """Layout for this configuration and beam, or ``None`` if a file is absent."""
    try:
        token = BEAM_TOKENS[beam]
    except KeyError:
        raise LatticeError(f"beam must be 1 or 2, got {beam!r}") from None

    path = acc_models_root / LATTICE_FILE
    optics = acc_models_root / OPTICS_PATTERN.format(configuration=configuration)
    if not path.exists() or not optics.exists():
        return None

    return LatticeLayout(
        path=path,
        line_name=f"{configuration}_{token}",
        configuration=configuration,
        beam=beam,
        optics_path=optics,
        name_suffix=f".{token}",
    )


def resolve_layout(
    acc_models_root: Path, configuration: str, beam: int
) -> LatticeLayout:
    """Like :func:`_resolve_layout` but raises a usable message when absent."""
    layout = _resolve_layout(acc_models_root, configuration, beam)
    if layout is not None:
        return layout

    tried = [LATTICE_FILE, OPTICS_PATTERN.format(configuration=configuration)]
    missing = [name for name in tried if not (acc_models_root / name).exists()]
    published = sorted(
        p.stem.split("_", 1)[-1]
        for p in acc_models_root.glob(OPTICS_PATTERN.format(configuration="*"))
    )
    raise LatticeError(
        f"no beam-{beam} lattice for configuration {configuration!r} under "
        f"{acc_models_root}: missing {missing}. "
        f"Configurations present: {published or 'none'}."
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


def _assert_strengths_loaded(line: Any, table: Any, layout: LatticeLayout) -> None:
    """Refuse a line whose quadrupoles are all at zero gradient.

    Geometry and strengths live in separate files, and a line built from the
    geometry alone is perfectly self-consistent: the ring still closes and the
    survey still checks out, but every gradient and every field reads zero. The
    catalogue would then publish a complete set of tables full of zeros. A ring
    with no focusing is not a lattice, so this is treated as a failed load.

    The element kind comes from the table, not from the object: indexing a line
    hands back a view onto the element, whose class name is the view's.
    """
    quadrupoles = 0
    for name, element_type in zip(table.name, table.element_type):
        if str(element_type) != "Quadrupole":
            continue
        quadrupoles += 1
        if abs(float(getattr(line[str(name)], "k1", 0.0) or 0.0)) > 0.0:
            return

    if not quadrupoles:
        raise LatticeError(
            f"line {layout.line_name!r} has no quadrupoles at all, which no "
            f"FCC-ee lattice should: {layout.path} may hold a different model."
        )
    raise LatticeError(
        f"all {quadrupoles} quadrupoles in line {layout.line_name!r} have "
        f"k1 = 0, so the strengths in {layout.optics_path.name} did not reach "
        f"the line. The geometry loads without them and validates, which is "
        f"why this is checked here rather than left to the report."
    )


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
        ``VERSION``, ``fccee.json`` and ``strengths/``).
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
    layout = resolve_layout(acc_models_root, configuration, beam)

    env = xt.load(str(layout.path))
    env.vars.load(str(layout.optics_path))
    try:
        line = env.lines[layout.line_name]
    except (AttributeError, KeyError):
        available = sorted(getattr(env, "lines", {}) or {})
        raise LatticeError(
            f"line {layout.line_name!r} not found in {layout.path}. "
            f"Available: {available}"
        ) from None

    element_names_at_load = tuple(line.element_names)
    table = line.get_table()
    _assert_strengths_loaded(line, table, layout)

    # Both beams are twissed in the stored direction, beam 2 included, even
    # though the acc-models scenario reverses it. The catalogue reads marker s
    # from the twiss and element s from the table, and those two scales have to
    # agree: reversing one of them measures s from the other end of the ring
    # and silently moves every region boundary. The only other columns read
    # here are betx and bety. Reversing beam 2 is a deliberate change that has
    # to rework the s handling with it, not a flag to flip.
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

#: A beam token appended to every element name, with an optional repeat count
#: that xtrack adds when one element appears more than once (``...p::1``).
_BEAM_SUFFIX = re.compile(
    r"\.(?:" + "|".join(sorted(BEAM_TOKENS.values())) + r")(?:::\d+)?$"
)


def strip_beam_suffix(name: str) -> str:
    """``qd0ar.0.p`` -> ``qd0ar.0``; the name without its beam token.

    Both beams live in one file, so every element name ends in ``.p`` or
    ``.e``. Catalogue tables keep the full name, because that is what the
    lattice calls the element, but anything that reads *structure* out of a
    name has to remove the token first.
    """
    return _BEAM_SUFFIX.sub("", name)


def family_of(name: str, qualifiers: Sequence[str] = ()) -> str:
    """Family of an element: its name with the trailing running index removed.

    ``mbd.1680.p`` -> ``MBD``, ``qd18f.0.e`` -> ``QD18F``. The beam token goes
    first, or it would be mistaken for the name's tail and leave the index in
    place. A family is an *optics* grouping that can change with energy, which
    is why circuit membership must not be driven by a hand-written family list.

    ``qualifiers`` are trailing name parts that say where a magnet sits rather
    than what it is, declared in the rules and passed in by the caller, so this
    module stays free of lattice vocabulary. Stripping one lets a magnet rejoin
    the family it is identical to: ``mbd.4131_high_energy`` -> ``MBD``. It
    cannot merge families that differ, because a family that carries its own
    identity keeps it: ``mbd0r_rf.3_high_energy`` -> ``MBD0R_RF``.
    """
    return _TRAILING_INDEX.sub("", bare_name(name, qualifiers)).upper()


def bare_name(name: str, qualifiers: Sequence[str] = ()) -> str:
    """The element name without its beam token or a declared qualifier.

    ``mbd.4131_high_energy.p`` -> ``mbd.4131``. This is the form in which the
    same magnet is recognisable across configurations, where one may qualify a
    name that another does not.
    """
    bare = strip_beam_suffix(name)
    for qualifier in qualifiers:
        suffix = f"_{qualifier}"
        if bare.endswith(suffix):
            return bare[: -len(suffix)]
    return bare
