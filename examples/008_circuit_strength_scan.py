"""What a circuit does: members, spread, and the trims inside it.

An example of using the catalogue as data rather than as a document. Reads the
primary tables (D2) and answers the kind of question a powering study asks:

* how many magnets does each circuit hold, and what field do they share;
* which members differ from the circuit's nominal and therefore need a trim
  (D13);
* which dipoles are flagged as possible septa (D14).

Replaces nothing in the old repository — the old code could not answer this
without re-reading a 14-sheet workbook.

Usage::

    python examples/008_circuit_strength_scan.py --tables out -c z
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tables", type=Path, default=Path("out"))
    parser.add_argument("-c", "--configuration", default="z")
    parser.add_argument("--beam", type=int, default=1)
    args = parser.parse_args()

    stem = f"{args.configuration}_beam_{args.beam}"
    magnets_path = args.tables / f"magnets_{stem}.csv"
    circuits_path = args.tables / f"circuits_{stem}.csv"
    if not magnets_path.exists():
        raise SystemExit(
            f"no table at {magnets_path}. Generate it first:\n"
            f"  python generate_catalogue.py --acc-models acc-models-fcc-ee "
            f"-o {args.tables}"
        )

    magnets = pd.read_csv(magnets_path, comment="#")
    circuits = pd.read_csv(circuits_path, comment="#")

    print(f"=== {args.configuration.upper()} beam {args.beam} ===\n")

    arc_dipoles = circuits[
        (circuits["kind"] == "dipole")
        & circuits["circuit"].str.match(r"^CIRCUIT_ip[a-z]_ip[a-z]$")
    ]
    print("main dipole circuits")
    print(
        arc_dipoles[
            ["circuit", "n_members", "bfield_median", "angle_total"]
        ].to_string(index=False)
    )

    # D13: a member whose field differs from its circuit's nominal carries a
    # trim. The catalogue records that in the comment, so no recomputation.
    trims = magnets[
        magnets["comment"].astype(str).str.contains("dedicated trim", na=False)
    ]
    print(f"\nmembers carrying a trim (D13): {len(trims)}")
    if len(trims):
        print(
            trims.groupby(["circuit", "family"])
            .size()
            .rename("count")
            .to_string()
        )

    # D14: possible septa, selected by position so the set is energy-independent.
    septa = magnets[
        magnets["comment"].astype(str).str.contains("possibly septum", na=False)
    ]
    print(f"\nRF-adjacent dipoles flagged as possible septa (D14): {len(septa)}")
    if len(septa):
        print(sorted(septa["family"].unique()))

    # Spread within each main circuit, straight from the table.
    print("\nfield spread within each main dipole circuit")
    members = magnets[
        magnets["circuit"].isin(arc_dipoles["circuit"])
        & (magnets["element_type"] == "RBend")
    ]
    spread = members.groupby("circuit")["bfield"].agg(["count", "min", "max", "median"])
    spread["span_rel"] = (spread["max"] - spread["min"]) / spread["median"]
    print(spread.to_string())


if __name__ == "__main__":
    main()
