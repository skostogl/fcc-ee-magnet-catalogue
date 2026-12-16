"""Tests for ``catalogue.rules`` and for decision D1 itself.

Covers T3c (every YAML file parses and has the required keys) and adds a test
that enforces the first design goal directly: **no FCC-specific name may appear
in the code**. That goal is the whole point of the rewrite, so it is checked
mechanically rather than by review.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from catalogue import rules

PACKAGE = Path(__file__).resolve().parents[1] / "catalogue"
RULES_ROOT = Path(__file__).resolve().parents[1] / "catalogue_rules"
#: A rule SET, not the root: the root holds one directory per lattice version
#: plus the shared invariants. Taken from whichever sets ship rather than named,
#: so removing or adding a model does not need these tests edited.
RULES_DIR = RULES_ROOT / rules.available_rule_sets(RULES_ROOT)[0]


# ── T3c: the rule files load ─────────────────────────────────────────────────


def test_every_rule_file_parses_and_has_its_keys() -> None:
    """Each file loads and carries the keys the code reads.

    Values are checked for shape, not for a particular number: how many cells
    either side of the RF straight hold septa candidates is a property of the
    lattice -- 3 on LCC_107, 5 on LCC_108 -- and pinning it here would fail
    every time a model changed it, saying nothing about whether the rules load.
    """
    loaded = rules.load(RULES_DIR)
    assert loaded.machine["reference_radius"] == pytest.approx(0.035)
    assert len(loaded.topology["ip_sector"]) == 8
    assert loaded.naming["undefined_type"] == "NOT YET DEFINED"
    assert loaded.descriptions, "no description rules"
    cells_each_side = loaded.circuits["rf_septa"]["cells_each_side"]
    assert isinstance(cells_each_side, int) and cells_each_side > 0, cells_each_side
    assert set(loaded.devices["excluded_quad_prefixes"]) == {
        "BPM",
        "Horizontal Corrector",
        "Vertical Corrector",
    }


def test_a_rule_set_holds_rules_only() -> None:
    """No file of per-version expected numbers.

    expected.yaml was deleted: it was a hand-maintained list of counts that a
    new lattice version would have had to re-measure before the suite said
    anything useful, and most of its keys were read by nothing. What survived
    is in two places — the one real decision in it (which regions may differ
    between energies) became a topology rule, and the version its measured
    assertions were counted on became PINNED_LATTICE_VERSION in
    tests/conftest.py, next to the numbers themselves.
    """
    assert not (RULES_DIR / "expected.yaml").exists()
    assert "expected.yaml" not in rules.SCHEMA
    assert not hasattr(rules.load(RULES_DIR), "expected")
    # topology.yaml holds only what the build reads: marker patterns, the
    # IP -> sector map, the straddle types and the two switches.
    assert set(rules.load(RULES_DIR).topology) <= {
        "marker_patterns", "ip_sector", "straight_markers", "straddle_types",
        "extend_ds_to_whole_cell", "assign_regions_by_order",
    }


def test_exceptions_yaml_is_empty_by_design() -> None:
    """Every behaviour should be expressible as a rule (D21)."""
    assert rules.load(RULES_DIR).exceptions == []


def test_missing_directory_raises() -> None:
    with pytest.raises(rules.RulesError, match="rule directory not found"):
        rules.load(Path("/nonexistent/catalogue_rules"))


def _write_minimal_rules(directory: Path) -> None:
    """A complete, valid rule set, so a test can break one thing at a time."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "machine.yaml").write_text(
        "reference_radius: 0.035\n"
        "survey: {theta0: 0.015, origin: ipa}\n"
        "magnet_types: [Quadrupole]\n"
        "multipole_zero: 1.0e-15\n"
        "tolerances: {legacy_region_eps: 1.0e-9, segment_s: 1.0e-6,"
        " same_girder_max_distance: 3.0}\n"
        "margins: {region_boundary: 0.1, max_allowed: 0.15}\n"
        "trim: {relative_tolerance: 0.001, reference_family: MBD}\n"
    )
    (directory / "topology.yaml").write_text(
        "marker_patterns: {a_b: INS}\n"
        "ip_sector: {ipa: 1}\n"
        "straight_markers: {start: a_b, end: c_d}\n"
        "straddle_types: [Quadrupole]\n"
    )
    (directory / "naming.yaml").write_text(
        "cells: {insertion_first: 1, ds_offset: 100, arc_offset: 200}\n"
        "cell_numbering_types: [Quadrupole]\n"
        "device_prefixes_to_skip: [x_]\n"
        "arc_split_quad_polarity: qf\n"
        "undefined_type: NOT YET DEFINED\n"
        "dipoles: {prefixes: [dd], default_letter: A, letter_choices: abc, type: MB}\n"
        "crab_sextupoles: {prefixes: [cc], type: MSC, letters: {0: A}}\n"
        "quadrupole_types: [{prefix: qlong, type: T1}, {prefix: q, type: T2}]\n"
        "sextupole_types: [{prefix: s, type: S1}]\n"
        "insertion_dipole_types: [{prefix: b, type: B1}]\n"
    )
    (directory / "descriptions.yaml").write_text(
        "rules:\n"
        "  - {element_type: RBend, match: '^X', text: an X}\n"
    )
    (directory / "circuits.yaml").write_text(
        "main_circuits:\n"
        "  - {id: dipole, element_type: RBend, family_prefix: MBD,\n"
        "     regions: [ARC], group_by: [arc], name: 'C_{arc}'}\n"
        "rf_septa: {straight: ipx, cells_each_side: 3, comment: note}\n"
        "standalone_prefix: 'STANDALONE::'\n"
    )
    (directory / "devices.yaml").write_text(
        "prefixes: {d_: {type: Detector, code: DET}}\n"
        "same_girder_max_distance: 3.0\n"
        "excluded_quad_prefixes: {Detector: [qq]}\n"
    )


