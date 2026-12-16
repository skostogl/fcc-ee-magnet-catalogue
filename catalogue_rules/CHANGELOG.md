# Changelog — catalogue rules

Every change to a rule file goes here, with the decision it implements and the
effect on the output. Rule changes change published tables, so "no visible
effect" is itself worth recording.

The format is one entry per change, newest first. Tables carry the
`rules_hash` of the commit they were built from, so an output can be traced to
an entry below.

## Unreleased

### 2026-12-16 — individual circuits for SSXT, octupoles, decapoles, correctors

- SSXT are taken out of the main sextupole circuits: 13 per arc, each powered
  individually, instead of one circuit per arc.
- Every octupole, decapole and corrector has its own `STANDALONE::` circuit, in
  the `Circuit` column of its sheet and in `Circuit_Overview`. BPMs have none.

**Effect on the output:** the `Circuit` column of the SSXT, multipole and
corrector rows, and more rows in `Circuit_Overview`. Names, strengths and the
other circuits are unchanged.

### 2026-12-16 — the codes of the collider naming document

The type codes now match the collider magnet naming document.

- MQF, MQD, MSF, MSD become MQA, MQB, MSA, MSB.
- MOX becomes MCOX, MD becomes MCD, correctors MCH, MCV become MCBH, MCBV.
- Dogleg dipoles of IP4, 6, 8 become MBD (they were MB).
- IP2 injection dipoles: MBI becomes MBIA (4 m), and `mbd1_inj`, `mbd2_inj`
  become MBIB (they were MB).
- IP6 quadrupoles `qf5f` (5.0 m at Z) is MQARL, `qd6f` (5.1 m at Z) is MQBRL,
  `qf7f` at Z is MQAR.
- New key `spacing_codes`: in IP6, where the beam spacing differs from the arcs,
  MB, MQA, MQB, MSA, MSB take an R at Z (cells 100-116) and an N at T (cells
  100-114), and the T straight-section MQM become MQMN.

**Effect on the output:** names only, in all four catalogues. Fields, circuits
and counts are unchanged. The RF trim circuits are named after their dipole, so
some are now `CIRCUIT_MBR...` or `CIRCUIT_MBN...`. The summary sheets drop the
dipole letter for every lettered dipole type, not only MB.

### 2026-11-25 — the arc split names a polarity, not a family

`arc_split_quad_prefix: qf3a` is replaced by `arc_split_quad_polarity: qf`. The
candidate families now come from `circuits.yaml`
`main_quadrupoles.families.<polarity>`, and the arc is cut at whichever of them
sits nearest the arc centre.

Raised by the maintainer: **QF3A does not exist in LCC_108**, so a rule naming
that family could not build it at all — the split would have found no candidate
and raised. Nothing in the old rule said what made QF3A the right choice, so
there was nothing to carry over to a lattice without it.

**The output on LCC_107 is unchanged**, byte for byte on all four z tables. The
derivation widens the candidates from `qf3a` to `{qf2a, qf3a}` and still picks
the same quadrupole in all eight arcs, by a wide margin: the chosen `qf3a` sits
**1.377 m** from the arc centre and the nearest `qf2a` is **62.28 m** away. The
choice is not a near-tie that could flip on a small change.

For LCC_108 the candidates become `{qf2a}` with no edit needed, which is the
point of naming a polarity.

The coupling this buys deserves stating: changing which families are main
quadrupoles of that polarity now moves the split, and therefore moves cell
numbers and magnet names. That is correct — such a change means the arc
structure changed — but it is not obvious from reading `circuits.yaml`, so the
validation report now names the quadrupole each arc was split at and its
distance from the centre, and warns if the eight arcs do not agree on one
family.

### 2026-11-25 — naming.yaml regrouped by type family (no output change)

`LCC_107/naming.yaml` now uses the layout written for LCC_108: the `*_types`
lists are grouped by type family under banner comments, with the ordering
constraint stated where it applies, instead of one mechanically
longest-prefix-first list. Both rule sets are byte-identical in this file, which
is the point — the diff between two lattice versions is now readable.

