# Nebula 2703993 legacy blueprint review

The 103 Nebula blueprint IDs that overlap the Stillness baseline are legacy
EVE Online records carried in the old Frontier client cache. Use that cache as
evidence for the original names, ingredients, products, skills, and activity
times. Stillness 3712181 determines Frontier availability through its own item
definitions, recipe catalogs, facility assignments, and client workflows. A
matching number can identify different content in the two builds.

The workbook provides a spreadsheet view of the full source catalogue and the
conflicts. **Conflict Review** lists the 103 manufacturing activities first,
then the 373 other activities for those keys. **Legacy Blueprints** lists all
source definitions. **Legacy Activities** lists all authored activities.
**Target Key Uses** lists 206 separate namespace and key matches with the
target recipe labels and output IDs. The machine-readable census retains the
original records, dispositions, dependency evidence, and matching target
definitions.
[Review workbook](../outputs/nebula-legacy-blueprint-review/Nebula-2703993-Legacy-Blueprint-Review.xlsx) · [All blueprint definitions](../_local/nebula-content-conversion/inventory/blueprints.jsonl) · [All activities](../_local/nebula-content-conversion/inventory/activities.jsonl) · [Inventory fingerprints](../_local/nebula-content-conversion/inventory/blueprint-inventory-summary.json)

## Frontier adaptations from blueprint 72880

The **Frontier Adaptations** tab starts with Settler Rifter Blueprint `72880`
and follows held source blueprint IDs through `85158`. The range contains no
numeric recipe-key collisions. The item and dependency holds cover 554
blueprints, 566 authored activities, and one metadata-only definition. Every
row remains **Held for review**.

| Proposal finding | Rows |
| --- | ---: |
| Existing Frontier recipe for the source output ID | 152 |
| Frontier role analogue with a different output ID | 122 |
| Existing Frontier construction route | 2 |
| Manufacturing with no verified substitution | 277 |
| Research with no qualified target workflow | 13 |
| Metadata without an authored activity | 1 |

Each proposed recipe records the current target output, per-run inputs, native
trait requirements where applicable, duration, facility, and batch cap. Local
conversions identify their separate admission policy. Review a package as a
whole, with its own fitting, skills, properties, and balance. Enter feedback in
**Reviewer notes**.