def test_minimal_rule_set_loads(tmp_path: Path) -> None:
    rules.clear_cache()
    _write_minimal_rules(tmp_path / "r")
    loaded = rules.load(tmp_path / "r")
    assert loaded.naming["undefined_type"] == "NOT YET DEFINED"
    rules.clear_cache()


def test_missing_required_key_raises(tmp_path: Path) -> None:
    rules.clear_cache()
    directory = tmp_path / "r"
    _write_minimal_rules(directory)
    (directory / "machine.yaml").write_text("reference_radius: 0.035\n")
    with pytest.raises(rules.RulesError, match="missing required keys"):
        rules.load(directory)
    rules.clear_cache()


def test_shadowed_prefix_order_raises(tmp_path: Path) -> None:
    """The ordering carries the semantics, so a shadowing order is an error.

    ``q`` before ``qlong`` would make ``qlong`` unreachable under
    first-match-wins, silently renaming a whole family.
    """
    rules.clear_cache()
    directory = tmp_path / "r"
    _write_minimal_rules(directory)
    (directory / "naming.yaml").write_text(
        (directory / "naming.yaml").read_text().replace(
            "quadrupole_types: [{prefix: qlong, type: T1}, {prefix: q, type: T2}]",
            "quadrupole_types: [{prefix: q, type: T2}, {prefix: qlong, type: T1}]",
        )
    )
    with pytest.raises(rules.RulesError, match="can never match"):
        rules.load(directory)
    rules.clear_cache()


def test_duplicate_prefix_raises(tmp_path: Path) -> None:
    rules.clear_cache()
    directory = tmp_path / "r"
    _write_minimal_rules(directory)
    (directory / "naming.yaml").write_text(
        (directory / "naming.yaml").read_text().replace(
            "sextupole_types: [{prefix: s, type: S1}]",
            "sextupole_types: [{prefix: s, type: S1}, {prefix: s, type: S2}]",
        )
    )
    with pytest.raises(rules.RulesError, match="twice"):
        rules.load(directory)
    rules.clear_cache()


def test_invalid_regex_raises(tmp_path: Path) -> None:
    rules.clear_cache()
    directory = tmp_path / "r"
    _write_minimal_rules(directory)
    (directory / "descriptions.yaml").write_text(
        "rules:\n  - {element_type: RBend, match: '^(unclosed', text: bad}\n"
    )
    with pytest.raises(rules.RulesError, match="invalid regex"):
        rules.load(directory)
    rules.clear_cache()