**The output is unchanged and `rules_hash` is not.** The tables are identical
(11393 magnets, 7997 devices, 84 multipoles, 72 circuits, byte for byte on z),
and the hash moved `7cf6ec9f452e` → `b4db0d21caa5` because the file bytes
differ. A published table built before this entry is still correct; it simply
records the earlier hash.

Equivalence was checked two ways, because the build alone would not settle it.
These lists are **first match wins**, so reordering them is exactly the kind of
change that can alter behaviour:

1. Same content: the three lists hold the same 73 / 41 / 27 `(prefix, type)`
   pairs, and every other key is untouched.
2. Same behaviour for **every possible name**, not only the ones in this
   lattice. Nine pairs have one prefix extending another — `qy1a`/`qy1`,
   `qx0a`/`qx0`, `qd4m`/`qd4`, `qf5m`/`qf5` and so on — and the longer precedes
   the shorter in both layouts. The sextupole and insertion-dipole lists have
   **no** overlapping prefixes at all, so their internal order is genuinely
   free, as the new comments say.

The D18 note lost its hard-coded "131 magnets in Z, 127 in W/H/T" at the same
time. With both rule sets sharing this file, that figure was right for LCC_107
and silently wrong for LCC_108; the comment now points at the validation
report, which counts it per build.

### 2026-11-25 — expected.yaml deleted; a rule set holds rules only

The maintainer's call, and the evidence was immediate: the first LCC_108 rule
set was created by copying LCC_107, and its `expected.yaml` arrived with every
one of LCC_107's numbers intact — 11393 magnets, 840 dipoles per circuit, 2639
BPMs, even the `*_before_d7` record of bug B2 — with only the version string
edited. The file's own header warned against exactly that. A hand-maintained
list of counts is work for every new lattice version, and wrong by default.

So there is no `expected.yaml`. Counts are **reported** by the validation
report as what the lattice contains, never compared against a stored number.
What can still fail comes from `invariants.yaml`, which needs no per-version
values. Two things in the old file survived, in the places they belong:

- `cross_configuration.regions_allowed_to_differ` moved into `topology.yaml`.
  It is a decision with a stated reason — which regions may legitimately differ
  between energies — not a measurement, and it drives a FAIL.
- The lattice its measured assertions were counted on became
  `PINNED_LATTICE_VERSION` in `tests/conftest.py`, beside the numbers
  themselves, which were always hard-coded in the test bodies.

Everything else was deleted. Most of it had no reader at all; the `*_before_d7`
history is already written up in this file, which is where it belongs.

Two bugs fell out of testing against the real LCC_108 rules:

- **A version string with an underscore did not resolve.** `dev_LCC_108.0.3`
  parsed to `dev_LCC_108`, matched no rule set, and refused to build. The
  resolver now matches against the rule sets that exist instead of parsing the
  string, so `LCC_107.0.3`, `dev/LCC_107.0.2` and `dev_LCC_108.0.3` all work,
  while `LCC_1070` correctly does not match `LCC_107`.
- **The equal-size check compared sextupole families to each other.** LCC_108
  has nine main sextupole families against LCC_107's four, and a sparse family
  such as SSXT holds nothing like what SD1A holds. Comparing them would have
  reported the design as a defect. The check is now applied within a family
  across the eight arcs, which is where the symmetry argument actually applies.

An **unknown rule file is now rejected** too. A stray `naming_v2.yaml` beside
`naming.yaml` was silently ignored — the same failure the key schema exists to
prevent, one level up: it looked authoritative and did nothing.

### 2026-11-25 — counts are measurements, not invariants

