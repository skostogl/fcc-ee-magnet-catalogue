"""Load and validate the rule files.

All FCC-specific knowledge lives in ``catalogue_rules/<version>/*.yaml`` and
none of it in the code. This module is the only place that reads them.

Loading is strict about structure and silent about content: a missing key or a
malformed rule raises immediately, but an unfamiliar family name is never
invented or guessed — it ends up in the coverage report instead.

Rule files are cached per directory, so a build reads each file once and two
configurations in one process cannot disagree about the rules.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

#: Root holding one rule set per lattice version, plus the shared invariants.
RULES_ROOT = Path(__file__).resolve().parent.parent / "catalogue_rules"

#: Rule set used when nothing else is specified.

#: Environment variable naming the active rule set, so it can be chosen before
#: the stage modules are imported. They read their data at import time, so the
#: choice has to be made first -- see use().
RULES_ENV = "FCCEE_CATALOGUE_RULES"

#: Shared across every rule set: see the file's own comment.
INVARIANTS_FILE = "invariants.yaml"

_active: Path | None = None


def use(directory: Path | str) -> None:
    """Choose the active rule set. Must be called BEFORE importing the stages.

    The stage modules read their rules at import time, which is what makes them
    plain module constants rather than threaded parameters. The cost is that the
    rule set is a process-wide choice fixed early, so the CLI resolves it and
    calls this before importing catalogue.build.
    """
    global _active
    _active = Path(directory)


def active_directory() -> Path:
    """The rule set in force: an explicit use(), then the environment, then the
    only one there is.

    No version is named here. There used to be a fallback to a particular rule
    set, which meant importing the package silently bound it to that version
    whatever lattice you went on to load -- and it put a lattice version name
    in the code, which is the one thing the rules exist to avoid. The CLI never
    reached it, because it resolves the version and calls :func:`use` first; it
    only ever applied to library use and to tests, where a silent wrong default
    is hardest to notice.

    With a single rule set installed there is no ambiguity, so that one is
    used. With several, the caller has to say which.
    """
    import os

    if _active is not None:
        return _active
    from_env = os.environ.get(RULES_ENV)
    if from_env:
        return Path(from_env)

    available = available_rule_sets()
    if len(available) == 1:
        return RULES_ROOT / available[0]
    raise RulesError(
        f"no rule set selected and {len(available)} are installed "
        f"({available}). Call rules.use(<directory>), set "
        f"{RULES_ENV}, or let the CLI pick one from the lattice VERSION. "
        f"Importing the catalogue must not guess a lattice version."
    )


def rule_set_name(version: str) -> str:
    """Lattice version -> rule set folder. ``dev/LCC_107.0.2`` -> ``LCC_107``.

    The patch level is dropped and any branch prefix stripped, so every revision
    of a lattice model shares one rule set. A model whose families change --
    LCC_108 -- gets its own.
    """
    return str(version).split("/")[-1].rsplit(".", 2)[0]


def available_rule_sets(root: Path | str = RULES_ROOT) -> list[str]:
    root = Path(root)
    if not root.is_dir():
        return []
    return sorted(
        p.name for p in root.iterdir()
        if p.is_dir() and (p / "naming.yaml").exists()
    )


def _require_invariants(directory: Path) -> None:
    """A rule set is only usable together with the shared invariants.

    Checked here rather than in ``load()``, which stays tolerant so that a test
    can write a three-line rule directory to exercise the schema. The failure
    this prevents is a rule set copied somewhere else and passed with
    ``--rules``: the invariants would be silently empty and the build would die
    much later, inside validation, with no hint about the missing file.
    """
    path = directory.parent / INVARIANTS_FILE
    if not path.exists():
        raise RulesError(
            f"{directory} has no {INVARIANTS_FILE} beside it (looked for "
            f"{path}). A rule set is always used together with the shared "
            f"invariants, which hold what must be true of any FCC-ee lattice; "
            f"without them the checks that need no baseline cannot run. Copy "
            f"the whole catalogue_rules/ directory, not one rule set out of it."
        )


def resolve_for_version(
    version: str, *, override: Path | str | None = None,
    root: Path | str = RULES_ROOT,
) -> Path:
    """Rule set for a lattice version, or a clear refusal.

    Never falls back to another version's rules: a catalogue built from the
    wrong rule set would look plausible and be wrong, which is worse than not
    building at all.
    """
    if override is not None:
        directory = Path(override)
        if not directory.is_dir():
            raise RulesError(f"rule directory not found: {directory}")
        _require_invariants(directory)
        return directory

    import re

    root = Path(root)
    available = available_rule_sets(root)
    for name in sorted(available, key=len, reverse=True):
        if re.search(re.escape(name) + r"(?![0-9A-Za-z_])", str(version)):
            directory = root / name
            _require_invariants(directory)
            return directory

    raise RulesError(
        f"no rule set for lattice version {version!r}: none of "
        f"{available or 'none'} appears in it (looked under {root}). Create a "
        f"directory whose name appears in the version string -- "
        f"{rule_set_name(version)!r} would match -- by copying an existing set "
        f"and editing it, or pass --rules explicitly. The catalogue will not "
        f"substitute another version's rules."
    )


#: The complete shape of every rule file: which keys the code reads, and which
#: of those it cannot do without.
#:
#: Loading rejects ANY key not listed here. That is the point of the schema: a
#: rule file is only useful if the code acts on what it says, and three keys had
#: already accumulated that nothing read -- `focusing` in circuits.yaml,
#: `ordering` in descriptions.yaml, `rf_straight` in topology.yaml. Each looked
#: authoritative, each did nothing, and nothing complained. Adding a key now
#: fails at load with a message naming the file, so wiring it up is not
#: something anyone can forget.
#:
#: ``nested`` covers the structured blocks, where the same mistake is just as
#: easy: `focusing` lived inside a block, not at the top level.
SCHEMA: dict[str, dict[str, Any]] = {
    "machine.yaml": {
        "required": ("reference_radius", "survey", "tolerances", "trim"),
        "optional": ("magnet_types", "multipole_zero", "margins"),
        "nested": {
            "survey": ("theta0", "origin", "beam_2_mirrored"),
            "tolerances": (
                "legacy_region_eps", "segment_s", "same_girder_max_distance",
            ),
            "trim": ("relative_tolerance", "reference_family"),
            "margins": ("region_boundary", "max_allowed", "used_by_catalogue"),
        },
    },
    "topology.yaml": {
        "required": ("marker_patterns", "ip_sector", "straight_markers"),
        "optional": (
            "straddle_types", "extend_ds_to_whole_cell", "assign_regions_by_order",
        ),
        "nested": {"straight_markers": ("start", "end")},
    },
    "naming.yaml": {
        "required": (
            "cells", "quadrupole_types", "sextupole_types",
            "insertion_dipole_types", "undefined_type",
        ),
        "optional": (
            "cell_numbering_types", "device_prefixes_to_skip",
            "arc_split_quad_polarity", "dipoles", "crab_sextupoles",
            "name_qualifiers", "spacing_codes",
        ),
        "nested": {
            "cells": ("insertion_first", "ds_offset", "arc_offset"),
            "dipoles": (
                "prefixes", "default_letter", "letter_choices", "type",
                "lettered_types",
            ),
            "crab_sextupoles": ("prefixes", "type", "letters"),
        },
    },
    "descriptions.yaml": {
        "required": ("rules",),
        "optional": ("groups",),
        "nested": {},
    },
    "circuits.yaml": {
        "required": ("main_circuits", "rf_septa"),
        "optional": ("standalone_prefix", "additional_circuits"),
        "nested": {
            "rf_septa": ("straight", "cells_each_side", "comment"),
            # additional_circuits is a LIST, so its entries are checked in
            # circuits.py where the selectors are applied, not here.
        },
    },
    "devices.yaml": {
        "required": ("prefixes", "excluded_quad_prefixes"),
        "optional": ("same_girder_max_distance",),
        "nested": {},
    },
    "exceptions.yaml": {"required": (), "optional": ("exceptions",), "nested": {}},
}

#: Files that may be absent; an absent one means "nothing declared".
OPTIONAL_FILES = ("exceptions.yaml",)

#: Shape of the shared invariants. Checked exactly like a rule file, and for the
#: same reason: this file held five keys nothing read -- among them the
#: sextupole-circuit count, which is not even version-independent -- and they
#: looked like enforced contracts for as long as nobody grepped for them.
#:
#: Adding a key here means writing the check that reads it in
#: catalogue/validate.py. If a value cannot be checked without knowing which
#: lattice it is, it is not an invariant -- and there is no file of per-version
#: expected numbers to put it in either. Counts are reported by the validation
#: report as what the lattice contains, so that a new lattice version needs no
#: hand-maintained baseline.
INVARIANTS_SCHEMA: dict[str, Any] = {
    "required": ("topology", "magnets", "circuits"),
    "optional": (),
    "nested": {
        "topology": ("n_ips", "n_arcs", "markers_per_ip", "ip_order"),
        "magnets": (
            "total_bending_angle_over_2pi", "total_bending_angle_rtol",
        ),
        "circuits": ("main_dipole_circuits_per_arc", "equal_size_within_kind"),
    },
}


def _check_shape(
    filename: str, payload: dict[str, Any], shape: dict[str, Any] | None = None
) -> None:
    """Reject a key the code does not read, and require the ones it needs."""
    if shape is None:
        shape = SCHEMA.get(filename)
    if shape is None:
        return

    known = set(shape["required"]) | set(shape["optional"])
    missing = [key for key in shape["required"] if key not in payload]
    if missing:
        raise RulesError(f"{filename} is missing required keys: {missing}")

    unknown = sorted(set(payload) - known)
    if unknown:
        raise RulesError(
            f"{filename} declares {unknown}, which nothing in catalogue/ reads. "
            f"A rule file is only useful if the code acts on what it says, so "
            f"either wire the key up and add it to SCHEMA in catalogue/rules.py, "
            f"or remove it. Keys this file supports: {sorted(known)}"
        )

    for parent, allowed in shape["nested"].items():
        block = payload.get(parent)
        if not isinstance(block, dict):
            continue
        unknown = sorted(set(block) - set(allowed))
        if unknown:
            raise RulesError(
                f"{filename}: {parent} declares {unknown}, which nothing in "
                f"catalogue/ reads. Supported here: {sorted(allowed)}"
            )


class RulesError(RuntimeError):
    """Raised when a rule file is missing, unparsable, incomplete or unread."""


def _read_yaml(path: Path) -> dict[str, Any]:
    try:
        import yaml
    except ImportError as error:  # pragma: no cover
        raise RulesError(
            "pyyaml is required to read the rule files; install it with "
            "`pip install pyyaml`"
        ) from error

    try:
        with path.open() as handle:
            payload = yaml.safe_load(handle)
    except FileNotFoundError:
        raise RulesError(f"rule file not found: {path}") from None
    except yaml.YAMLError as error:
        raise RulesError(f"{path.name} is not valid YAML: {error}") from None

    if payload is None:
        return {}
    if not isinstance(payload, dict):
        raise RulesError(
            f"{path.name} must contain a mapping at the top level, "
            f"got {type(payload).__name__}"
        )
    return payload


@dataclass(frozen=True)
class DescriptionRule:
    """One ordered description rule."""

    element_type: str
    pattern: re.Pattern[str]
    text: str
    unreachable: bool = False


@dataclass
class Rules:
    """Every rule file, loaded and checked."""

    directory: Path
    machine: dict[str, Any]
    topology: dict[str, Any]
    naming: dict[str, Any]
    descriptions: list[DescriptionRule]
    circuits: dict[str, Any]
    devices: dict[str, Any]
    exceptions: list[dict[str, Any]]
    #: Shared across rule sets: what must hold for any FCC-ee lattice.
    invariants: dict[str, Any] = field(default_factory=dict)

    # ── convenience accessors used by the stage modules ──

    def main_circuit(self, identifier: str) -> dict[str, Any]:
        """The ``main_circuits`` entry with this ``id``, or an empty mapping."""
        for spec in self.circuits.get("main_circuits") or ():
            if str(spec.get("id")) == identifier:
                return spec
        return {}

    def prefix_map(self, key: str) -> dict[str, str]:
        """``quadrupole_types`` etc. as a prefix -> type-code mapping.

        The YAML list is ordered longest-prefix-first; callers that do a
        longest-prefix lookup get the same answer either way, and callers that
        walk the list in order get first-match-wins.
        """
        return {rule["prefix"]: rule["type"] for rule in self.naming[key]}

    def ordered_prefixes(self, key: str) -> list[tuple[str, str]]:
        return [(rule["prefix"], rule["type"]) for rule in self.naming[key]]


#: ``{name}`` in a description ``match``, replaced by the named family group.
_GROUP_REFERENCE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


def expand_groups(
    match: str, groups: dict[str, Any], path_name: str = "descriptions.yaml"
) -> str:
    """Replace ``{group_name}`` with the alternation of that group's families.

    A family list that several rules share was previously written out in each
    of them. The quadrupole matching rules carried the same 28-family, 129
    character alternation four times over, differing only in the suffix that
    says which insertion the magnet sits in — so adding one quadrupole number
    meant making the identical edit in four places, and the rules were the
    hardest thing in the rule set to read or change.

    ``{name}`` expands to ``(?:A|B|C)``, which is exactly what was written by
    hand before, so the compiled regex is unchanged.
    """

    def replace(reference: re.Match[str]) -> str:
        name = reference.group(1)
        if name not in groups:
            raise RulesError(
                f"{path_name} refers to family group {{{name}}}, which is not "
                f"declared under `groups`. Declared: {sorted(groups)}"
            )
        families = groups[name]
        if not isinstance(families, list) or not families:
            raise RulesError(
                f"{path_name}: group {name!r} must be a non-empty list of "
                f"family names, got {families!r}"
            )
        return "(?:" + "|".join(str(f) for f in families) + ")"

    return _GROUP_REFERENCE.sub(replace, match)


def _compile_descriptions(payload: dict[str, Any], path: Path) -> list[DescriptionRule]:
    rules = []
    groups = payload.get("groups") or {}
    for index, entry in enumerate(payload.get("rules", [])):
        for key in ("element_type", "match", "text"):
            if key not in entry:
                raise RulesError(
                    f"{path.name} rule {index} is missing {key!r}: {entry}"
                )
        expanded = expand_groups(entry["match"], groups, path.name)
        try:
            pattern = re.compile(expanded)
        except re.error as error:
            raise RulesError(
                f"{path.name} rule {index} has an invalid regex "
                f"{expanded!r}"
                + (f" (expanded from {entry['match']!r})"
                   if expanded != entry["match"] else "")
                + f": {error}"
            ) from None
        rules.append(
            DescriptionRule(
                element_type=entry["element_type"],
                pattern=pattern,
                text=entry["text"],
                unreachable=bool(entry.get("unreachable", False)),
            )
        )
    if not rules:
        raise RulesError(f"{path.name} declares no rules")
    return rules


def _reject_empty_list_entries(
    payloads: dict[str, dict[str, Any]], directory: Path
) -> None:
    """Refuse a list holding a null, which is what a bare ``-`` produces.

    Write ``[]`` for "nothing here". An empty list means the rule declares no
    entries; a list holding null means the rule declares one entry that is not
    a value, and every consumer then has to guess what was intended.
    """

    def walk(node: Any, path: str, filename: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                walk(value, f"{path}.{key}" if path else str(key), filename)
        elif isinstance(node, list):
            for index, item in enumerate(node):
                if item is None:
                    raise RulesError(
                        f"{filename}: {path}[{index}] is empty. A bare '-' in "
                        f"YAML is a list entry holding null, not an empty "
                        f"list; write '{path}: []' if there are no entries."
                    )
                walk(item, f"{path}[{index}]", filename)

    for filename, payload in payloads.items():
        walk(payload, "", filename)


def _validate_prefix_rules(payload: dict[str, Any], key: str, path: Path) -> None:
    entries = payload.get(key)
    if not isinstance(entries, list) or not entries:
        raise RulesError(f"{path.name}: {key} must be a non-empty list")

    seen: set[str] = set()
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict) or "prefix" not in entry or "type" not in entry:
            raise RulesError(
                f"{path.name}: {key}[{index}] must be a mapping with "
                f"'prefix' and 'type', got {entry!r}"
            )
        if entry["prefix"] in seen:
            raise RulesError(
                f"{path.name}: {key} lists the prefix {entry['prefix']!r} twice; "
                f"the second can never match"
            )
        seen.add(entry["prefix"])

    # The ordering carries the semantics: a shorter prefix must not precede a
    # longer one it would shadow under first-match-wins.
    for earlier in range(len(entries)):
        for later in range(earlier + 1, len(entries)):
            short, long = entries[earlier]["prefix"], entries[later]["prefix"]
            if long.startswith(short) and len(long) > len(short):
                raise RulesError(
                    f"{path.name}: {key} lists {short!r} before {long!r}, so "
                    f"{long!r} can never match under first-match-wins. Order "
                    f"the list longest-prefix-first."
                )


@lru_cache(maxsize=8)
def _load_cached(directory: Path) -> Rules:
    return _load(directory)


def load(directory: Path | str | None = None) -> Rules:
    """Load a rule set. ``None`` means the active one; see active_directory()."""
    return _load_cached(Path(directory) if directory is not None else active_directory())


def _load(directory: Path) -> Rules:
    """Load and validate one rule set, plus the shared invariants."""
    directory = Path(directory)
    if not directory.is_dir():
        raise RulesError(f"rule directory not found: {directory}")

    payloads: dict[str, dict[str, Any]] = {}
    for filename in SCHEMA:
        path = directory / filename
        if not path.exists() and filename in OPTIONAL_FILES:
            payloads[filename] = {}
            continue
        payload = _read_yaml(path)
        _check_shape(filename, payload)
        payloads[filename] = payload

    # void new file to be silently not used
    stray = sorted({p.name for p in directory.glob("*.yaml")} - set(SCHEMA))
    if stray:
        raise RulesError(
            f"{directory.name} contains {stray}, which the catalogue does not "
            f"read. Rule files are a fixed set: {sorted(SCHEMA)}. Either fold "
            f"the content into the file that owns it, or add the new file to "
            f"SCHEMA in catalogue/rules.py together with the code that reads "
            f"it. A rule file nothing reads does nothing and says nothing."
        )

    # A YAML list written as "- " should be flag to avoid errors
    _reject_empty_list_entries(payloads, directory)

    naming = payloads["naming.yaml"]
    for key in ("quadrupole_types", "sextupole_types", "insertion_dipole_types"):
        _validate_prefix_rules(naming, key, directory / "naming.yaml")

    descriptions_payload = payloads["descriptions.yaml"]

    # The invariants are shared, so they sit beside the rule sets rather than
    # inside one. Absent is allowed: a temporary rule directory written by a
    # test has no parent full of rule sets.
    invariants_path = directory.parent / INVARIANTS_FILE
    invariants: dict[str, Any] = {}
    if invariants_path.exists():
        invariants = _read_yaml(invariants_path)
        _check_shape(INVARIANTS_FILE, invariants, INVARIANTS_SCHEMA)

    return Rules(
        directory=directory,
        machine=payloads["machine.yaml"],
        topology=payloads["topology.yaml"],
        naming=naming,
        descriptions=_compile_descriptions(
            descriptions_payload, directory / "descriptions.yaml"
        ),
        circuits=payloads["circuits.yaml"],
        devices=payloads["devices.yaml"],
        exceptions=payloads["exceptions.yaml"].get("exceptions", []) or [],
        invariants=invariants,
    )


def clear_cache() -> None:
    """Forget loaded rules. For tests that write a temporary rule directory."""
    _load_cached.cache_clear()