def test_malformed_yaml_raises(tmp_path: Path) -> None:
    rules.clear_cache()
    directory = tmp_path / "r"
    _write_minimal_rules(directory)
    (directory / "circuits.yaml").write_text("main_dipole: [:\n")
    with pytest.raises(rules.RulesError, match="not valid YAML"):
        rules.load(directory)
    rules.clear_cache()


def test_description_rule_missing_a_key_raises(tmp_path: Path) -> None:
    rules.clear_cache()
    directory = tmp_path / "r"
    _write_minimal_rules(directory)
    (directory / "descriptions.yaml").write_text(
        "rules:\n  - {element_type: RBend, text: no match key}\n"
    )
    with pytest.raises(rules.RulesError, match="missing 'match'"):
        rules.load(directory)
    rules.clear_cache()


# ── D1: no FCC-specific name in the code ─────────────────────────────────────

#: Tokens that identify the FCC-ee machine rather than an accelerator concept.
#: A hit inside executable code means a rule leaked back into the logic.
#:
#: Checked case-insensitively, so they must not appear as a substring of an
#: unrelated word. ``MBE`` would otherwise match "numbered" and "n_members".
FCC_TOKENS_ANY_CASE = (
    # IP and straight names
    "ipa", "ipb", "ipd", "ipf", "ipg", "iph", "ipj", "ipl",
    # magnet families and prefixes
    "qd1a", "qd1am", "qf2a", "qf3a", "qd18f", "qd8m", "qf5f", "qd0a",
    "mbd", "sf1a", "sd1a", "sf2a", "sd2a", "scrab", "vsei", "oct0", "decf",
    # marker names
    "end_ds_start", "end_straight_start", "end_arc_start",
    # device prefixes
    "hcor_", "vcor_", "bpm_",
)

#: Type codes, checked case-SENSITIVELY for the same reason: their letters are
#: common in ordinary identifiers.
FCC_TOKENS_EXACT_CASE = (
    "MQD", "MQF", "MQFB", "MQM", "MQXF", "MBX", "MSF", "MSD", "MSC", "MSX", "MBS", "MBI",
    "MQA", "MQB", "MSA", "MSB", "MCOX", "MCD", "MCBH", "MCBV", "MBD", "MBIA", "MBIB",
)

#: Modules exempt, with the reason. ``rules.py`` names the files it loads.
EXEMPT = {"rules.py"}


def _code_strings(path: Path) -> list[tuple[int, str]]:
    """String literals in executable code, excluding docstrings.

    Comments are not in the AST at all, so explanatory prose naming a family is
    allowed — what must not happen is a family name *acting* as data.
    """
    tree = ast.parse(path.read_text())

    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(
            node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
        ):
            body = getattr(node, "body", [])
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                docstrings.add(id(body[0].value))

    found = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in docstrings
        ):
            found.append((node.lineno, node.value))
    return found


def test_no_fcc_name_appears_in_the_code() -> None:
    """Design goal 1, enforced: code holds no FCC-specific knowledge (D1).

    A new lattice version or a new rule must be handled by editing a file in
    catalogue_rules/, never by touching the code. If this fails, something that
    belongs in a rule file has been written into the logic.
    """
    offences = []
    for path in sorted(PACKAGE.glob("*.py")):
        if path.name in EXEMPT:
            continue
        for lineno, value in _code_strings(path):
            # A literal containing whitespace is a human-readable message, not
            # data. Rule content -- a prefix, a marker name, a family -- never
            # contains a space, so this separates prose from leaked data and
            # lets an error message name the thing it is complaining about.
            if any(character.isspace() for character in value):
                continue
            lowered = value.lower()
            for token in FCC_TOKENS_ANY_CASE:
                if token in lowered:
                    offences.append(f"{path.name}:{lineno} {token!r} in {value!r}")
            for token in FCC_TOKENS_EXACT_CASE:
                if token in value:
                    offences.append(f"{path.name}:{lineno} {token!r} in {value!r}")

    assert not offences, (
        "FCC-specific names found in executable code; they belong in "
        "catalogue_rules/*.yaml (D1):\n  " + "\n  ".join(offences)
    )


def test_the_d1_check_can_actually_fail(tmp_path: Path) -> None:
    """A guard that cannot fail is not a guard."""
    offender = tmp_path / "leaky.py"
    offender.write_text('"""Docstring mentioning qd1a is fine."""\nX = "qd1a"\n')
    strings = [value for _, value in _code_strings(offender)]
    assert "qd1a" in strings, "the scanner missed a string literal"
    assert not any("Docstring" in s for s in strings), "docstring not excluded"


