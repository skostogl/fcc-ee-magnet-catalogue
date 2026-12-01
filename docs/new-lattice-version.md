# Bringing up a new lattice version

What to do when acc-models ships a model whose families, type codes or
exclusions differ from the one supported here — as `LCC_108` did after
`LCC_107`.

The catalogue will **refuse to build** such a lattice until its rule set exists.
That is deliberate: a catalogue built from the previous version's rules looks
entirely plausible and is wrong, and nobody reviewing the output would catch it.

```
error: no rule set for lattice version 'LCC_108.1.0' (looked for 'LCC_108' in
catalogue_rules). Available: ['LCC_108']. Create LCC_109/ by copying an existing
set and editing it, or pass --rules explicitly. The catalogue will not
substitute another version's rules.
```

A patch-level change needs nothing: `LCC_108.4.0` and `dev/LCC_108.3.0` both
resolve to `LCC_108`.

## 1. Copy the rule set

```bash
cp -r catalogue_rules/LCC_108 catalogue_rules/LCC_109
```

Rule sets are deliberately full copies, not overrides: you can read one top to
bottom and know what ran.

## 2. There is nothing to baseline

A rule set holds **rules only** — seven files, no counts. There is no
`expected.yaml` to prepare or empty: the validation report states what the
lattice contains, and the checks that can fail come from the shared
`catalogue_rules/invariants.yaml`, which needs no per-version numbers.

That file is **shared and must not be copied into a rule set**. It holds only
what is true of any FCC-ee lattice: eight straights in ring order, four boundary
markers each, one main dipole circuit per arc with all eight the same size, and
the ring closing to 2π.

It deliberately holds **no counts**, because counts vary — LCC_108 has nine main
sextupole families where LCC_107 has four, so 72 sextupole circuits instead of
32. The equal-size check is therefore applied *within* a family across the eight
arcs, never between families.

If you copy a rule set, the loader will stop you from bringing anything extra
along: a file it does not read (`naming_v2.yaml`), a key no code reads, or a
prefix list in the wrong order all fail at load with a message naming the file.

## 3. Build it and read the validation report

```bash
python generate_catalogue.py --acc-models <path> -c z
```

Confirm the header says `lattice LCC_108.1.0 -> rules LCC_108`, then read
`out/validation_z_beam_1.txt` top to bottom. Expect section 7 (*Open items*) to
be long on a first build: every family whose prefix is not in `naming.yaml`
lands in `NOT YET DEFINED`.

## 4. Edit the rules until the report is clean

In rough order of how much they move:

| Symptom in the report | File to edit |
|---|---|
| families in `NOT YET DEFINED` | `naming.yaml` — add the prefix and type code |
| magnets with no description | `descriptions.yaml` — add a rule, **specific before generic** |
| main magnets in no circuit, or circuits of the wrong size | `circuits.yaml` |
| region count wrong, or a DS boundary on a dipole | `topology.yaml` |
| devices orphaned or cells missing one | `devices.yaml` |

Rules you do not recognise are the point of the exercise: `NOT YET DEFINED` is a
question for the naming-scheme owner, never something to guess. A type code
invented to make a report look clean is worse than a blank.

## 5. Run the tests

```bash
pytest
```

Nothing in the suite is pinned to a lattice version, so there is no tier to
exclude and nothing to re-measure: every assertion is either about the code or
about something true of any FCC-ee lattice. A failure here is a real problem.
`pytest -m fast` is the two-second subset that needs no lattice at all.

## 6. Record what you decided, not what you counted

Add an entry to `catalogue_rules/CHANGELOG.md` saying what changed in the rules
and why. Counts do not need recording — the report carries them, and every
output is stamped with the `rules_hash` it was built from.

## What to expect to differ

From the `LCC_107` → `LCC_108` experience, in descending likelihood:

1. **Type codes and prefixes** (`naming.yaml`) — new families, renamed families.
2. **Circuit membership** (`circuits.yaml`) — this is where a near-miss prefix
   bites: a sextupole family whose name is one character from a main-circuit one
   will silently join or leave a circuit. The `invariant` tier checks circuit
   sizes for exactly this reason.
3. **Descriptions** (`descriptions.yaml`) — rule order matters; a generic rule
   placed first shadows every specific one after it.
4. **Device exclusions** (`devices.yaml`) — the final-doublet exclusions depend
   on the interaction-region design.
5. **Topology** (`topology.yaml`) — least likely; 8 IPs and 8 arcs are machine
   architecture, not a lattice detail.

## If the file convention changed

Everything above assumes acc-models still publishes one lattice file per energy
and beam. When the *packaging* changes instead, no rule edit helps: the change
lands in `catalogue/lattice.py`, which is the only module that opens a lattice.

`LCC_108.4.0` did exactly this, and **this branch is where it is implemented**.
It is a branch rather than a switch because the element names changed: nothing
about the two conventions can be true at once, so the earlier layouts are
supported on `main` and not here. What it took:

| What changed | Where it lands |
|---|---|
| one `fccee.json` for every energy and both beams, loaded as an Environment whose lines are `z_p`, `z_e`, `t_p`, `t_e` | `LATTICE_FILE`, `BEAM_TOKENS` |
| strengths in `strengths/optics_<e>.json`, loaded onto the line separately | `OPTICS_PATTERN`, and `env.vars.load` in `load_lattice` |
| every element name suffixed with the beam, `qd0ar.0.p` | `strip_beam_suffix`, used by `family_of` and `ip_of` |
| no `lattices/` directory, so energies are discovered from the strengths files | `discover_configurations` |

Two of those four fail *silently* rather than loudly, which is the reason this
section exists:

**Strengths that never arrive.** Geometry and strengths being separate files
means the geometry loads happily on its own. The ring closes, the survey checks
out, every invariant passes — and every gradient and field reads zero. The
catalogue would publish a full set of plausible, uniformly zero tables.
`load_lattice` therefore refuses a line whose quadrupoles are all at `k1 = 0`.

**A suffix left on the name.** `family_of` strips a trailing running index, so
`qd0ar.0.p` yields the family `QD0AR.0.P` instead of `QD0AR` — every magnet in
a family of its own, every type-code and description lookup quietly empty, no
error anywhere. Strip the beam token before deriving anything from a name.
Catalogue tables keep the full name, because that is what the lattice calls it.

A useful check when porting: the magnet count, the per-arc dipole circuit sizes
and the unmatched-partner count should all reproduce the previous version's.

Note what this costs. Only lattices that load here are supported, so only
`catalogue_rules/LCC_108` ships and only its workbooks are published:
`LCC_107/` was removed along with its rule set, because shipping a catalogue
nobody on this branch can regenerate, or rules that resolve from no lattice,
claims support that does not exist.

## If the structure itself changed

The steps above cover a new *model*. If something changes that the rule
**schema** cannot express — a ninth straight, a region kind that is neither arc,
DS nor insertion — then `catalogue/rules.py` needs a new key, and the schema
check in `_check_shape()` will tell you so: it fails on any key in a rule file
that no code reads, and on any required key that is missing. That check exists
because three dead keys accumulated in the rule files unnoticed.