Raised by the maintainer while preparing LCC_108: **the number of sextupole
circuits differs between the two lattices**, so it cannot be an invariant.
Moved back into `LCC_107/expected.yaml`, together with
`main_dipole_circuit_size`, `n_quad_half_circuits` and `n_rf_adjacent_septa`.
`naming.cell_offsets` was deleted outright — a duplicate of `cells.*` in
`naming.yaml`, which is what the code actually reads.

Auditing the rest of the file turned up the larger problem: **not one of its
keys was read by any code.** `n_sext_circuits`, `n_ips`, `n_arcs`, `ip_order`
and the bending-angle tolerance were all documentation that looked like enforced
contracts, and the tests that do check 840 and 18 hard-code the numbers in the
test body. So:

- `invariants.yaml` now holds only relations and architecture, and **every key
  is read by a check** in `catalogue/validate.py` — the eight straights in ring
  order, markers as `n_ips × markers_per_ip` rather than a stored 32, one main
  dipole circuit per arc with all eight the same size, and the ring closing to
  2π. That last one is the strongest version-independent check there is: it
  depends on no rule, no name and no count.
- The loader schema-checks it like any rule file, so an invariant with no reader
  is now rejected at load.
- Every measured count is reported as **not baselined** when absent, naming the
  key and the file to record it in, instead of being skipped. A check that
  cannot run must not look like one that ran.

### 2026-11-25 — one rule set per lattice version

The eight rule files moved from `catalogue_rules/` to
`catalogue_rules/LCC_107/`, and the facts that hold for any FCC-ee lattice moved
*out* of `expected.yaml` into a shared `catalogue_rules/invariants.yaml`. Nothing
in the rules themselves changed, so the output is identical; `rules_hash` does
change, because the files it digests moved.

The set is chosen from the lattice's own `VERSION` (`dev/LCC_107.0.2` and
`LCC_107.0.3` both resolve to `LCC_107`). A lattice with no matching set is
**refused**, listing what exists — it never falls back to another version's
rules, because a catalogue built from the wrong set would look plausible and be
wrong.

This also fixed a latent bug: `--rules` previously only fed `rules_hash()`,
while every stage module called `rules.load()` at import time. So
`--rules catalogue_rules/LCC_108` would have built from `LCC_107` rules and
stamped the output with `LCC_108`'s hash. The rule set is now selected before
those modules are imported.

`expected.yaml` keeps only *measured* values, which is what makes it safe to
empty when starting a new version: the invariants still apply, so a new lattice
is checked from its first build.

### 2026-11-24 — D9 region limits reviewed and accepted

The maintainer reviewed the new DS region limits against the per-region
sheet (`out/REGION_LIMITS_REVIEW.md`, all 16 DS regions in Z and T) and
accepted them. Recorded as `topology.ds_region_limits_validated` in
`expected.yaml`, so a future change to the boundary rule is a change to
something that was signed off rather than to an unreviewed default.

### 2026-11-24 — D8 resolved as unnecessary; D9 enabled

**D8 will not be implemented in the catalogue.** Maintainer's reasoning of
2026-11-24, and it is right: the margin exists only so that a consumer
comparing *s* cannot land on a tie at a magnet edge. The catalogue assigns
regions by element **order** (D7), where there is no tie and no tolerance, so
the margin is not merely optional — it is irrelevant to it. `machine.yaml` keeps
the numbers under `margins`, flagged `used_by_catalogue: false`, as a recorded
recommendation for anyone still assigning by s, together with the measured
0.15 m upper bound. The brief's T3d test is moot for the same reason.

The consequence for the acc-models proposal is that the **whole-cell anchor is
the substantive ask and the margin is a secondary, optional nicety**; the
proposal has been reordered to say so, and now recommends order-based
assignment to downstream consumers rather than a tuned tolerance.

**D9 enabled**, `extend_ds_to_whole_cell: true`. It changes no marker: the
lattice keeps its markers exactly where `001b_insert_markers.py` puts them, at
the first dipole, and the catalogue moves the *boundary* by one quadrupole in
its own in-memory transition list. Verified on Z: the marker stays at
s = 1363.667 m while the DS1R boundary moves to s = 1361.657 m, and the line is
unchanged at the end of the build (D5).

