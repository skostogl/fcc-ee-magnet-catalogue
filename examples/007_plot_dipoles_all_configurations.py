"""Dipole length and field against position, for every configuration.

Replaces ``001_plot.py`` from the old repository. The difference that matters is
the input: the old script read ``Elements_Flat`` out of the Excel workbook, so a
plot depended on a formatting layer. This reads the **primary CSV table**, which
is what decision D2 asks consumers to do — the workbook is a view for people,
not an interface for code.

Usage::

    python examples/007_plot_dipoles_all_configurations.py --tables out
"""

from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402  (after the backend is fixed)


def read_magnets(tables: Path, configuration: str, beam: int) -> pd.DataFrame:
    """Read one magnets table. ``comment='#'`` skips the metadata header."""
    path = tables / f"magnets_{configuration}_beam_{beam}.csv"
    if not path.exists():
        raise SystemExit(
            f"no table at {path}. Generate it first:\n"
            f"  python generate_catalogue.py --acc-models acc-models-fcc-ee "
            f"-o {tables}"
        )
    return pd.read_csv(path, comment="#")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tables", type=Path, default=Path("out"))
    parser.add_argument("--beam", type=int, default=1)
    parser.add_argument(
        "--configurations", nargs="+", default=["z", "w", "h", "t"]
    )
    parser.add_argument("--out", type=Path, default=Path("plots"))
    args = parser.parse_args()

    figure, (top, bottom) = plt.subplots(
        2, 1, figsize=(15, 9), sharex=True, constrained_layout=True
    )

    for configuration in args.configurations:
        try:
            magnets = read_magnets(args.tables, configuration, args.beam)
        except SystemExit:
            print(f"  {configuration}: no table, skipped")
            continue

        dipoles = magnets[magnets["element_type"] == "RBend"]
        print(f"  {configuration.upper()}: {len(dipoles)} dipoles")
        label = configuration.upper()
        top.plot(dipoles["s"], dipoles["length"], ".", markersize=2, label=label)
        bottom.plot(
            dipoles["s"], dipoles["bfield"] * 1e3, ".", markersize=2, label=label
        )

    top.set_ylabel("length [m]")
    bottom.set_ylabel("B-field [mT]")
    bottom.set_xlabel("s [m]")
    for axis in (top, bottom):
        axis.grid(alpha=0.3)
        axis.legend(loc="upper right", ncol=4)
    top.set_title("FCC-ee dipoles, from the primary catalogue tables")

    args.out.mkdir(parents=True, exist_ok=True)
    target = args.out / "dipole_length_and_field_all_configurations.png"
    figure.savefig(target, dpi=130)
    print(f"wrote {target}")


if __name__ == "__main__":
    main()
