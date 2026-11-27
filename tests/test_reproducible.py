"""T15 (prerequisite): a rebuild reproduces the same tables.

The brief's T15 is "committed tables are up to date (rebuild and compare)".
Which formats get committed is open question Q7, so the committed-table check
cannot be written yet. What *can* be written, and must hold before committing
tables is sensible at all, is that two builds of the same lattice and the same
rules produce byte-identical tables.

This is not a formality. The build walks dictionaries and sets in several
places -- family summaries, circuit membership, coverage -- and any reliance on
iteration order that happens to vary would make a committed table churn on
every regeneration, drowning real changes in noise.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from catalogue.build import build, write


@pytest.fixture(scope="module")
def two_builds(acc_models_root: Path, catalogue_builds):
    """One shared build and one built here, independently.

    The second must be a genuinely separate ``build()`` call -- that is the
    whole point -- but the first can be the session's shared catalogue, which
    other modules have already paid for. Two builds cost ~5 minutes on this
    filesystem, so this halves the module.

    Independence is preserved: the shared build was produced by the same
    ``build()`` from the same inputs, and the comparison is still between two
    separate invocations rather than a catalogue against itself.

    It also covers something the two-fresh-builds version did not. The shared
    build reuses an already-loaded lattice (``build(loaded=...)``) while this
    one loads its own, so every assertion below now also says that reusing a
    lattice produces byte-identical output to loading it fresh.
    """
    pytest.importorskip("xtrack")
    shared = catalogue_builds("z", 1)
    fresh = build(acc_models_root, "z", 1)
    assert shared is not fresh, "the comparison must be between two builds"
    return shared, fresh


def test_tables_are_identical_between_builds(two_builds) -> None:
    first, second = two_builds
    for name in ("magnets", "devices", "multipoles", "circuits"):
        left = getattr(first, name)
        right = getattr(second, name)
        assert list(left.columns) == list(right.columns), f"{name}: column order"
        pd.testing.assert_frame_equal(
            left.reset_index(drop=True),
            right.reset_index(drop=True),
            check_exact=True,
            obj=f"{name} table",
        )


def test_row_order_is_stable(two_builds) -> None:
    """Row order must be deterministic, not just the set of rows.

    A committed table diffed line by line is useless if the order moves.
    """
    first, second = two_builds
    assert list(first.magnets["name"]) == list(second.magnets["name"])
    assert list(first.devices["name"]) == list(second.devices["name"])
    assert list(first.circuits["circuit"]) == list(second.circuits["circuit"])


def test_coverage_is_identical_between_builds(two_builds) -> None:
    first, second = two_builds
    assert first.coverage["n_magnets"] == second.coverage["n_magnets"]
    assert first.coverage["main_dipole_circuit_sizes"] == (
        second.coverage["main_dipole_circuit_sizes"]
    )
    assert sorted(first.coverage["septa"]) == sorted(second.coverage["septa"])
    assert first.coverage["trims"] == second.coverage["trims"]
    assert sorted(first.coverage["undefined_families"]) == sorted(
        second.coverage["undefined_families"]
    )


def test_written_csv_differs_only_in_the_timestamp(
    two_builds, tmp_path: Path
) -> None:
    """The only thing that may move between two builds is when they happened.

    ``rules_hash`` must be stable, since the rules did not change; if it moved,
    an output could not be traced to a reviewed commit (D21).
    """
    first, second = two_builds
    left_dir, right_dir = tmp_path / "a", tmp_path / "b"
    write(first, left_dir, formats=("csv",))
    write(second, right_dir, formats=("csv",))

    for path in sorted(left_dir.glob("*.csv")):
        other = right_dir / path.name
        assert other.exists(), f"{path.name} missing from the second build"
        left = [
            line
            for line in path.read_text().splitlines()
            if not line.startswith("# timestamp")
        ]
        right = [
            line
            for line in other.read_text().splitlines()
            if not line.startswith("# timestamp")
        ]
        assert left == right, (
            f"{path.name} differs between two builds beyond the timestamp; "
            f"committed tables would churn"
        )
        assert any(line.startswith("# rules_hash") for line in left)
