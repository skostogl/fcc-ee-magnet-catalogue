# The test suite

```bash
pytest                 # everything, about five minutes
pytest -m fast         # no lattice needed, about two seconds
```

Two tiers, assigned automatically from what each test asks for, so they cannot
drift as tests are added:

| tier | selected by | tests | time |
|---|---|---|---|
| `fast` | needs no lattice | ~120 | 2 s |
| `invariant` | needs a lattice | ~100 | 5 min |

**Nothing is pinned to a lattice version.** Every assertion is either about the
code or about something true of any FCC-ee lattice, so a failure is a real
problem rather than a number that needs re-measuring on a new model. The suite
holds no copy of a previous catalogue to compare against.

The five minutes are five full builds: z beam 1, z beam 2, t beam 1, one
through the CLI entry point, and one deliberate second build to prove a rebuild
reproduces the tables byte for byte. Everything else takes seconds.

## What it checks

| Area | The failures it catches |
|---|---|
| **lattice** | a magnet silently disappearing — the element list is compared against a snapshot after every stage that walks it; the ring not closing; the wrong lattice file being picked up |
| **topology** | markers missing or out of ring order; a region boundary splitting a cell; a magnet straddling a straight centre landing on the wrong side |
| **naming** | a short prefix shadowing a longer one; a type code invented for an unknown family; the arc split moving between arcs |
| **circuits** | a magnet in two circuits or none; a main dipole dropping out of its circuit; a near-miss family being swept into a circuit; the two halves of a quadrupole circuit diverging; a trim note where the field does not differ |
| **devices** | a device attributed to a magnet it is not wired to; an orphan device; a gap hidden by a stale exclusion |
| **strengths** | a field inconsistent with the lattice strength; multipoles misclassified |
| **beam 2** | a magnet paired with the wrong counterpart; a non-reciprocal pairing; an unmatched magnet reported silently |
| **output** | a column disappearing from the tables; a workbook column moving or being renamed; a table churning between regenerations |
| **rules** | an FCC name leaking into the code; a rule key or file nothing reads; a bare `-` in YAML parsing as null; the wrong rule set being used for a lattice |
| **report** | a check that quietly stops checking; an invariant nothing enforces; a temporary workaround going unnoticed |

Several guards are tested **in reverse** — the line-unchanged snapshot is
deliberately perturbed and the guard must fire, and a duplicate partner is
constructed on purpose. A guard that cannot fail is not a guard.

## Adding a test

Ask what it would catch, and whether that failure is possible on *any* lattice.
If the answer involves a count measured on one model, the assertion belongs on
the relation instead: "the eight arcs agree with each other" rather than "840
dipoles each".

`tests/workbook_layout.json` is a reviewed snapshot of the agreed sheet layout.
Changing a sheet means changing that file in the same commit, which is the
point: a column cannot move without someone saying so.
