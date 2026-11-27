"""Compare the new names between two energy configurations.

Lives in the test suite, not in ``catalogue/``, because nothing in a built
catalogue uses it: no table, name, circuit or field depends on it, and the
validation report of a single build cannot run it. It was briefly a rule plus a
report section that only ever printed a placeholder.

Magnets are matched **by position**, never by lattice name: ``mbd.N`` is a
running index over the ring, so two configurations disagree about which physical
magnet a given name refers to, and comparing by name invents thousands of false
differences.

Which regions may legitimately differ is a property of a particular lattice —
on LCC_107 the RF straight's sector — so it is passed in by the test that knows,
rather than being declared as a rule. If a cross-configuration check is ever
wanted in the product, it should be designed for that rather than grown from
here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence


# ── Cross-configuration comparison ──────────────────────────────────────────


@dataclass(frozen=True)
class NameDifference:
    """One magnet whose new name differs between two configurations."""

    region: str
    family: str
    ordinal: int
    configuration_a: str
    configuration_b: str
    name_a: str
    name_b: str
    new_name_a: str
    new_name_b: str

    @property
    def allowed(self) -> bool:
        """Set by :func:`compare_configurations` from ``allowed_regions``."""
        return self._allowed  # type: ignore[attr-defined]


def position_keys(magnets: Sequence[dict]) -> dict[tuple[str, str, int], dict]:
    """Key every magnet by position, not by its lattice name.

    The key is ``(region, family, ordinal within that region and family)``, with
    the ordinal taken in increasing s. Old names cannot be used: ``mbd.N`` is a
    running index over the whole ring, so Z and T disagree about which physical
    magnet ``mbd.4982`` is, and comparing by it invents thousands of
    false differences.
    """
    ordered = sorted(magnets, key=lambda row: row["s"])
    counters: dict[tuple[str, str], int] = {}
    keyed: dict[tuple[str, str, int], dict] = {}
    for row in ordered:
        group = (str(row["region"]), str(row["family"]))
        ordinal = counters.get(group, 0)
        counters[group] = ordinal + 1
        keyed[(group[0], group[1], ordinal)] = row
    return keyed


def compare_configurations(
    catalogues: dict[str, Any],
    *,
    allowed_regions: Sequence[str] | None = None,
) -> tuple[list[NameDifference], list[tuple[str, str, int, str]]]:
    """Compare new names between configurations by position.

    Returns ``(differences, unmatched)``. A difference is a magnet present in
    both configurations at the same position whose new name disagrees;
    ``unmatched`` lists positions present in one configuration only.

    ``allowed_regions`` defaults to ``cross_configuration.regions_allowed_to_
    differ`` in ``topology.yaml`` — the regions whose layout differs by design,
    which is sector 6 because the RF straight differs between Z and W/H/T.
    Differences there are expected; differences elsewhere are a defect.
    """
    allowed = set(allowed_regions or ())

    keyed = {
        configuration: position_keys(catalogue.magnets.to_dict("records"))
        for configuration, catalogue in catalogues.items()
    }
    configurations = sorted(keyed)
    if len(configurations) < 2:
        return [], []

    reference_configuration = configurations[0]
    reference = keyed[reference_configuration]

    differences: list[NameDifference] = []
    unmatched: list[tuple[str, str, int, str]] = []

    for other_configuration in configurations[1:]:
        other = keyed[other_configuration]
        for key in sorted(set(reference) | set(other)):
            region, family, ordinal = key
            if key not in reference:
                unmatched.append((region, family, ordinal, other_configuration))
                continue
            if key not in other:
                unmatched.append((region, family, ordinal, reference_configuration))
                continue
            row_a, row_b = reference[key], other[key]
            if row_a["new_name"] == row_b["new_name"]:
                continue
            difference = NameDifference(
                region=region,
                family=family,
                ordinal=ordinal,
                configuration_a=reference_configuration,
                configuration_b=other_configuration,
                name_a=row_a["name"],
                name_b=row_b["name"],
                new_name_a=row_a["new_name"],
                new_name_b=row_b["new_name"],
            )
            object.__setattr__(difference, "_allowed", region in allowed)
            differences.append(difference)

    return differences, unmatched