### 2026-11-24 — D9 implemented, switched off pending a test-baseline migration

`topology.yaml` gains `extend_ds_to_whole_cell`, currently `false`.

`topology.extend_ds_to_whole_cell()` moves each DS boundary by one quadrupole,
so a DS begins and ends with a whole cell. Naming now reads its boundaries
through `Topology.boundary_s()` instead of straight from the marker positions,
which is what lets a moved boundary reach cell numbering as well as region
assignment. That refactor is behaviour-neutral on its own.

**Measured with the switch on** (all four configurations identical):

- all 16 DS boundaries move, each landing on the quadrupole that completes the
  cell, and the insertion-facing end of every DS becomes a quadrupole (T5);
- **B4 is fixed**: the first DS dipoles take DS numbering, `mbd.0` going from
  `MB.A41R1` to `MB.A100R1`;
- **1142 names change** per configuration, confined to the 16 DS regions, about
  72 each — 262 quadrupoles, 720 dipoles, 160 sextupoles. Each DS gains a
  quadrupole at its head and its cells renumber by one;
- cross-configuration differences fall from 30 to 22: `DS6L` closes entirely
  (3 → 0) and `DS6R` drops 12 → 9, with `INS6` 15 → 13.

**Not enabled yet.** D9's stated goal is agreement outside `INS6`, and `DS6R`
still shows 9 differences, because the sector-6 DS genuinely holds different
families between Z and W/H/T (22 positions exist in one configuration only).
More practically, a 1142-name change invalidates the reference comparisons in
six test modules, which need rewriting to express the delta structurally rather
than enumerating it. That migration is the next step; the function is covered
by a direct test in the meantime.

The preferred fix remains upstream: see
acc-models `001b_insert_markers.py`.

### 2026-11-23 — D15: specific description rules before generic ones (fixes B6)

`descriptions.yaml` reordered, `ordering: legacy` → `d15`.

All 13 `MBD*` families on `LCC_107.0.3` were described as "Main dipole",
including the RF and injection dipoles, and the rules naming `MBD0`, `MBD8R`
and `MBD9R` were unreachable dead code behind the generic `^MBD` rule.

**Effect:** 69 magnets per configuration are no longer called "Main dipole":

| families | n (Z) | description |
|---|---|---|
| `MBD0L_RF`, `MBD0R_RF` | 24 | RF insertion - adjusted angle dipole |
| `MBD8R_RF`, `MBD9R_RF` | 15 | RF insertion - right side dipole |
| `MBD1-3L_RF`, `MBD1-3R_RF` | 18 | RF insertion - separation dipole (future septa?) |
| `MBD1_INJ`, `MBD2_INJ` | 12 | Injection insertion - injection dipole |

27 of the 69 are visible in the `comment` column; the other 42 keep a D13 trim
or D14 septum note, which overrides the description there. The plain `MBD`
family (6 663 magnets in Z) keeps "Main dipole".

**Two rules are new.** Before D15 these families fell through to the generic
rule, so no wording existed for them.

- `MBD1-3L/R_RF` → `RF insertion - separation dipole (future septa?)`. Text
  given by the maintainer on 2026-11-24; it records open question Q4 in the
  description itself. **Caution:** this rule selects by family name, while D14
  selects the possible septa by *position*. On `LCC_107.0.3` the two coincide
  exactly — 18 magnets, families `MBD1-3L_RF` and `MBD1-3R_RF`, in every
  configuration — but they are different mechanisms, and a future lattice
  naming an RF dipole `MBD4L_RF` outside the first three DS cells would get the
  description without being flagged as a septum.
  `test_rf_septa_description_matches_the_positional_selection` asserts the sets
  are equal, so a divergence is reported rather than discovered later.
