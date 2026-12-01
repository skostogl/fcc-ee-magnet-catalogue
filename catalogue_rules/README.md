# catalogue_rules

All FCC-ee-specific knowledge the catalogue uses. **Data only, no code.**

## One rule set per lattice version

```text
catalogue_rules/
  invariants.yaml     shared: what must hold for ANY FCC-ee lattice
  LCC_108/            the seven rule files for the LCC_108 model
```

The set is chosen from the lattice's own `VERSION`: `LCC_108.4.0` and
`dev/LCC_108.3.0` both use `LCC_108/`, because the patch level does not change
the rules. A model whose families change gets its own set. With a single set
installed it is selected automatically, so `--rules` is only needed once a
second one exists.

Only sets for lattices this branch can actually load are shipped. `LCC_107/`
was removed with the LCC_107 workbooks: the loader reads the single-file
layout, so no LCC_107 lattice can be opened here, and a rule set that resolves
from nothing claims support that does not exist.

**The catalogue never substitutes another version's rules.** Point it at a
lattice with no matching set and it stops, listing what exists and telling you
to create the folder or pass `--rules` explicitly. A catalogue built from the
wrong rule set would look entirely plausible and be wrong.

### Adding a lattice version

Step by step, with what to expect to differ:
[docs/new-lattice-version.md](../docs/new-lattice-version.md). In short:

1. `cp -r catalogue_rules/LCC_108 catalogue_rules/LCC_109`
2. Edit the seven files for the new families, type codes and exclusions.
3. Build it and read the validation report. There is **nothing to baseline**:
   counts are reported as what the lattice contains, and the invariants are
   checked with no per-version numbers at all.

### What belongs in `invariants.yaml`

Ask: *would this still be true of a lattice version nobody has built yet?*
Architecture (eight straights, eight arcs) and physics (the ring closes) pass.
**A count of magnets or circuits does not** — LCC_108 has a different number of
sextupole circuits — so counts are reported by the validation report rather
than stored anywhere. Where the
architecture implies a count, state the relation and let the code multiply:
markers are `n_ips × markers_per_ip`, not `32`.

Every key in that file is read by a check in `catalogue/validate.py`, and the
loader rejects one that is not. The file previously held five keys nothing read,
including the sextupole-circuit count, and they looked like enforced contracts
for as long as nobody grepped for them.

Shared content is deliberately duplicated rather than inherited. Full copies are
a few kilobytes and you can read one set top to bottom and know what ran; a
base-plus-override scheme would make "which rules am I actually using?" a
question requiring thought.

The code in `catalogue/` contains no family name, prefix, marker name, IP name or
type code — a test (`tests/test_rules.py::test_no_fcc_name_appears_in_the_code`)
scans the package and fails if one leaks back in. A new lattice version, or a new
rule, is handled by editing a file here.

## Files

| File | Holds | Owner to confirm changes |
|---|---|---|
| `machine.yaml` | reference radius, survey convention, tolerances, margins, trim threshold | maintainer |
| `topology.yaml` | marker name fragments, IP → sector, RF straight, decision switches | lattice maintainers |
| `naming.yaml` | cell offsets, type code per family prefix | naming-scheme owner |
| `descriptions.yaml` | ordered description rules | maintainer |
| `circuits.yaml` | circuit selectors, spans, splits | powering owner |
| `devices.yaml` | device prefixes, per-kind exclusions | lattice maintainers |
| `exceptions.yaml` | per-element overrides; currently empty by design | maintainer |

## What to edit for a given change

