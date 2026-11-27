# How a catalogue is built

One command produces everything:

```bash
python generate_catalogue.py -c z --acc-models acc-models-fcc-ee -o out \
    --formats csv tfs --views xlsx txt
```

`generate_catalogue.py` is only argument parsing. The work is `build()` in
`build.py`, which runs the stages below in order, then `write()`, which turns
the result into files. Each stage is one module, does one thing, and hands a
plain table to the next.

```
                     catalogue_rules/*.yaml
                              │
                          rules.py ──────────── every stage reads its
                              │                 FCC-ee knowledge here
   acc-models lattice         │
          │                   ▼
   1  lattice.py      load the line, twiss, survey, Bρ        (never modifies it)
          │
   2  topology.py     markers → regions; straight centres; straddlers
          │
   3  naming.py       cell numbers, type codes, descriptions
          │
   4  strengths.py    k, fields, gradients, survey columns, thin multipoles
          │
   5  circuits.py     who is powered together; trim and septum notes
          │
   6  devices.py      correctors and BPMs → their quadrupole
          │
          ▼
       build.py       assembles 4 tables + a coverage summary
          │
          ├── validate.py          coverage and validation report (txt, html)
          ├── export.py            the primary tables (csv, tfs)
          └── views.py             the workbook and text catalogue
               └── workbook_columns.py   exact column specs per sheet
```

## The stages, in order

### 1. `lattice.py` — load, and never modify

Finds the lattice file for a configuration and beam, loads the line, and derives
the element table, the twiss solution, the survey and the magnetic rigidity Bρ.

It owns the rule that **the catalogue never modifies the line**. The old
generator inserted markers to mark the centre of each straight; where that
position fell inside a thick magnet, xtrack sliced the magnet and it dropped out
of the catalogue — which is how `qd18f.0` went missing. `assert_line_unchanged()`
compares the element names against a snapshot taken at load time and is called
after every stage that walks the line.

It also knows that the two acc-models layouts exist (`LCC_*` tags ship beam 1
only; `dev/*` branches ship a file per beam) and detects which one it is looking
at instead of assuming.

### 2. `topology.py` — where the regions are

Reads the 32 region markers and turns them into *boundaries*: insertions (INS),
dispersion suppressors (DS) and arcs (ARC), each labelled two ways — `DS_ipd_r`
for circuit work and `DS3R` for display. The old code had three separate
implementations of this; there is now one, so the labels cannot disagree.

Each element is assigned to the region of the last boundary **before it in the
line**, with no position comparison and therefore no tolerance. It also computes
the centre of each straight (as a number, never an inserted marker) and finds
magnets that straddle a centre, which have to be assigned to one side.

This module is also where the DS boundary is nudged by one quadrupole so a DS
begins and ends with a whole cell. That is a temporary workaround for marker
placement; the proper fix is proposed in
acc-models `001b_insert_markers.py`.

### 3. `naming.py` — the new names

Numbers the cells outward from each IP, with one offset per region so the region
is readable from the number: insertion from 1, DS from 100, arc from 200. Every
non-quadrupole magnet takes the cell of its adjoining quadrupole. A type code
comes from an ordered rule on the old name, giving e.g. `MQD.200R3` or
`MB.A100R1`.

A magnet that matches no rule is named `NOT YET DEFINED` and reported. Type
codes are owned by the naming-scheme owner, so the code never invents one.

The description rules live here too: an ordered list, first match wins, with
specific rules ahead of generic ones.

### 4. `strengths.py` — the numbers

Converts each magnet's lattice attributes into engineering quantities using Bρ:
angle, B field, gradient, field at the reference radius. Adds the survey
coordinates, and lists thin higher-order multipoles separately since those carry
integrated strengths on zero-length elements.

The one subtlety: a bend's dipole component is read from `h`, not `k0`. In these
lattices the reference trajectory carries the curvature and `k0` reports a
string, so reading it directly would zero the field of every main dipole.

### 5. `circuits.py` — what is powered together

