#!/usr/bin/env python
"""Generate the FCC-ee magnet catalogue.

A thin CLI over :func:`catalogue.build.build`, following the acc-models
``generate_models`` conventions: ``-c/--configuration``, one configuration per
invocation, and tables written next to the lattice.

Examples
--------
Every configuration found in the checkout, beam 1::

    python generate_catalogue.py --acc-models ./acc-models-fcc-ee

One configuration, failing if anything is unnamed or unpowered::

    python generate_catalogue.py -c t --strict
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from catalogue import rules as rules_module
from catalogue.lattice import LatticeError, discover_configurations, read_version

DEFAULT_ACC_MODELS = Path("acc-models-fcc-ee")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "-c",
        "--configuration",
        help="configuration to build (z, w, h, t). Default: all available.",
    )
    parser.add_argument(
        "-b", "--beam", type=int, default=1, choices=(1, 2),
        help="beam to build (default: 1). Beam 2 needs a lattice that ships "
             "a beam-2 line.",
    )
    parser.add_argument(
        "--acc-models", type=Path, default=DEFAULT_ACC_MODELS,
        help=f"acc-models-fcc-ee checkout (default: {DEFAULT_ACC_MODELS})",
    )
    parser.add_argument(
        "-o", "--output", type=Path, default=None,
        help="output directory (default: <acc-models>/magnet_catalogue/<c>)",
    )
    parser.add_argument(
        "--rules", type=Path, default=None,
        help="rule set to use. Default: chosen from the lattice VERSION, e.g. "
             "catalogue_rules/LCC_107 for LCC_107.0.3. The catalogue refuses to "
             "substitute another version's rules.",
    )
    parser.add_argument(
        "--formats", nargs="+", default=["csv", "tfs"], choices=["csv", "tfs"],
        help="output formats (default: csv tfs)",
    )
    parser.add_argument(
        "--views", nargs="*", default=[], choices=["xlsx", "txt"],
        help="also write the human-readable views built from the tables. "
             "Default: none.",
    )
    parser.add_argument(
        "--strict", action="store_true",
        help="fail if any magnet is unnamed, undescribed or unpowered",
    )
    parser.add_argument(
        "-q", "--quiet", action="store_true", help="only report what was written"
    )
    return parser.parse_args(argv)


def default_output_dir(acc_models: Path, configuration: str) -> Path:
    """Per-configuration output directory.

    The lattice is a single file at the checkout root, so there is no
    per-energy directory to write beside any more.
    """
    return acc_models / "magnet_catalogue" / configuration


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    verbose = not args.quiet

    try:
        if args.configuration:
            configurations = [args.configuration]
        else:
            configurations = discover_configurations(args.acc_models)
            if verbose:
                print(
                    "building configurations: "
                    + ", ".join(c.upper() for c in configurations)
                )
    except LatticeError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    # The rule set is a process-wide choice that has to be made before the
    # stage modules are imported, because they read their rules at import time.
    # Until this release --rules only reached rules_hash(), so a build could be
    # stamped with one rule set while using another.
    try:
        version = read_version(args.acc_models)
        rules_dir = rules_module.resolve_for_version(version, override=args.rules)
    except (LatticeError, rules_module.RulesError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    rules_module.use(rules_dir)
    if verbose:
        print(f"lattice {version} -> rules {rules_dir.name}")

    from catalogue.build import StrictModeError, build, write

    failures = 0
    for configuration in configurations:
        if verbose:
            print(f"\n{'=' * 70}\n{configuration.upper()} beam {args.beam}\n{'=' * 70}")
        try:
            catalogue = build(
                args.acc_models,
                configuration,
                args.beam,
                strict=args.strict,
                verbose=verbose,
            )
        except (LatticeError, StrictModeError) as error:
            print(f"error: {configuration}: {error}", file=sys.stderr)
            failures += 1
            continue

        output_dir = args.output or default_output_dir(
            args.acc_models, configuration
        )
        write(
            catalogue,
            output_dir,
            rules_dir=rules_dir,
            formats=tuple(args.formats),
            views=tuple(args.views),
            verbose=verbose,
        )

        if verbose:
            coverage = catalogue.coverage
            print(f"  coverage: {coverage['n_magnets']} magnets")
            undefined = sum(
                entry["count"] for entry in coverage["undefined_families"].values()
            )
            print(
                f"    {undefined} with no type code in "
                f"{len(coverage['undefined_families'])} families"
            )
            undescribed = sum(
                entry["count"]
                for entry in coverage["undescribed_families"].values()
            )
            print(
                f"    {undescribed} with no description in "
                f"{len(coverage['undescribed_families'])} families"
            )
            sizes = coverage["main_dipole_circuit_sizes"]
            print(f"    dipole circuits: {sorted(sizes.values())}")
            print(
                f"    {len(coverage['septa'])} RF-adjacent separation dipoles, "
                f"{coverage['trims']} trims, "
                f"{len(coverage['straddlers'])} straddlers"
            )

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
