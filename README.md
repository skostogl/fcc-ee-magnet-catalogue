# FCC-ee magnet catalogue (v2)

A generator that builds the FCC-ee magnet, circuit, corrector/BPM and multipole
catalogues from the Xsuite lattice models in
[`acc-models-fcc-ee`](https://gitlab.cern.ch/acc-models/fcc/acc-models-fcc-ee).

The catalogue describes **hardware** — one row per physical magnet — not one beam's
optics.

> ### Which lattice layout this branch reads
>
> This branch exists for the lattice layout introduced in **`LCC_108.4.0`**: one
> `fccee.json` at the top of the checkout holding **every energy and both beams**
> as the lines `z_p`, `z_e`, `t_p`, `t_e`, with the strengths in separate
> `strengths/optics_<e>.json` files loaded on top of it.
>
> It does **not** read the earlier layouts, which published one file per energy
> and beam (`fccee_z.json`, `fccee_z_beam_2_electrons.json`). Those are on the
> `catalogue-v2` branch, together with the `LCC_107` rule set and workbooks.
>
> The split is a branch rather than a switch because the element names changed
> with the packaging: every element is now suffixed with its beam
> (`qd0ar.0.p`), and the two conventions cannot both be true of one name. Only
> the rules and catalogues for lattices this branch can load are shipped here.
> See [docs/new-lattice-version.md](docs/new-lattice-version.md) for what the
> port involved and what to do when the layout changes again.

Five properties it is built to have:

1. **Code and data are separate.** No FCC family name, prefix, marker name or IP name
   appears in the code; all of it lives in versioned rule files under
   `catalogue_rules/`. A new lattice version or a new rule is a data change.
2. **Robust to new lattices.** Anything unrecognised is reported, never silently
   mislabelled.
3. **Easy to check.** Every build emits a coverage report and a validation report, and
   there is a test suite.
4. **Outputs are tables usable from code.** CSV and TFS are primary; Excel and text
   catalogues are views built from them.
5. **Follows the acc-models conventions**, so it can eventually live there.

## Generating a catalogue

```bash
# every configuration the checkout ships, beam 1, CSV + TFS tables
python generate_catalogue.py --acc-models ../acc-models-fcc-ee

# one energy, with the Excel workbook and the text catalogue as well
python generate_catalogue.py --acc-models ../acc-models-fcc-ee -c z --views xlsx txt

# beam 2, which needs a lattice that ships a beam-2 line
python generate_catalogue.py --acc-models ../acc-models-fcc-ee -c z -b 2

# somewhere other than the default, and stop on any gap
python generate_catalogue.py --acc-models ../acc-models-fcc-ee -c t -o out_t --strict
```

One invocation builds **one beam**; without `-c` it builds every configuration
the checkout contains. Output goes to
`<acc-models>/magnet_catalogue/<configuration>` unless `-o` says
otherwise.

The rule set is chosen from the lattice's own `VERSION` file — `LCC_108.4.0`
and `dev/LCC_108.3.0` both use `catalogue_rules/LCC_108`. A lattice with no
matching rule set is **refused**, listing what is available: the catalogue will
not build one model with another model's rules. Override with `--rules` only if
you mean to.

Each run writes, per configuration and beam:

| File | |
|---|---|
| `magnets_<c>_beam_<b>.csv` / `.tfs` | one row per magnet — the main table |
| `devices_<c>_beam_<b>.csv` / `.tfs` | correctors and BPMs |
| `multipoles_<c>_beam_<b>.csv` / `.tfs` | octupoles and decapoles |
| `circuits_<c>_beam_<b>.csv` / `.tfs` | one row per circuit |
| `validation_<c>_beam_<b>.txt` / `.html` | **read this first** |
| `FCC_Magnet_Report_<c>_beam_<b>.xlsx` | the 14-sheet workbook, with `--views xlsx` |
| `Magnet_catalogue_<c>_beam_<b>.txt` | the text catalogue, with `--views txt` |

A full run of one energy and one beam takes about a minute.

## Known gaps

Things the catalogue reports rather than resolves. All are visible in the
validation report written beside every build.

- **Magnets with no type code** come out `NOT YET DEFINED`. Codes are owned by
  the naming-scheme owner and the catalogue will not invent one: a wrong code
  is far more expensive than a blank. The validation report names every
  affected family, with counts and regions.
- **The dipoles beside the RF straight** are flagged as *possible* separation
  dipoles, selected by position. Whether they are septa is not settled.
- **A trim is a note in the `comment` column**, not a column of its own.
- **Beam-2 columns are filled by geometric match** when a beam-2 lattice is
  present, and left blank otherwise. Deriving them by rule for magnets with no
  counterpart is not written.
- **Two temporary workarounds are active**; see the end of
  [catalogue_rules/README.md](catalogue_rules/README.md).

## Layout

```text
catalogue/            code only, no FCC names
  lattice.py          load the line; never modify it
  topology.py         regions from the markers
  naming.py           cell numbering, type codes, descriptions
  strengths.py        fields, gradients, thin multipoles
  devices.py          correctors and BPMs
  circuits.py         circuit membership, trims, separation dipoles
  rules.py            the only reader of catalogue_rules/
  validate.py         coverage and validation reports
  export.py           CSV and TFS tables
  build.py            build(configuration, beam) -- the single entry point
catalogue_rules/      data only, versioned with the lattice
  README.md           how the rules are read, and the release checklist
  CHANGELOG.md        every rule change and its effect on the output
tools/                summaries built from the output
  circuits_workbook.py  circuit counts per arc, DS and insertion
  strength_ranges.py    field and gradient ranges over z and t, per beam
generate_catalogue.py thin CLI: -c/--configuration z|w|h|t, --beam 1|2, --strict
docs/
  DECISIONS.md                         why it behaves as it does; what changed
                                       from the old tables
  new-lattice-version.md               bringing up a new acc-models version
  acc-models-001b-marker-proposal.md   proposed marker move, for acc-models
tests/
  workbook_layout.json  the agreed sheet layout, asserted by the view tests
MAINTAINERS           who owns the rules
```

## Output

One directory per configuration, `magnet_catalogue/<c>/` by default:

```text
magnets_<c>_beam_<b>.csv      one row per physical magnet
devices_<c>_beam_<b>.csv      correctors and BPMs
multipoles_<c>_beam_<b>.csv   thin octupoles and decapoles
circuits_<c>_beam_<b>.csv     one row per circuit
validation_<c>_beam_<b>.txt   the validation report
validation_<c>_beam_<b>.html  the same, as a page
```

Each table is also written as `.tfs`. Every output records the lattice version,
configuration, beam and the `rules_hash` of `catalogue_rules/`, so a published
table can be traced to a reviewed commit.

`--views xlsx txt` additionally writes the human-readable views:

```text
FCC_Magnet_Report_<c>_beam_<b>.xlsx   workbook, one sheet per view
Magnet_catalogue_<c>_beam_<b>.txt     text catalogue, region by region
```

These are **views over the tables**: `catalogue/views.py` selects, renames,
groups and writes, and computes no physics — a test enforces that by rejecting
any arithmetic conversion in the module, and another checks that every number in
the workbook equals the one in the table. Consumers should read the CSV or TFS
tables; the workbook is for people. `examples/` shows the intended pattern.

## Lattice

Point the generator at a checkout of `acc-models-fcc-ee`. It is **not** vendored here.

```bash
git clone ssh://git@gitlab.cern.ch:7999/acc-models/fcc/acc-models-fcc-ee.git
git -C acc-models-fcc-ee checkout LCC_108.4.0
```

The lattice is a single file at the top of the checkout:

- `fccee.json` holds every energy and both beams, as the lines `z_p`, `z_e`,
  `t_p`, `t_e` — positrons are beam 1, electrons beam 2.
- `strengths/optics_<e>.json` holds that energy's strengths and is loaded onto
  the line. Without it the geometry still loads and every gradient reads zero,
  so the catalogue refuses such a line rather than publishing it.
- Element names carry the beam, e.g. `qd0ar.0.p`.

Which energies are available is read from the strengths files present.

The lattice version string is read from `VERSION`.

## Environment

```bash
python -m venv <path>
<path>/bin/pip install "xtrack>=0.119" xsuite numpy pandas scipy pyyaml openpyxl \
    matplotlib "pytest<8.4" pytest-mock
```

Python 3.13 and xtrack 0.119 or newer. The version matters: `RBend` needs
`length_straight`, which earlier releases do not have.

## Tests

```bash
pytest                 # everything, about five minutes
pytest -m fast         # no lattice needed, about two seconds
```

Nothing is pinned to a lattice version, so a failure is a real problem rather
than a number that needs re-measuring. What each group checks:
[docs/TESTS.md](docs/TESTS.md).

Point the tests at another checkout with `--acc-models=<path>` or
`ACC_MODELS_FCC_EE`.
