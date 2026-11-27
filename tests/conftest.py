"""Shared fixtures.

The lattice checkout is external and large, so the real-lattice tests skip
rather than fail when it is absent. Point them elsewhere with
``--acc-models=<path>`` or the ``ACC_MODELS_FCC_EE`` environment variable.
"""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest

DEFAULT_ACC_MODELS = Path(__file__).resolve().parents[1].parent / "acc-models-fcc-ee"

CONFIGURATIONS = ("z", "w", "h", "t")


def pytest_configure(config: pytest.Config) -> None:
    """Choose the rule set before any catalogue module is imported.

    The stage modules read their rules at import, and nothing guesses a version
    any more, so the choice has to be made here. The set matching the lattice
    under test is the honest one: the tests then exercise the rules that lattice
    would really be built with.
    """
    import os

    from catalogue import rules

    if os.environ.get(rules.RULES_ENV):
        return
    root = (
        config.getoption("--acc-models")
        or os.environ.get("ACC_MODELS_FCC_EE")
        or DEFAULT_ACC_MODELS
    )
    version_file = Path(root) / "VERSION"
    if version_file.exists():
        try:
            rules.use(rules.resolve_for_version(version_file.read_text().strip()))
            return
        except rules.RulesError:
            pass
    available = rules.available_rule_sets()
    if available:
        rules.use(rules.RULES_ROOT / available[-1])


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--acc-models",
        action="store",
        default=None,
        help="path to an acc-models-fcc-ee checkout",
    )


@pytest.fixture(scope="session")
def acc_models_root(request: pytest.FixtureRequest) -> Path:
    candidate = (
        request.config.getoption("--acc-models")
        or os.environ.get("ACC_MODELS_FCC_EE")
        or DEFAULT_ACC_MODELS
    )
    root = Path(candidate).resolve()
    if not (root / "VERSION").exists():
        pytest.skip(
            f"no acc-models-fcc-ee checkout at {root}; pass --acc-models=<path> "
            f"or set ACC_MODELS_FCC_EE"
        )
    return root


@pytest.fixture(scope="session")
def lattice_version(acc_models_root: Path) -> str:
    """The checked-out lattice version, e.g. ``LCC_107.0.3``."""
    return (acc_models_root / "VERSION").read_text().strip()


class _LazyLattices(Mapping):
    """Beam-1 lattices, loaded on first access and kept for the session.

    A mapping rather than a dict because the two access patterns want
    different things: a test that iterates (``.items()``) wants every
    configuration and pays for them, while a test that asks for ``["z"]``
    should not pay for w, h and t. Building the dict eagerly made every
    single-module run load four lattices.

    Read-only by contract (D5): nothing may mutate the lines inside.
    """

    def __init__(self, root: Path, configurations: Sequence[str]) -> None:
        self._root = root
        self._configurations = tuple(configurations)
        self._loaded: dict[str, Any] = {}

    def __getitem__(self, configuration: str):
        if configuration not in self._configurations:
            raise KeyError(configuration)
        if configuration not in self._loaded:
            from catalogue.lattice import load_lattice

            self._loaded[configuration] = load_lattice(
                self._root, configuration, beam=1
            )
        return self._loaded[configuration]

    def __iter__(self):
        return iter(self._configurations)

    def __len__(self) -> int:
        return len(self._configurations)


@pytest.fixture(scope="session")
def loaded_lattices(acc_models_root: Path, available_configurations) -> Mapping:
    """Every available beam-1 configuration, each loaded at most once.

    Loading plus twiss is the expensive part, so this is shared, and
    ``catalogue_builds`` reuses these rather than loading its own copies.
    """
    pytest.importorskip("xtrack")
    return _LazyLattices(acc_models_root, available_configurations)


@pytest.fixture(scope="session")
def available_configurations(acc_models_root: Path) -> tuple[str, ...]:
    """The configurations this checkout actually ships.

    A dev branch may carry only ``z``, so nothing may hard-code the four.
    """
    from catalogue.lattice import discover_configurations

    return tuple(discover_configurations(acc_models_root / "lattices"))