# ── One rule set per lattice version ─────────────────────────────────────────


def test_rule_set_name_drops_the_patch_level_and_branch() -> None:
    """Every revision of a lattice model shares one rule set."""
    assert rules.rule_set_name("LCC_107.0.3") == "LCC_107"
    assert rules.rule_set_name("LCC_107.0.0") == "LCC_107"
    assert rules.rule_set_name("dev/LCC_107.0.2") == "LCC_107"
    # A model whose families change gets its own set.
    assert rules.rule_set_name("LCC_108.1.0") == "LCC_108"


def test_a_lattice_without_a_rule_set_is_refused_not_substituted() -> None:
    """The important property: never silently use another version's rules.

    A catalogue built from the wrong rule set would look entirely plausible and
    be wrong, so this has to stop rather than fall back.
    """
    with pytest.raises(rules.RulesError) as error:
        rules.resolve_for_version("LCC_199.0.0", root=RULES_ROOT)
    message = str(error.value)
    assert "LCC_199" in message, message
    assert "will not substitute" in message, message
    # It tells you what you could have used.
    for name in rules.available_rule_sets(RULES_ROOT):
        assert name in message


def test_the_shipped_rule_sets_resolve() -> None:
    """Every rule set that ships must be reachable from a lattice version.

    Named after no particular model: which sets ship depends on which lattices
    this branch can load, and a set that resolves from nothing is dead weight
    that claims support it does not have.
    """
    available = rules.available_rule_sets(RULES_ROOT)
    assert available, "no rule set ships at all"
    for name in available:
        version = f"{name}.0.0"
        assert rules.resolve_for_version(version, root=RULES_ROOT).name == name
        assert (
            rules.resolve_for_version(f"dev/{version}", root=RULES_ROOT).name == name
        ), "a dev branch prefix must resolve to the same set"


def test_an_explicit_override_is_honoured_but_must_exist() -> None:
    assert rules.resolve_for_version(
        "anything", override=RULES_DIR, root=RULES_ROOT
    ) == RULES_DIR
    with pytest.raises(rules.RulesError, match="rule directory not found"):
        rules.resolve_for_version("anything", override=RULES_ROOT / "absent")


def test_invariants_are_shared_not_per_version() -> None:
    """One copy, so a new lattice cannot be checked against relaxed expectations.

    If the invariants were duplicated into each rule set, someone adding a
    version could quietly weaken them and the build would still look validated.
    """
    assert (RULES_ROOT / rules.INVARIANTS_FILE).exists()
    for name in rules.available_rule_sets(RULES_ROOT):
        assert not (RULES_ROOT / name / rules.INVARIANTS_FILE).exists(), (
            f"{name} has its own copy of the invariants; there must be one"
        )


def test_every_shipped_rule_set_loads() -> None:
    """Every rule set in the repository must load cleanly.

    Stronger than comparing file names, and it covers both directions: a
    missing required file, an unknown file the catalogue would not read, an
    unread key, a prefix list in the wrong order. The error names the file and
    says what to do, so a failure here is a to-do rather than a puzzle.
    """
    failures = {}
    for name in rules.available_rule_sets(RULES_ROOT):
        try:
            rules.load(RULES_ROOT / name)
        except rules.RulesError as error:
            failures[name] = str(error)
    assert not failures, "\n\n".join(f"{k}: {v}" for k, v in failures.items())


def test_a_rule_set_without_the_shared_invariants_is_refused(tmp_path) -> None:
    """A rule set copied out of catalogue_rules/ on its own is not usable.

    Without this, the invariants load as empty and the build fails much later,
    inside validation, with nothing pointing at the missing file.
    """
    orphan = tmp_path / "LCC_107"
    orphan.mkdir()
    for path in RULES_DIR.glob("*.yaml"):
        (orphan / path.name).write_text(path.read_text())

    with pytest.raises(rules.RulesError) as error:
        rules.resolve_for_version("LCC_107.0.3", override=orphan)
    assert rules.INVARIANTS_FILE in str(error.value)

    # With the invariants beside it, the same directory resolves.
    (tmp_path / rules.INVARIANTS_FILE).write_text(
        (RULES_ROOT / rules.INVARIANTS_FILE).read_text()
    )
    assert rules.resolve_for_version("LCC_107.0.3", override=orphan) == orphan


