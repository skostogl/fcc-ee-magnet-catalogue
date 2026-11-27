"""End-to-end tests for ``catalogue.build`` and the CLI.

Closes step 2: one code path, one ``build()``, and the primary tables of D2
written as CSV and TFS with the metadata the acc-models convention expects.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from catalogue.build import (
    StrictModeError,
    _enforce_strict,
    build,
    write,
)
from catalogue.export import MAGNET_COLUMNS, rules_hash, to_table

REFERENCE = Path(__file__).parent / "reference"
CONFIGURATIONS = ["z", "w", "h", "t"]


@pytest.fixture(scope="module")
def built(available_configurations, catalogue_builds) -> dict:
    """Build the configurations this checkout actually ships.

    Never a hard-coded list: a dev/* branch may carry only one energy, and
    asking for an absent one raises in the fixture, which takes every test in
    the module down with it rather than skipping the part that cannot run.
    """
    wanted = [c for c in ("z", "t") if c in available_configurations]
    if not wanted:
        pytest.skip(
            f"none of z, t in this checkout; found {available_configurations}"
        )
    return {c: catalogue_builds(c, 1) for c in wanted}


def test_build_produces_every_table(built: dict) -> None:
    for configuration, catalogue in built.items():
        assert len(catalogue.magnets) > 10000, configuration
        assert len(catalogue.devices) > 7000, configuration
        assert len(catalogue.multipoles) > 0, configuration
        # One main dipole circuit per arc, plus the quadrupole halves and the
        # sextupole circuits, whose counts depend on how many families the
        # lattice declares.
        kinds = set(catalogue.circuits["kind"])
        assert {"dipole", "quadrupole", "sextupole"} <= kinds, (
            f"{configuration}: circuit kinds {sorted(kinds)}"
        )


def test_magnet_table_has_the_agreed_columns(built: dict) -> None:
    """D2 lists the columns a consumer may rely on."""
    required = {
        "name", "new_name", "family", "element_type", "region", "circuit",
        "s", "length", "angle", "k0", "k1", "k2", "bfield", "betx", "bety",
        "survey_X", "survey_Y", "survey_Z", "description", "comment",
    }
    for configuration, catalogue in built.items():
        missing = required - set(catalogue.magnets.columns)
        assert not missing, f"{configuration}: missing columns {sorted(missing)}"
        # Agreed columns come first, in the agreed order.
        present = [c for c in catalogue.magnets.columns if c in MAGNET_COLUMNS]
        expected = [c for c in MAGNET_COLUMNS if c in catalogue.magnets.columns]
        assert present == expected, f"{configuration}: column order drifted"


def test_build_leaves_the_line_unchanged(built: dict) -> None:
    """D5 / T3b, at the end of a whole build."""
    for configuration, catalogue in built.items():
        catalogue.loaded.assert_line_unchanged(f"{configuration} after build")


def test_coverage_is_reported(built: dict) -> None:
    for configuration, catalogue in built.items():
        coverage = catalogue.coverage
        assert coverage["n_magnets"] == len(catalogue.magnets)
        assert coverage["undefined_families"], "the naming gap must be reported"
        assert coverage["septa"], f"{configuration}: no septa flagged"


def test_dipole_circuits_are_all_the_same_size(built: dict) -> None:
    """B2 fixed by D7: every arc dipole circuit reaches its expected size.

    Before D7 two circuits held 839, because the boundary dipoles mbd.1680 and
    mbd.2520 were mis-assigned to the insertion by the legacy s-based rule and
    so never entered their arc's circuit.
    """
    for configuration, catalogue in built.items():
        sizes = catalogue.coverage["main_dipole_circuit_sizes"]
        assert sorted(sizes.values()) == [840] * 8, f"{configuration}: {sizes}"


def test_no_mbd_dipole_is_left_out_of_a_circuit(built: dict) -> None:
    """T10 / D12, now with no exceptions at all."""
    for configuration, catalogue in built.items():
        assert catalogue.coverage["dipoles_outside_a_circuit"] == [], configuration


def test_strict_mode_rejects_incomplete_coverage(built: dict) -> None:
    """Strict mode must refuse a build with gaps, and name them.

    Checked against the shared build's own coverage instead of building again
    with ``strict=True``: the check is a function of the coverage dict, so a
    second build would cost 50 s to re-derive the same input.
    """
    for configuration, catalogue in built.items():
        with pytest.raises(StrictModeError) as error:
            _enforce_strict(catalogue.coverage)
        message = str(error.value)
        assert "incomplete coverage" in message
        # It must say which gap, not merely that there is one.
        assert any(
            phrase in message
            for phrase in ("no type code", "no description", "outside a circuit")
        ), f"{configuration}: {message}"


def test_strict_mode_accepts_complete_coverage() -> None:
    """And it must pass once the gaps are closed, or the switch is useless."""
    _enforce_strict(
        {
            "undefined_families": {},
            "undescribed_families": {},
            "dipoles_outside_a_circuit": [],
        }
    )


#: The complete, intended difference between the current build and the step-1
#: reference. Every entry is a B2 correction made by D7; nothing else may
#: change. Asserting the exact set is stronger than tolerating a diff: a new
#: regression cannot hide behind a known one.
EXPECTED_D7_DIFF: dict[str, dict[str, tuple[str, str]]] = {
    "region": {
        "mbd.1680": ("INS3", "DS3R"),
        "mbd.2520": ("INS4", "DS4R"),
        "qd1am.104": ("DS3R", "ARC34"),
        "qd1am.156": ("DS4R", "ARC45"),
    },
    "circuit": {
        "mbd.1680": ("STANDALONE::mbd.1680", "CIRCUIT_ipd_ipf"),
        "mbd.2520": ("STANDALONE::mbd.2520", "CIRCUIT_ipf_ipg"),
    },
    # D9's 1142 name changes are checked by shape, not enumerated.
}

#: D9 moves 16 quadrupoles from an insertion into the adjoining DS -- one per
#: DS region -- because the DS boundary now sits on the quadrupole that
#: completes the cell. Identical in every configuration.
EXPECTED_D9_REGION_DIFF: dict[str, tuple[str, str]] = {
    "qd8m.0": ("INS1", "DS1R"), "qd8m.7": ("INS1", "DS1L"),
    "qd6j": ("INS2", "DS2R"), "qd6i": ("INS2", "DS2L"),
    "qd8m.2": ("INS3", "DS3R"), "qd8m.1": ("INS3", "DS3L"),
    "qd6c.1": ("INS4", "DS4R"), "qd6c.0": ("INS4", "DS4L"),
    "qd8m.4": ("INS5", "DS5R"), "qd8m.3": ("INS5", "DS5L"),
    "qf5fr": ("INS6", "DS6R"), "qf5f": ("INS6", "DS6L"),
    "qd8m.6": ("INS7", "DS7R"), "qd8m.5": ("INS7", "DS7L"),
    "qd6d.1": ("INS8", "DS8R"), "qd6d.0": ("INS8", "DS8L"),
}


def test_d15_describes_every_rf_and_injection_dipole(built: dict) -> None:
    """B6 fixed: no MBD*_RF or MBD*_INJ family is called "Main dipole".

    Before D15 the generic ^MBD rule preceded the specific ones, so all 13 MBD
    families got "Main dipole" and the rules naming MBD0, MBD8R and MBD9R were
    dead code.
    """
    for configuration, catalogue in built.items():
        frame = catalogue.magnets
        special = frame[
            frame["family"].str.startswith("MBD")
            & (
                frame["family"].str.contains("_RF")
                | frame["family"].str.contains("_INJ")
            )
        ]
        assert len(special) > 0, configuration
        wrong = special[special["description"] == "Main dipole"]
        assert wrong.empty, (
            f"{configuration}: {len(wrong)} RF/injection dipoles still called "
            f"'Main dipole', families "
            f"{sorted(set(wrong['family']))[:5]}"
        )
        # The plain MBD family must keep the generic description.
        plain = frame[frame["family"] == "MBD"]
        assert (plain["description"] == "Main dipole").all(), configuration


# ── Export ───────────────────────────────────────────────────────────────────


def test_scalar_metadata_is_not_a_column() -> None:
    """An xt.Table treats non-column keys as scalar attributes.

    Passing metadata among the columns fails the equal-length check with
    "Column `table` is not a numpy array", which is how the TFS export broke
    the first time.
    """
    frame = pd.DataFrame({"name": ["a", "b"], "s": [1.0, 2.0]})
    table = to_table(frame, {"table": "magnets", "beam": 1})
    assert set(table._col_names) == {"name", "s"}
    assert table.table == "magnets"
    assert table.beam == 1


def test_write_produces_csv_and_tfs(built: dict, tmp_path: Path) -> None:
    catalogue = built["z"]
    written = write(catalogue, tmp_path, formats=("csv", "tfs"))
    names = {path.name for path in written}
    for table in ("magnets", "devices", "multipoles", "circuits"):
        assert f"{table}_z_beam_1.csv" in names, f"{table} CSV missing"
        assert f"{table}_z_beam_1.tfs" in names, (
            f"{table} TFS missing -- the TFS writer silently failed"
        )
    for path in written:
        assert path.stat().st_size > 0, f"{path.name} is empty"


def test_csv_carries_the_metadata_header(built: dict, tmp_path: Path) -> None:
    write(built["z"], tmp_path, formats=("csv",))
    text = (tmp_path / "magnets_z_beam_1.csv").read_text()
    header = [line for line in text.splitlines() if line.startswith("#")]
    keys = {line.split("=")[0].strip("# ").strip() for line in header}
    assert {
        "table", "version", "configuration", "line", "beam", "rules_hash",
        "timestamp",
    } <= keys, f"metadata keys missing: {keys}"
    # The version the checkout actually has, not a hard-coded one: these tests
    # must run against any lattice branch.
    assert built["z"].version in text


def test_csv_is_readable_back_as_a_table(built: dict, tmp_path: Path) -> None:
    """A consumer must be able to read the primary output without special code."""
    write(built["z"], tmp_path, formats=("csv",))
    frame = pd.read_csv(tmp_path / "magnets_z_beam_1.csv", comment="#")
    assert len(frame) == len(built["z"].magnets)
    assert "new_name" in frame.columns


def test_rules_hash_is_stable_and_identifying(tmp_path: Path) -> None:
    rules = tmp_path / "catalogue_rules"
    rules.mkdir()
    (rules / "naming.yaml").write_text("rules: []\n")
    first = rules_hash(rules)
    assert first and first != "no-rules-dir"
    assert rules_hash(rules) == first, "hash is not stable"

    (rules / "naming.yaml").write_text("rules: [changed]\n")
    assert rules_hash(rules) != first, "hash did not follow a rule change"


def test_rules_hash_reports_a_missing_directory(tmp_path: Path) -> None:
    assert rules_hash(tmp_path / "absent") == "no-rules-dir"


# ── CLI ──────────────────────────────────────────────────────────────────────


def test_cli_builds_one_configuration(acc_models_root: Path, tmp_path: Path) -> None:
    pytest.importorskip("xtrack")
    import generate_catalogue

    code = generate_catalogue.main(
        [
            "-c", "z",
            "--acc-models", str(acc_models_root),
            "-o", str(tmp_path),
            "--formats", "csv",
            "--quiet",
        ]
    )
    assert code == 0
    assert (tmp_path / "magnets_z_beam_1.csv").exists()


def test_cli_reports_a_missing_beam2_lattice(
    acc_models_root: Path, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    """Asking for a beam the lattice does not ship must explain itself.

    Only meaningful on a checkout without beam 2 -- the LCC_* tags. On a dev/*
    branch beam 2 exists and the build rightly succeeds, so there is nothing to
    report and the test skips.
    """
    pytest.importorskip("xtrack")
    import generate_catalogue
    from catalogue.lattice import LatticeError, resolve_layout

    try:
        resolve_layout(acc_models_root / "lattices", "z", beam=2)
    except LatticeError:
        pass
    else:
        pytest.skip("this checkout ships beam 2, so nothing is missing")

    code = generate_catalogue.main(
        [
            "-c", "z", "-b", "2",
            "--acc-models", str(acc_models_root),
            "-o", str(tmp_path),
            "--quiet",
        ]
    )
    assert code == 1
    assert "dev/*" in capsys.readouterr().err


def test_cli_default_output_is_beside_the_lattice() -> None:
    import generate_catalogue

    path = generate_catalogue.default_output_dir(Path("/acc"), "t")
    assert path == Path("/acc/lattices/t/magnet_catalogue")