| To change | Edit | Key |
|---|---|---|
| which magnets share a circuit | `circuits.yaml` | the matching `main_circuits` entry |
| **add a new kind of circuit** | `circuits.yaml` | a new `main_circuits` entry |
| a trim or tapering circuit | `circuits.yaml` | `additional_circuits` |
| which dipoles are flagged possible septa | `circuits.yaml` | `rf_septa.cells_each_side` |
| a magnet's type code | `naming.yaml` | the `*_types` list for its element kind |
| where an arc is split in two | `naming.yaml` | `arc_split_quad_polarity` |
| cell numbering offsets | `naming.yaml` | `cells` |
| a magnet's description | `descriptions.yaml` | add a rule **above** the generic one it overlaps |
| a family list shared by several rules | `descriptions.yaml` | `groups` |
| which quadrupoles may lack a corrector or BPM | `devices.yaml` | `excluded_quad_prefixes` |
| the trim threshold | `machine.yaml` | `trim.relative_tolerance` |
| region boundaries | `topology.yaml` | `marker_patterns`, or the switches below |

Adding a circuit kind or a description rule needs **no code change**. If you
find yourself wanting one, say so rather than working around it: something that
belongs here has probably been written into the logic.

## How the rules are read

Three conventions matter, and the loader enforces all three:

1. **Ordered, first match wins.** Rule lists are ordered and the first match
   decides. There is no implicit sorting at read time.
2. **Longest prefix first.** The `*_types` lists in `naming.yaml` must be written
   longest-prefix-first, so a short prefix cannot shadow a longer one — `qd0`
   must not claim `qd0a`. Loading fails with a message naming both prefixes if
   this is violated, and also if a prefix is listed twice.
3. **Regexes are searched against the UPPERCASED family.** Anchor with `^` for a
   prefix test and `$` for a suffix test.

A subtlety worth knowing when writing a regex: anchor a lookahead at the *start*
of the pattern when the original condition inspects the whole family. `SD3`
contains a `D`, so "family contains C or D" is true of every `SD3*` family; a
lookahead placed after the prefix only sees what follows it and gives a
different answer.

## Never invent rule content

If a magnet matches no rule, the output says so — `NOT YET DEFINED` for a name,
an empty description — and the coverage report lists it. Do not guess a type
code to make a report look clean. On `LCC_108.4.0` this affects 479 magnets in
110 families in Z and 474 in 122 families in T, mostly in the technical
insertions. The codes are owned by the naming-scheme owner and are still to be
assigned.

## Decision switches

`topology.yaml` carries two switches, both **on**:

- `assign_regions_by_order` — assign regions by walking the element list rather
  than by comparing positions against a tolerance. Turning it off restores the
  older position-based rule, which is kept only because it is what the previous
  catalogue did; its failure mode is described in
  `catalogue/topology.py::assign_region_legacy`.
- `extend_ds_to_whole_cell` — **temporary**: move the DS boundary by one
  quadrupole so a dispersion suppressor begins and ends with a whole cell. The
  proper fix belongs in acc-models; see
  acc-models `001b_insert_markers.py`. The validation report lists
  this among the active temporary workarounds for as long as it is on.

Turning either off changes magnet names, so do it in its own commit.

### Active temporary workarounds

Two things are done here that should eventually be done elsewhere. The
validation report lists both with every build, for as long as they are on.

- **The DS boundary is moved by one quadrupole** (`extend_ds_to_whole_cell`).
  acc-models places the marker at the first dipole, which leaves that
  quadrupole in the insertion; a dipole takes the cell of its adjoining
  quadrupole, so the first dipoles of each DS would inherit an insertion cell
  number. The proper fix is to move the marker in acc-models
  `001b_insert_markers.py`. When that lands, set this to `false`.
- **A trim is written as a note in the `comment` column** rather than having a
  column of its own (`machine.yaml`, `trim.relative_tolerance`). A dedicated
  column would be better once the convention is agreed.

## Release checklist

1. Edit the rule file. One concern per commit.
2. Get the owner in the table above to confirm, for anything beyond a typo.
3. Add an `exceptions.yaml` entry only if the behaviour cannot be a rule, with
   `reason`, `requested_by`, `issue` and `since` filled in.
4. Run the tests: `pytest`. Nothing is pinned to a lattice version, so a
   failure is a real problem rather than a number needing re-measurement.
5. Update `CHANGELOG.md`.
6. Regenerate the tables; every output records the `rules_hash` it was built
   with, so a published table can be traced back to a reviewed commit.
