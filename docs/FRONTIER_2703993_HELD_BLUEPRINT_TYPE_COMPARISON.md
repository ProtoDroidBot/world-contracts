# Comparable Stillness types for held Nebula blueprints

The matching IDs discussed here are inherited EVE Online types. The comparison
records how those types appear in the old client and in the Stillness baseline.
Use the legacy blueprint review to propose which roles to adapt for Frontier.
[Legacy blueprint review](FRONTIER_2703993_LEGACY_BLUEPRINT_REVIEW.md)

The strongest candidates are existing Stillness mineral stacks under the same
typeIDs. Their item definitions match Nebula and their sole observed difference
is the parent of market group `1857`. An explicit manufacturing-only equivalence
review could retain the donor quantities and use the target stacks in place.
The Stage 2 holds stay in effect. [Stage 2 blueprint review](FRONTIER_2703993_ADDITIONAL_CONTENT_INVENTORY.md#stage-2-blueprint-key-fallback)

## Material and skill matches

| Candidate | Evidence and scope |
| --- | --- |
| Tritanium `34`, Pyerite `35`, Mexallon `36`, Isogen `37`, Nocxium `38`, Zydrine `39`, Megacyte `40`, Morphite `11399` | The item rows, group, category, and icon bindings match. Each is a discrete 0.01 m³ unit with portion size 1 and no attached Dogma. Minerals group `1857` sits under Resources `533` in Nebula and Raw Materials `1031` in Stillness. Preserve the Stillness hierarchy. These are unpublished target types, so player sourcing needs qualification. |
| R.A.M. Armor/Hull `11475`, Energy `11482`, Electronics `11483`, Shield `11484` | The item and attached Dogma rows agree. Attribute `9` changes its display text from Structure Hitpoints to HP while retaining its datatype, unit, and value. Review same-ID reuse for whole-unit consumption. Any tool wear or reuse behavior needs separate qualification. |
| Industry `3380` | Same published skill and rank requirement for Cap Booster `1178` and `1179`. A candidate needs to enforce Industry I and verify the authored duration behavior. |

The eight minerals cover 375 held material occurrences across 102 of the 103
Stage 2 manufacturing conflicts. If all eight equivalences were approved, 90
activities would have clear material references. Only two would clear all their
held type references. An in-memory Stillness planning check accepted the exact
Cap Booster 25 input counts and rejected Nickel-Iron Veins `77801` for its
Tritanium slot. Water Ice `78423` and matrices `77801`–`77805` have different
quantity, volume, or property semantics and lack a verified one-for-one mapping.
[Role comparison](../_local/nebula-content-conversion/held-blueprint-type-comparison/type-role-comparison.jsonl)

The nine held skill IDs have matching item records and inherited prerequisite
holds. Four trace to Mechanics `3392`, whose root conflict is the HP display
label. Five trace to Power Grid Management `3413`, whose power-grid attribute
changes datatype. Review the relevant existing prerequisites before clearing a
skill hold. Skill IDs have their own authored effects and prerequisites.

## Two conditional manufacturing candidates

| Nebula blueprint | Authored materials using proposed Stillness stacks | Authored output |
| --- | --- | --- |
| `1178` Cap Booster 25 | 173 × `34`, 42 × `35`, 13 × `36` | 10 × Cap Booster 25 `263` |
| `1179` Cap Booster 50 | 500 × `34`, 40 × `35`, 19 × `36`, 7 × `37` | 10 × Cap Booster 50 `264` |

Both recipes have a 300-second base time and require Industry I. The output IDs
are free, unpublished donor Charge types. They need additive item definitions
and a qualified delivery path. The checked Stillness Dogma has zero authored
consumers for capacitor booster charge group `87`, while the donor has 73.
That blocks a gameplay-ready charge conversion even if an isolated job can
mint the authored stack. A fresh recipe key must preserve target `1178`
Celerity CD01 and `1179` Salvaged Materials. [Conditional recipe list](../_local/nebula-content-conversion/held-blueprint-type-comparison/market-parent-only-recipes.jsonl)

## Different-ID output comparisons

| Held donor output | Stillness comparison | What changes |
| --- | --- | --- |
| Small Shield Booster I `399` and II `400` | Small Shield Restorer `78950` | Same shield-boost effect and two-second cycle. The donor restores 26 or 35 shield for 20 capacitor. The unpublished target restores 38 for 40 capacitor. This is a functional analogue and a rebalance for either output. |
| Small Hull Repairer I `524` | Hull Repairer `95316` | Same hull repair role. The published target repairs 300 hull per 12 seconds versus the donor's 25 per 30 seconds. Fitting rules also differ. |
| Cargo Scanner I `442`, Ship Scanner I `443`, Survey Scanner I `444` | Directional Scanner `95322` | The published Stillness module detects signatures and contacts. Cargo, fitting, and survey inspection use different roles. The three legacy scanner groups are empty in the target. |
| Legacy ammunition | Slug Round `82128`, Pyro Round `82126`, Rapid Plasma Ammo 1 (M) `82132` | The Slug and Pyro rounds fit Stillness autocannon group `4623` at size 1. Rapid Plasma fits the target Plasma Turret `92403` at group `4750`, size 2. Using these outputs would require choosing a target weapon family and revalidating charge group, size, and damage. |
| Cap Booster 25 `263` and Cap Booster 50 `264` | Capacitor `95325`, Blackstart Cell `96055`, Transfuser `95754` | These published modules provide capacitor storage, solar charging, or ship-to-ship fuel transfer. The target has no verified consumer of the authored Cap Booster charges. [Transfuser runtime](../server/src/services/frontier/creationActiveModuleRuntime.ts#L946) |

Five held Stage 2 outputs also have another Stillness ID with the same English
name. All of those alternatives are unpublished and differ in Dogma or
graphics. The four turret types still point at legacy hybrid charge group `85`,
which has no target charges. The Gyrostabilizer variant omits the donor speed
multiplier and its effect. [Different-ID name matches](../_local/nebula-content-conversion/held-blueprint-type-comparison/same-name-target-ids.jsonl)

| Donor typeID | Same-name Stillness IDs |
| --- | --- |
| `520` Gyrostabilizer I | `72848` |
| `564` Light Neutron Blaster I | `72741` |
| `565` 150mm Railgun I | `72740` |
| `568` Heavy Neutron Blaster I | `72746`, `72749`, `72751` |
| `574` 425mm Railgun I | `72750` |

Small Shield Restorer `78950` and the named Stillness ammunition types also
appear in other held Nebula manufacturing rows. That does not qualify those
donor versions. Any replacement would use the existing Stillness definition
and assets under their own target IDs. [Target weapon and charge fixtures](../server/tests/frontierSmartAssemblyFittingWave4.test.ts)

## Coverage and reproduction

The comparison covers all 4,978 held manufacturing activities, including the
103 Stage 2 recipe-key conflicts. The generated files retain each held type
role and the observed difference. The conditional list has 28 activities whose
only type holds are matching material rows with a market-parent conflict. The
name scan compares against the generated Stillness item registry. These reports
record review candidates and do not write any of them into a runtime catalog.
[Report fingerprints](../_local/nebula-content-conversion/held-blueprint-type-comparison/summary.json)

```powershell
& '.\_local\frontier-contract-python312\Scripts\python.exe' -B `
  tools/frontier-static/compare-nebula-held-type-roles.py `
  --out '_local/nebula-content-conversion/held-blueprint-type-comparison-check'
```