def test_no_rule_set_carries_an_expected_file() -> None:
    """expected.yaml is gone; a copied one must not creep back in.

    This is how it went wrong the first time: the LCC_108 set was created by
    copying LCC_107, and its expected.yaml arrived with every one of LCC_107's
    numbers intact — 11393 magnets, 840 dipoles per circuit, 2639 BPMs — and
    only the version string edited. Numbers like that are worse than none: they
    look reviewed and describe a different lattice.
    """
    strays = [
        name for name in rules.available_rule_sets(RULES_ROOT)
        if (RULES_ROOT / name / "expected.yaml").exists()
    ]
    assert not strays, (
        f"{strays} carry an expected.yaml. Counts are reported by the "
        f"validation report, not stored; delete the file."
    )


def test_a_version_string_with_a_branch_prefix_still_resolves() -> None:
    """The shapes a lattice VERSION actually takes.

    Parsing the string broke on 'dev_LCC_108.0.3', which split to
    'dev_LCC_108' and matched nothing, so the branch could not build its own
    catalogue. Matching against the sets that exist handles every shape.
    """
    shipped = RULES_DIR.name
    for version in (f"{shipped}.0.3", f"dev/{shipped}.0.2", f"{shipped}.0.0"):
        assert rules.resolve_for_version(version, root=RULES_ROOT).name == shipped
    # A longer name must not be claimed by a shorter one that prefixes it.
    with pytest.raises(rules.RulesError):
        rules.resolve_for_version(f"{shipped}0.0.1", root=RULES_ROOT)


# ── Family groups in descriptions.yaml ───────────────────────────────────────


def test_a_family_group_expands_to_an_alternation() -> None:
    """`{name}` becomes exactly what used to be written out by hand."""
    groups = {"quads": ["QF1", "QD2", "QF3"], "suffix": ["C", "D"]}
    assert rules.expand_groups("^{quads}.*{suffix}$", groups) == (
        "^(?:QF1|QD2|QF3).*(?:C|D)$"
    )
    # Nothing to expand is left alone.
    assert rules.expand_groups("^MBD(?=.*_RF)", groups) == "^MBD(?=.*_RF)"


def test_an_undeclared_family_group_is_refused() -> None:
    """A typo in a group name must not silently match nothing."""
    with pytest.raises(rules.RulesError) as error:
        rules.expand_groups("^{matching_quad_number}$", {"matching_quad_numbers": ["QF1"]})
    message = str(error.value)
    assert "matching_quad_number" in message
    assert "matching_quad_numbers" in message, "the message should list what exists"


def test_an_empty_family_group_is_refused() -> None:
    with pytest.raises(rules.RulesError, match="non-empty list"):
        rules.expand_groups("^{quads}$", {"quads": []})


def test_the_insertion_matching_rules_share_one_family_list() -> None:
    """The duplication that made this file hard to edit must not come back.

    Four rules carried the same 28-family, 129-character alternation, differing
    only in the suffix that says which insertion the magnet is in, so adding a
    quadrupole number meant four identical edits. They now reference a group.
    """
    import re as _re

    for name in rules.available_rule_sets(RULES_ROOT):
        text = (RULES_ROOT / name / "descriptions.yaml").read_text()
        import yaml

        payload = yaml.safe_load(text)
        matches = [r["match"] for r in payload["rules"]]
        # No raw alternation long enough to be a shared family list.
        long_alternations = [
            m for m in matches
            if any(len(a) > 60 for a in _re.findall(r"\(\?:[A-Z0-9|]+\)", m))
        ]
        assert not long_alternations, (
            f"{name}: {len(long_alternations)} rule(s) spell out a long family "
            f"list instead of referencing a group: {long_alternations[:1]}"
        )
        # And every group that is declared is actually used.
        declared = set(payload.get("groups") or {})
        used = {g for m in matches for g in _re.findall(r"\{([A-Za-z_]\w*)\}", m)}
        assert not (declared - used), f"{name}: unused groups {sorted(declared - used)}"