@pytest.fixture(scope="session")
def catalogue_builds(acc_models_root: Path, loaded_lattices: Mapping):
    """One full ``build()`` per (configuration, beam), shared by every test.

    A build is ~40 s. Nine modules each used to build ``z`` beam 1 for
    themselves, which is most of a slow run for no added coverage: the same
    inputs and the same code give the same catalogue.

    Returns a getter, not a dict, so a module asking for ``z`` does not pay for
    ``w``, ``h`` and ``t``.

    The result is **shared mutable state**. Tests must treat it as read-only,
    which decision D5 asks of all catalogue code anyway. A test that needs to
    mutate a catalogue, or that is *about* building twice, must call ``build()``
    itself — ``test_reproducible.py`` does exactly that, deliberately.
    """
    pytest.importorskip("xtrack")
    from catalogue.build import build

    cache: dict[tuple[str, int], object] = {}

    def get(configuration: str = "z", beam: int = 1):
        key = (configuration, beam)
        if key not in cache:
            # Beam 1 lattices are already loaded and twissed; reuse them rather
            # than paying for a second load of the same file.
            reuse = loaded_lattices.get(configuration) if beam == 1 else None
            cache[key] = build(
                acc_models_root, configuration, beam, loaded=reuse
            )
        return cache[key]

    return get


#: Rows kept per (region, type) group when sampling a catalogue for the view
#: tests. Three is enough for a section bar to have something to count.
SAMPLE_PER_GROUP = 3


def _stratified(frame, columns, per_group=SAMPLE_PER_GROUP):
    """A few rows from every group, so no region or type disappears."""
    if frame is None or not len(frame):
        return frame
    present = [c for c in columns if c in frame.columns]
    if not present:
        return frame.head(per_group * 20).reset_index(drop=True)
    return (
        frame.groupby(present, sort=False, dropna=False)
        .head(per_group)
        .reset_index(drop=True)
    )


@pytest.fixture(scope="session")
def sampled_catalogues(catalogue_builds):
    """A catalogue with the same shape as a real one but far fewer rows.

    The view tests check structure -- headings, titles, section bars,
    autofilters, number formats -- and none of them needs every magnet. Writing
    the full workbook costs about 110 s because it sets four style attributes
    on roughly 312 000 cells, which made the two writes a third of the suite.

    Sampling is stratified by region and type so every group a sheet might
    split on still has rows, and the circuits table is kept whole since it is
    small and the circuit sheets group by it.
    """
    import dataclasses

    cache = {}

    def get(configuration: str = "z", beam: int = 1):
        key = (configuration, beam)
        if key not in cache:
            full = catalogue_builds(configuration, beam)
            cache[key] = dataclasses.replace(
                full,
                magnets=_stratified(full.magnets, ["region", "element_type"]),
                devices=_stratified(full.devices, ["region", "device_type"]),
                multipoles=_stratified(
                    full.multipoles, ["region", "multipole_type"]
                ),
            )
        return cache[key]

    return get


@pytest.fixture(scope="session")
def styled_workbooks(sampled_catalogues, tmp_path_factory):
    """One written .xlsx per (configuration, beam), shared by every test.

    Styling 14 sheets sets a style object on roughly 270 000 cells, so writing
    it is expensive and two modules used to write an identical z beam-1
    workbook. The tests only ever read it.

    The metadata comes from the catalogue rather than a hard-coded version, so
    a workbook can never claim to describe a different lattice from the one it
    was built from.
    """
    pytest.importorskip("openpyxl")
    from catalogue.views import write_excel

    cache: dict[tuple[str, int], Path] = {}

    def get(configuration: str = "z", beam: int = 1) -> Path:
        key = (configuration, beam)
        if key not in cache:
            catalogue = sampled_catalogues(configuration, beam)
            directory = tmp_path_factory.mktemp(f"xlsx_{configuration}_{beam}")
            cache[key] = write_excel(
                catalogue,
                directory / "report.xlsx",
                metadata={
                    "version": catalogue.version,
                    "configuration": configuration,
                    "beam": beam,
                },
            )
        return cache[key]

    return get


@pytest.fixture(autouse=True)
def _restore_active_rule_set():
    """Put the process-global rule set back after every test.

    ``rules.use()`` is process-wide, and the stage modules read their rules once
    at import. A test that runs the CLI resolves the checkout's own rule set and
    leaves it selected, so a later test comparing against a fresh load saw a
    different rule set from the one the module under test had frozen.
    """
    from catalogue import rules

    before = rules._active
    yield
    rules._active = before


# ── Test tiers ───────────────────────────────────────────────────────────────
#
# Two tiers, assigned automatically from what each test asks for, so they
# cannot drift as tests are added:
#
#   fast       no lattice at all -- rules, schema, pure functions. Seconds.
#   invariant  needs a lattice, and asserts what must hold for ANY FCC-ee
#              lattice. There is no third tier: nothing in the suite is pinned
#              to a particular lattice version any more.
#
# Day to day and before a release are now the same command: `pytest`.


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    for item in items:
        if any(item.get_closest_marker(name) for name in ("fast", "invariant")):
            continue  # an explicit marker always wins
        if "acc_models_root" in item.fixturenames:
            item.add_marker(pytest.mark.invariant)
        else:
            item.add_marker(pytest.mark.fast)