- `MBD1_INJ`, `MBD2_INJ` → `Injection insertion - injection dipole`. Confirmed
  by the maintainer on 2026-11-24: same text as the `DI0`/`DI1`/`DI2` rule, but
  **flagged independently** — two separate rules carrying the same string, so
  either can be reworded later without dragging the other. The duplication is
  deliberate; do not merge the rules or join them with a YAML anchor, which
  would couple two distinct families of hardware that are merely described
  identically today. `test_injection_dipoles_share_the_di_text_but_not_the_rule`
  pins this. These are the same dipoles D12 deliberately keeps out of the arc
  main circuit, so describing them as main dipoles was wrong twice over.

**Now reported as undescribed** (D15 requires a description or a report):
`QD0FR` and `QF0FR` in every configuration, plus `DQD6_RF` in W, H and T. These
are real gaps in the rule set, not regressions.

### 2026-11-23 — D7: regions assigned by element order (fixes B2)

`topology.yaml`, `assign_regions_by_order: false` → `true`.

**Effect:** four region assignments and two circuit memberships change, in every
configuration, and nothing else:

```
mbd.1680   INS3 -> DS3R    STANDALONE -> CIRCUIT_ipd_ipf
mbd.2520   INS4 -> DS4R    STANDALONE -> CIRCUIT_ipf_ipg
qd1am.104  DS3R -> ARC34
qd1am.156  DS4R -> ARC45
```

All eight arc dipole circuits now hold 840 dipoles. No magnet name changes,
because cell numbering uses its own segment logic (D9 addresses that).

The legacy rule compared element positions from the element table against
boundary positions from the twiss table; those differ by up to 4.6e-8 m on
LCC_107.0.3, which exceeds the 1e-9 tolerance, so a magnet sitting exactly on
its own boundary kept the previous region. Element order needs no tolerance.

### 2026-11-23 — rules extracted from the code

First version of the rule files. Extracted from
`skostogl/fcc-ee-magnet-catalogue` at `a3929cd` plus
`catalogue-fixes-2026-11-23.patch`, against acc-models `LCC_107.0.3`.

**No change to the output.** The plain-data files were generated from the
existing module constants rather than retyped, and the catalogue's names,
regions, circuits and comments remain identical to `tests/reference/` for Z, W,
H and T.

Files added: `machine.yaml`, `topology.yaml`, `naming.yaml`,
`descriptions.yaml`, `circuits.yaml`, `devices.yaml`, `expected.yaml`,
`exceptions.yaml`.

Of note:

- `naming.yaml` lists type codes longest-prefix-first, which reproduces the old
  longest-prefix lookup under first-match-wins. The loader rejects an order
  that would shadow a longer prefix.
- `descriptions.yaml` is in the **legacy order**, which keeps bug B6: the
  generic `^MBD` rule precedes the specific RF ones, so `MBD*_RF` and
  `MBD*_INJ` are described as "Main dipole". The shadowed rules are marked
  `unreachable: true` so reordering them is a visible change (D15).
- `devices.yaml` exclusions are keyed **per device kind**, which corrects the
  brief: `qd1am` and `qf3a` have no correctors but do have BPMs, and a further
  40 final-doublet quadrupoles have correctors but no BPM. A single flat list
  would hide one of the two gaps (D19).
- `exceptions.yaml` is empty, and should stay that way: every behaviour today is
  expressible as a rule.
- `topology.yaml` carries the D7 and D9 switches, both off.

Two regex translations needed care and are worth remembering when editing
`descriptions.yaml`:

- Lookaheads must be anchored at the start of the family when the original
  condition inspected the whole name. `SD3` contains a `D`, so every `SD3*`
  family satisfies "contains C or D"; anchoring after the prefix mislabelled
  `sd3il` and `sd3ir` as injection rather than collimation/diagnostics.
- `'F' in family[-3:]` is a test on the last three characters, which can fall
  inside the prefix itself (`SF3L`), so it also needs a start-anchored
  lookahead.