For `72880`, the proposal is the published MCF `81904` combat frigate and its
existing opt-in Berth recipe `1229`. It uses an Exterminata Protocol Frame
`78421`, 123 Batched Reinforced Alloys `84204`, 67 Batched Carbon Weave `88841`,
67 Batched Thermal Composites `88843`, and four Still Kernel `92483`. This
package changes the hull and fitting. The source blueprint's single Tritanium
input and held Settler Rifter output `72716` remain source evidence. [Proposals](../_local/nebula-content-conversion/frontier-adaptation-review/rows.json) · [Target fingerprints and counts](../_local/nebula-content-conversion/frontier-adaptation-review/summary.json) · [Current shipyard recipes](FRONTIER_3712181_SHIPYARD_PRODUCTION_PLAN.md#digital-chemistry-implementation)

## Source coverage and conflicts

The indexed `res:/staticdata/blueprints.static` in Nebula build `2703993` is a
SQLite cache. The inventory reads it in immutable, read-only mode and verifies
the indexed payload and its SHA-256. It retains all 5,233 blueprint definitions,
including two without activities, and all 18,797 activities across
manufacturing, copying, material research, time research, invention, and
reaction. [Inventory method](FRONTIER_2703993_ADDITIONAL_CONTENT_INVENTORY.md#reproduce) · [Nebula build evidence](client-builds/Phase4-Final/nebula-2703993.md#schema-conversion-and-native-profile-update)

Of those definitions, 4,680 identify category `9` Blueprint items. They are
all unpublished in the source. The remaining 553 definitions are keyed to
other item categories such as Module, Charge, and Material. The old client
marks 289 of those item identities published. Each of those 289 manufacturing
records produces the same typeID as its key. The roster retains the two
metadata-only IDs `77513` and `77796` and the two distinct IDs `22924` and
`73201` named Basic C-Type Miner I Blueprint.

| Numeric key comparison | Matching Nebula keys |
| --- | ---: |
| Bundled Frontier Industry catalog from build `3502403` | 103 |
| Effective Stillness `3712181` Digital Chemistry | 102 |
| Native Stillness `3712181` Frontier Industry | 1 |
| Classic Industry definitions generated for Stillness `3712181` | 0 |
| Retail Stillness `3712181` Digital Chemistry | 0 |

These sets overlap. There are 103 distinct conflicting blueprint keys across
the baseline authorities. Every overlapping baseline comparison differs in
manufacturing time, inputs, or outputs. The isolated Stage 1 Clay Pigeon
conversion at `27039` is separately recorded as an accepted projection.
[Stage 1 pilot](FRONTIER_2703993_CONTENT_CONVERSION_PLAN.md#stage-1-clay-pigeon-pilot)

| Key | Legacy EVE Online blueprint in Nebula | Effective Stillness use |
| --- | --- | --- |
| `1032` | Small Shield Booster I. Produces one type `399` in 900 seconds. | Carom Stack. Produces one type `89979` in 43,200 seconds at the Mini Printer. |
| `1074` | Cargo Scanner I. Produces one type `442` in 1,800 seconds and also defines copying, research, and invention. | Xoru 9, type `82094`, at the Assembler. |
| `1178` | Cap Booster 25. Produces ten type `263` charges in 300 base seconds. | Celerity CD01, type `78506`, at the Assembler. |
| `1179` | Cap Booster 50. Produces ten type `264` charges in 300 base seconds. | Salvaged Materials reprocessing yields Reinforced Alloys `84182` at the Field Refinery and Emergency Processor. |

## Review a blueprint or activity

1. Find the original `blueprintTypeID` and activity in the workbook or full
   census. Read the complete authored record. Keep a blueprint's materials,
   products, skill levels, base time, and `maxProductionLimit` with its source
   build and resource fingerprint.
2. Use **Target Key Uses** to inspect each matching target key and its facility
   assignments. Review the inventory blueprint `typeID` separately from the
   source blueprint key and any proposed target recipe ID. Retain the current
   owner of each occupied target identifier. Record a fresh proposed target
   recipe ID only after checking native catalogs, effective overlays, existing
   assignments, and other planned additions.
3. Read the direct and inherited item holds for every input, product, and skill.
   For a proposed equivalent target type, record which definition is being
   reused, the fingerprints of both definitions, and why the target behavior
   is suitable for the specific reference. Keep unresolved entries and
   their dependent activities held. Reference any approved existing assets
   in place. [Held item comparison](FRONTIER_2703993_HELD_BLUEPRINT_TYPE_COMPARISON.md)
4. Enter a **Proposed action** and **Suggested changes** in **Conflict Review**
   for each activity under review. Use those columns to record your disposition,
   exact changes, and the evidence underlying them. Before an approved
   conversion moves into an isolated candidate, qualify the target facility,
   activity mechanics, skill rules, timing, and item delivery. Check the staged
   result and the existing target recipe through their normal workflows. Only
   the verified candidate can establish Frontier support.
   [Candidate gates](FRONTIER_2703993_CONTENT_CONVERSION_PLAN.md#candidate-gates-and-rollout)

The occupied-key cohort totals 476 activities. A new recipe key alone leaves
380 activities held on dependencies, including all 103 manufacturing activities
and all 64 invention activities. The remaining 96 are copying or research.
They need a qualified blueprint inventory type and a client workflow. The
classic server implements copying and research, while the Stillness native
client lacks the classic Industry UI for those jobs. The review has yielded
zero additional Stage 2 admissions. [Per-blueprint remap review](../_local/nebula-content-conversion/stage-2-blueprint-review/blueprint-remap-review.jsonl) · [Remap summary](../_local/nebula-content-conversion/stage-2-blueprint-review/summary.json)

Cap Booster 25 and Cap Booster 50 are conditional manufacturing candidates. Their
mineral holds originate in the parent of market group `1857`. Explicit reuse
of the target mineral stacks could clear those input holds while preserving the
target market hierarchy. Both recipes still need fresh recipe IDs, additive
output definitions and an Industry I rule. Stillness charge consumers remain
unverified. [Conditional recipe evidence](../_local/nebula-content-conversion/held-blueprint-type-comparison/market-parent-only-recipes.jsonl)
