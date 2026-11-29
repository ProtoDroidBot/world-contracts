# Additional Nebula items and blueprints for Stillness 3712181

Stage 1 is the isolated Clay Pigeon conversion. This inventory documents the
remaining Nebula content against Stillness 3712181. It covers all 41,919 donor
type rows, all 5,233 blueprint definitions, and their 18,797 authored activities.
Use the filtered lists to find follow-on candidates and the complete lists to
review holds and their causes. The workbook gives a spreadsheet view of all
source blueprint records and the matching legacy IDs.
[Legacy blueprint review](FRONTIER_2703993_LEGACY_BLUEPRINT_REVIEW.md) · [Stage 1 and conversion rules](FRONTIER_2703993_CONTENT_CONVERSION_PLAN.md#stage-1-clay-pigeon-pilot)

## Complete and filtered inventories

| Inventory | What each row records |
| --- | --- |
| `additional-types.jsonl` | Every additional type without an observed conflict. Rows distinguish a free target ID from a shared ID with a matching definition under the checked scope. They identify pending prerequisites. |
| `additional-blueprints.jsonl` | Additional blueprint definitions with an unheld activity or eligible metadata-only records. Each definition shows all authored activity dispositions. |
| `additional-blueprint-activities.jsonl` | Every unheld follow-on activity. Each row includes the original activity data and its material, product, skill and other checked references. |
| `items.jsonl` | All donor typeIDs, including Stage 1 and held entries. Each hold identifies its definition or a prerequisite that blocks it. |
| `blueprints.jsonl` and `activities.jsonl` | All source definitions and activities, including Stage 1, conflicts and unsupported activities. |
| `inventory-summary.json` | Build identities, counts, report hashes and the Stage 1 file fingerprints checked before and after the inventory. |

The reports are under `_local/nebula-content-conversion/inventory`.
[Additional type IDs](../_local/nebula-content-conversion/inventory/additional-types.jsonl) · [Additional blueprints](../_local/nebula-content-conversion/inventory/additional-blueprints.jsonl) · [Additional activities](../_local/nebula-content-conversion/inventory/additional-blueprint-activities.jsonl) · [Complete report index and hashes](../_local/nebula-content-conversion/inventory/inventory-summary.json)

## Inventory results

| Type disposition | Rows |
| --- | ---: |
| Additional source-only IDs without an observed blocker | 3,173 |
| Additional shared IDs without an observed blocker | 8,785 |
| Held directly | 29,731 |
| Held through another type | 227 |
| Stage 1 types | 3 |

The additional source-only list contains 3,104 Blueprint types, 44 Charge
types, and 25 Infrastructure Upgrade types. All are unpublished in Nebula.
Of these, 3,129 have pending catalog or asset dependencies. The 44 Charge
types still need runtime fitting and behavior checks.
Smart Turret `84556` has a free item ID and stays held on its graphic, group,
and Dogma definitions. The complete item census records required-skill chains
such as `3398` → `3397` → held `3392`. [Complete item census](../_local/nebula-content-conversion/inventory/items.jsonl)

The blueprint list contains 2,153 additional definitions. The 5,517 additional
activities all need qualification. Manufacturing accounts for 48 of those
activities. Clay Pigeon is the Stage 1 manufacturing activity. The full reports
also retain 3,079 held blueprint definitions, 13,279 held activities, and both
metadata-only source definitions. Gold and Crude Sculpture remain held through
Mexallon's conflicting market-group definition. [Complete blueprint census](../_local/nebula-content-conversion/inventory/blueprints.jsonl) · [Complete activity census](../_local/nebula-content-conversion/inventory/activities.jsonl)

| Activity | Additional, needs qualification | Held | Stage 1 |
| --- | ---: | ---: | ---: |
| Manufacturing | 48 | 4,978 | 1 |
| Copying | 2,059 | 2,123 | 0 |
| Material research | 1,659 | 2,530 | 0 |
| Time research | 1,670 | 2,518 | 0 |
| Invention | 5 | 1,094 | 0 |
| Reaction | 76 | 36 | 0 |

The asset check traced 4,426 referenced definitions. It found 2,886 reusable
definitions, 1,341 conflicts, and 199 unresolved definitions. The proofs
record existing definition ownership and indexed resource dependencies.
Standalone icon matches include byte hashes. Meshes, SOF hulls and dynamic
lookups still need native qualification where indicated. [Definition proofs](../_local/nebula-content-conversion/inventory/item-asset-definitions.jsonl) · [Resource proofs](../_local/nebula-content-conversion/inventory/item-asset-resources.jsonl)

## Reading the dispositions

- **Source-only type** identifies a free `typeID` in the checked target
  authorities. Pending donor-only prerequisites still need a compatible target
  definition. Check publication and behavior before offering the item.
- **Same ID with no observed conflict** means the checked source and target
  definitions agree. A future conversion can reuse the existing target type
  after qualification.
- **Held** means an observed collision, an unresolved required reference, or a
  dependency on another held record. Follow the recorded reference path to the
  original blocker. Entries with an existing asset definition can qualify by
  referencing a verified target asset in place.
- **Activity needs qualification** identifies an unheld activity with work still
  required, such as source-only types, skill rules, probability, or an activity
  the target production lane does not support yet. **No observed conflict**
  indicates a match at the checked depth. Facility eligibility and runtime tests
  still determine admission.

Blueprint keys and inventory `typeID`s occupy separate namespaces. The inventory
checks both where applicable. A blueprint can have activities with different
dispositions. For example, an independently eligible activity can stay in the
follow-on list while a related activity with a held prerequisite stays in review.

## Stage 2 blueprint key fallback

Try an additive remap when a donor blueprint key is already occupied. Preserve
the donor build, original blueprint key and activity in the crosswalk. Review
the activity with only the numeric recipe-key collision removed. Held typeIDs
and their dependents remain in review. A new recipe ID leaves the owner of the
existing key intact.

| Conflicting source activities | Still held on dependencies | Clear of dependency holds, needs a qualified lane |
| --- | ---: | ---: |
| Manufacturing | 103 | 0 |
| Invention | 64 | 0 |
| Copying | 71 | 32 |
| Material research | 71 | 32 |
| Time research | 71 | 32 |
| Total | 380 | 96 |

The review covers all 103 occupied blueprint keys and their 476 activities.
On the donor side these are legacy EVE Online blueprint records carried in the
Nebula cache. Their matching numbers identify review cases for Stillness.
Every conflicting manufacturing activity still uses a held material, output,
or skill after the key collision is removed. For example, Nebula `1032` makes
Small Shield Booster I and depends on held types, while Stillness reserves
`1032` for its own recipe. The 96 activities whose only hold is the occupied
key are copying and research. They still need blueprint inventory types
and a qualified Stillness client workflow. The classic server has copy and
research job code, while the Stillness native client lacks its classic Industry
UI and Stage 1 Chemistry runs fixed-quantity manufacturing. This review yielded
zero importable activities. [Per-blueprint remap review](../_local/nebula-content-conversion/stage-2-blueprint-review/blueprint-remap-review.jsonl) · [Review summary](../_local/nebula-content-conversion/stage-2-blueprint-review/summary.json)

When a remap clears those gates, check the proposed fresh recipe ID against the
native and effective target catalogs, local overlays, Stage 1, and the rest of
Stage 2. An inventory blueprint `typeID` is a separate decision. Add or reuse
one only after its own definition, dependencies, and assets are qualified. Use
accepted target assets in place. Verify that the existing and new recipes both
resolve to their own definitions in a separate Stage 2 candidate before opening
the new job lane.

The comparison of held materials, skills, and outputs identifies conditional
same-ID mineral matches and target-native alternatives with different behavior.
[Comparable Stillness types](FRONTIER_2703993_HELD_BLUEPRINT_TYPE_COMPARISON.md)

Repeat the remap review against the current complete inventory from the
repository root. Use `--out` with a fresh directory for a repeat.

```powershell
& '.\_local\frontier-contract-python312\Scripts\python.exe' -B `
  tools/frontier-static/review-nebula-stage2-blueprints.py
```

## Reproduce

Run the inventory from the repository root with the workspace's Windows x64
Python 3.12 environment and the installed donor and target catalogs. The default
output is `inventory`. Use `--out` with a fresh sibling directory for a repeat.

```powershell
& '.\_local\frontier-contract-python312\Scripts\python.exe' -B `
  tools/frontier-static/document-nebula-inventory.py `
  --out '_local/nebula-content-conversion/inventory-check'
```
