# Bringing up a new lattice version

What to do when acc-models ships a model whose families, type codes or
exclusions differ from the one already supported — `LCC_108` after `LCC_107`.

The catalogue will **refuse to build** such a lattice until its rule set exists.
That is deliberate: a catalogue built from the previous version's rules looks
entirely plausible and is wrong, and nobody reviewing the output would catch it.

```
error: no rule set for lattice version 'LCC_108.1.0' (looked for 'LCC_108' in
catalogue_rules). Available: ['LCC_107']. Create LCC_108/ by copying an existing
set and editing it, or pass --rules explicitly. The catalogue will not
substitute another version's rules.
```

A patch-level change needs nothing: `LCC_107.0.3` and `dev/LCC_107.0.2` both
resolve to `LCC_107`.

## 1. Copy the rule set

```bash
cp -r catalogue_rules/LCC_107 catalogue_rules/LCC_108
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
pytest -m "fast or invariant"
```

`invariant` is the tier that matters here: it asserts what must hold for any
FCC-ee lattice, so a failure is a real problem rather than a number needing
re-measurement. The `full` tier is pinned to `LCC_107` and will skip.

## 6. Record what you decided, not what you counted

Add an entry to `catalogue_rules/CHANGELOG.md` saying what changed in the rules
and why. Counts do not need recording — the report carries them, and every
output is stamped with the `rules_hash` it was built from.

If some of the tests skip with "measured values were counted on LCC_107.0.3",
that is the `full` tier declining to compare your lattice against another one's
numbers. The `fast` and `invariant` tiers are the ones that mean something here.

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

## If the structure itself changed

The steps above cover a new *model*. If something changes that the rule
**schema** cannot express — a ninth straight, a region kind that is neither arc,
DS nor insertion — then `catalogue/rules.py` needs a new key, and the schema
check in `_check_shape()` will tell you so: it fails on any key in a rule file
that no code reads, and on any required key that is missing. That check exists
because three dead keys accumulated in the rule files unnoticed.