Assigns each magnet to a circuit or leaves it standalone: one main dipole
circuit per arc, the arc quadrupole families split into halves, one sextupole
circuit per family per arc.

Membership is a **rule**, not a list of family names, because a dipole's optics
family changes with energy while the hardware does not. It also records the
notes that circuits imply: a trim where a member's field differs from its
circuit's nominal, and a flag on the dipoles next to the RF straight that may
become septa — selected by position, so the set is the same at every energy.

### 6. `devices.py` — correctors and BPMs

Attributes each device to the quadrupole named inside its own name
(`hcor_qd1a.0` → `qd1a.0`), never guessed from position, and gives it that
quadrupole's cell. Reports devices whose quadrupole is missing, and quadrupoles
missing a device — with the exclusions declared **per device kind**, since a
family may legitimately lack a corrector while still carrying a BPM.

## Then: assembling and writing

### `build.py` — the orchestrator

Runs the stages, attaches region, name, description, circuit and comment to each
magnet row, and produces four tables — `magnets`, `devices`, `multipoles`,
`circuits` — plus a coverage summary of what could not be named, described or
powered. `--strict` turns that incompleteness into an error.

It also computes the scalar machine parameters the workbook cover shows (Qx, Qy,
chromaticity, totals), so the presentation layer never has to read a twiss table.

### `rules.py` — the only reader of `catalogue_rules/`

Loads and validates the eight YAML files. Strict about structure — a missing
key, a duplicate prefix, a bad regex or a rule order that would shadow a longer
prefix all raise — and silent about content: an unfamiliar family is never
guessed, it goes to the coverage report.

No FCC-ee name appears anywhere else in this package, and a test walks the
syntax tree of every module to prove it.

### `validate.py` — the report

Produces the same seven sections with every build, as text and HTML: the magnet
either side of each region boundary, the counts and circuit structure, the family
table, octant symmetry, the cross-configuration comparison, devices, and open
items. A finding is `info`, `warn` (a known open item, with the decision and
question named) or `fail` (something that should not be true).

### `export.py` — the primary tables

Writes CSV and TFS, each carrying scalar metadata: table, lattice version,
configuration, beam, timestamp, and the git hash of `catalogue_rules/`. That
last one is what lets a published table be traced back to a reviewed commit.

**These are the outputs other code should read.**

### `views.py` and `workbook_columns.py` — the workbook and text catalogue

`views.py` writes the 14-sheet Excel workbook and the text catalogue. It
selects, renames, groups, colours and formats — and computes no physics; a test
rejects any arithmetic conversion in the module, and another checks every number
in the workbook equals the one in the table.

`workbook_columns.py` holds the exact columns of every sheet, in the old
catalogue's order, including the derived ones (`New Name (type)`, `Circuits`,
`Regions`, `Arc Sector`, `Polarity`, `Side`). The headers are recorded in
`tests/reference/workbook_headers.json` and compared sheet by sheet, so a
missing or reordered column fails a test instead of being noticed by a reader.

The workbook and the text files are **views for people**. Code should read the
tables.

## Where the knowledge lives

| If you want to change… | edit |
|---|---|
| a type code, or a family's naming | `catalogue_rules/<version>/naming.yaml` |
| a magnet's description | `catalogue_rules/<version>/descriptions.yaml` |
| circuit membership, trims, septa | `catalogue_rules/<version>/circuits.yaml` |
| marker conventions, the DS boundary rule | `catalogue_rules/<version>/topology.yaml` |
| reference radius, survey, tolerances | `catalogue_rules/<version>/machine.yaml` |
| corrector/BPM exclusions | `catalogue_rules/<version>/devices.yaml` |
| a one-off override for named elements | `catalogue_rules/<version>/exceptions.yaml` |

Nothing in the list above needs a code change. That is the point of the split:
a new lattice version, or a new rule, is a data edit — reviewed, logged in
`catalogue_rules/CHANGELOG.md`, and hashed into every output that used it.
