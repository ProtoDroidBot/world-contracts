# Convert Nebula 2703993 assets, items, and recipes for Stillness 3712181

Use build 2703993 as a content donor for the project's Stillness 3712181
profile. Qualify a small set of assets, item types, and recipes together in an
isolated 3712181 candidate. Hold every conflicting `typeID` and all direct and
indirect dependents for review. Treat pre-existing asset definitions and their
payloads as read-only in every candidate and release. Release content only after
its dependencies and target client behavior have been verified.

## Stage 1 Clay Pigeon pilot

The candidate is under `_local/nebula-content-conversion/candidate`, with a
copied Stillness client in `stage/3712181` and a separate game store in `store`.
It adds unpublished Clay Pigeon Blueprint `27039`, the vacant Tool Blueprint
group `356` and Blueprint category `9`, and the authored blueprint-rank value
using Stillness Dogma attribute `1955`. The client references the existing target
icons in place. The asset check verifies the exact payloads by hash.

The Mini Printer (`87119`) offers the Clay Pigeon recipe (`27039`). Each run
uses 1,111 Chalcopyrite (`27029`), takes 120 seconds, and yields one Clay Pigeon
(`27038`). The candidate caps batches at one run. The blueprint remains an
unpublished inventory type, and the production lane uses material escrow.

Gold Sculpture `20108` and Crude Sculpture `21055` stay held because Mexallon's
market-group parent differs. The donor's raffle selector for Blueprint category
`9` stays held as a separate activation. Admission is limited to the audited
Clay Pigeon dependency set. The default build and stage use their existing
catalogs.

Start the candidate server from PowerShell, then use a separate terminal for
the client. The server uses the candidate store, local fixture accounts, and
loopback ports. Chain synchronization is disabled for this candidate. The
stock launcher requires the EveJS development CA in the current user's Windows
trust store.

```powershell
& ./tools/frontier-static/Start-Nebula3712181.ps1

# Separate terminal
$NebulaStage = '_local/nebula-content-conversion/candidate/stage/3712181'
$env:EVEJS_FRONTIER_NATIVE_PYTHON312 = (Resolve-Path './_local/frontier-contract-python312/Scripts/python.exe').Path
& ./PlayFrontier.ps1 -Build 3712181 -StagedRoot $NebulaStage -ServerPort 26300 `
  -GatewayPort 26303 -SettingsProfile EveJSFrontierNebula3712181 `
  -LogRoot '_local/nebula-content-conversion/candidate/client-logs'
```

To rebuild under `_local/nebula-content-conversion`, create a new candidate
directory. Stage the exact 3712181 build with `StageFrontierClient.ps1 -Build
3712181 -StagingBase <candidate>/stage -NoPatch`, then apply the standard
`frontier_windows_client.py patch --staged-root <candidate>/stage/3712181` with
Windows Python 3.12. Use the same interpreter for
`prepare-nebula-3712181.py --candidate <candidate>`. It checks the exact source
and baseline tables again and refuses an existing store. Apply the candidate
client conversion with the matching evidence and recipe manifest. Use the
server build from the same checkout.

```powershell
# For the canonical candidate directory
$NebulaRoot = '_local/nebula-content-conversion/candidate'
$AuditPython = '.\_local\frontier-contract-python312\Scripts\python.exe'
& $AuditPython -B tools/frontier-client/patch_3712181_nebula_items.py `
  --staged-root "$NebulaRoot/stage/3712181" --catalog "$NebulaRoot/store/nebula-item-evidence.json" `
  --type-id 27039 --recipes "$NebulaRoot/store/nebula-recipe-overlay.json"
```

Add `--check` to verify a prepared stage. The restart and delivery test ran
against a fresh copy of the candidate store. It verified the exact input debit,
rejection of early delivery, recovery after restart, and one-time output
delivery. The offline Windows check used the staged client code and native
3712181 FSD loaders to resolve the item, its icon, and the Mini Printer recipe.

### Stage 1 Digital Chemistry recipes

The Stage 1 recipe overlay also admits three manufacturing recipes that use
existing Stillness inputs, outputs, facilities, and assets. The recipe keys
identify the Stage 1 packages. They do not add inventory blueprint types.

| Recipe | Facility | Per-run inputs | Per-run output | Duration | Batch cap |
| --- | --- | --- | --- | ---: | ---: |
| Light Metal Sheets `10084805` | Mini Printer `87119` | 200 Water Ice `78423`, 14 Carbon Weave `84210` | 100 Light Metal Sheets `84805` | 20 s | 1 |
| Catalytic Dust `10083899` | Heavy Printer `87120` | 1 each Gravionite `83891`, Luminalis `83892`, Eclipsite `83893`, and Radiantium `83894` | 40 Catalytic Dust `83899` with native catalyst properties | 30 s | 15 |
| Unstable Fuel `10077818` | Mini Printer `87119` | 50 Water Ice `78423` | 50 Unstable Fuel `77818` | 55 s | 1 |

The Catalytic Dust recipe checks the four ore traits and sets the stock output
properties for density, catalytic activity, porosity, and PGE fraction.
[Stage 1 recipe catalog](../server/src/services/frontier/data/nebulaStage1Recipes3712181.json)

With the candidate server and client stopped, run this command before applying
the client conversion above. A fresh candidate uses the same command after its
initial Clay Pigeon store is prepared.

```powershell
& $AuditPython -B tools/frontier-static/prepare-nebula-3712181.py `
  --candidate $NebulaRoot --upgrade-stage1-recipes
```

Apply the candidate client conversion and repeat it with `--check` to verify
the new recipe receipt. The launcher checks that the current client archive,
item evidence, and recipe overlay all belong to the same candidate.

The installed Windows archive passed a headless check of recipe listing,
selection, and planning using the candidate server's recipe replies. A
disposable copy of the stage store verified input debit, recovery across a
restart, exact output stacks, and denial of repeat claims. The delivered
Catalytic Dust also passed the stock Propulsion Engine R10 recipe preview.
Launching the graphical client requires the checkout's development CA in the
Windows Current User root store.

## Follow-on inventory

The follow-on inventory lists additional donor type IDs, blueprints, and
activities. It records the difference between a free ID, a matching target
definition, and a held dependency. [Additional Nebula content inventory](FRONTIER_2703993_ADDITIONAL_CONTENT_INVENTORY.md)

Stage 2 can assign a fresh recipe ID to an otherwise eligible blueprint whose
source key is occupied. The remap review retains the existing type and asset
holds and checks whether the target can run the authored activity. Matching
Nebula keys come from legacy EVE Online blueprints in the old cache. Use the
review guide and workbook to inspect their separate Stillness definitions.
[Legacy blueprint review](FRONTIER_2703993_LEGACY_BLUEPRINT_REVIEW.md) · [Stage 2 blueprint key fallback](FRONTIER_2703993_ADDITIONAL_CONTENT_INVENTORY.md#stage-2-blueprint-key-fallback)

## Source and target baselines

| Role | Workspace path and identity |
| --- | --- |
| Donor | `clientbuilds/EVE Frontier Phase 4 Closed Alpha - Mod/nebula`. Its `start.ini` identifies build and sync `2703993`, version `20.04`, and branch `//eve-frontier/branches/release/RELEASE`. The donor cache is the sibling `ResFiles` of `nebula`. |
| Target client | `clientbuilds/EF-3712181/EVE Frontier/stillness`, build and sync `3712181`, branch `//frontier/cycle-7`. Use its indexed resources and the matching Windows stage for acceptance. |
| Target reference data | `_local/frontier-catalogs/3712181` for the native static export, `_local/frontier-sde/3712181` for the composition with the existing 3551616 world, and `_local/frontier-gameStore/3712181` for the generated store. Include the repository's 3712181 runtime overlays and reserved IDs when comparing effective definitions. |

The donor's `code.ccp`, `bin64/blue.pyd`, and `resfileindex.txt` SHA-256 values
match the audited `frontier-phase4-2703993-v1` identity. The current combined
extractor's `--dry-run --build 2703993` fails on the absent modern collision,
Creation, ecosystem, and landscape inputs. For this conversion, decode the
selected donor tables with the exact, fingerprint-checked 2703993 loaders on
x64 Python 3.12, and open the indexed blueprint cache in SQLite read-only,
immutable mode. Use the legacy schema implementation at commit `ef0f8f8` as a
reference for the legacy projection. Record resource paths, indexed MD5 and
unpacked size, actual SHA-256, decoder revision, and target manifest hashes in
the candidate receipt. [Donor fingerprints](../tools/frontier-static/lib/static-schema.mts) · [Nebula build report](client-builds/Phase4-Final/nebula-2703993.md) · [3712181 port plan](FRONTIER_BUILD_3712181_PORT_PLAN.md)

## Assets

Across the base, Windows and prefetch indexes, the donor has 52,336 unique
logical paths and the target has 52,315. Comparing case-normalized paths by
indexed MD5 and unpacked size gives 34,605 identical entries, 6,549 shared paths
with changed payloads, and 11,182 donor-only paths. Every indexed cache object was
present at its indexed size. The conversion inventory starts with graphics and
icons referenced by the selected items, plus their dependencies.

1. Resolve donor `graphicID` and `iconID` through `graphicids`, `graphiclocations`,
   `graphicmaterialsets`, and `iconids` as applicable. Use the resource dependency
   YAML and base, Windows and prefetch indexes to walk model or SOF references,
   geometry, materials, textures, effects and icons. Verify the actual payload
   hashes for that closure. Record unresolved dynamic references for native inspection.
2. Check each proposed asset against the retail definitions, target overlays and
   existing stage. Check graphic and icon IDs, named definitions and aliases,
   case-normalized logical paths and resolved Windows cache paths. A target
   definition reserves its key and paths even if its payload is missing. When
   an equivalent definition already exists, reference the existing target
   asset in place. Hold differing or ambiguous definitions and their dependents
   for review. Existing definitions, index entries, and payload files are
   protected from replacement, redefinition, shadowing, or copying donor bytes
   over them.
3. Add only genuinely new assets. Use free identifiers and unused logical and
   physical paths on an isolated stage with an owned cache. Create payloads
   exclusively and register entries in a separate additions-only manifest.
   Review of an existing definition can establish safe reuse of the target
   asset in place or leave the donor asset held. A filename or ID change alone
   cannot clear that hold. Use the stock stage verifier for the official index
   and candidate-specific checks for the additions. Verify that every
   pre-existing definition and index entry still resolves to its original
   payload with the additions loaded.
4. Qualify meshes and effects on 3712181 before approving dependent types. The
   base index lists 3,138 `.gr2` and zero `.cmf` paths for Nebula and 4,480
   `.cmf` and zero `.gr2` paths for Stillness. Nebula has no `bundle.collision`.
   The modern `CarbonMesh` extractor is specific to the target format. Require
   a verified target collision and locator mapping for physical objects that use
   them, and check scale, bounds, materials, LODs and effects in the target
   client. Exercise icons and previews for inventory-only items.
   [Stage verifier](../tools/frontier-client/frontier_windows_client.py) · [3712181 mesh extraction](../tools/frontier-static/extract-legacy-ship-render-meshes-3712181.py)

Smart Turret `84556` provides a concrete asset check. Nebula indexes the
`smart_turret_01` SOF hull and its main and low-detail `.gr2` meshes. Stillness
indexes same-stem `.cmf` meshes and icons named for `27873`, while its native
graphics catalog and collision bundle lack that graphic ID and its resource
indexes lack the donor SOF hull. Hold the type pending a verified 3712181 graphic
binding, compatible collision and locators, and deployment behavior for its
unpublished target group `4602`. Reference the existing Stillness meshes and
icons in place if they qualify for reuse.

## Items and typeID review

Decode all donor type rows, including unpublished rows, so the collision check
covers the whole namespace. Use `types`, `groups`, `categories`, `typeDogma`,
`typeMaterials`, `typeLists`, and localization. Follow attribute and effect IDs
to their definitions, and include space components and target capabilities where
the item uses them. Compare each `typeID` against the target-native catalog,
generated `itemTypes` and `typeDogma` reference data, and effective 3712181
definitions such as Chemistry, remote repair, and heavy Creation modules.
Include IDs reserved by local generators and static overlays. [Item registry](../server/src/services/inventory/itemTypeRegistry.ts) · [Reference data tables](../server/src/services/_shared/referenceData.ts)

The read-only item comparison found 41,919 donor rows and 33,094 target-native
rows, with 31,036 shared keys. The 10,883 donor-only keys include one published
type, Smart Turret `84556`. Of the shared keys, 1,672 differ in normalized item
fields. Including linked group, category, graphic, icon, Dogma and type-material
rows raises the preliminary review list to 13,043 shared IDs. The remaining
17,993 have no difference at that comparison depth and still need dependency
closure and an asset check before reuse. The following shared IDs already require
review.

| `typeID` | Nebula 2703993 | Stillness 3712181 |
| --- | --- | --- |
| `84955` | Smart Gate, group `4602`, graphic `26317` | Heavy Gate, group `4850`, graphic `26510` |
| `85036` | Published Gunboat | Unpublished Explorer |
| `85156` | Published Forager, graphic `27837` | Unpublished Forager, graphic `28005` |

| Comparison result | Conversion disposition |
| --- | --- |
| Same `typeID`, verified equivalent definition and dependencies | Reuse the target item. Record equivalence and its evidence in the mapping. |
| Same `typeID` with a definition or dependency difference, ambiguous identity, a divergent duplicate donor record, or a local reservation | Hold the donor row and its dependent conversions for review. Record the conflicting definition from each authority and the affected links. |
| Donor-only `typeID` with complete, supported dependencies | Eligible for the candidate after the intended item behavior and publication status are established. |
| Donor-only `typeID` with missing or unsupported dependencies | Hold it pending a target mapping or implementation. |

Compare normalized category and group, localized identity and publication,
market and variation links, volume, capacity, mass, visual bindings, Dogma
attributes and effects, material yields and list memberships. Keep missing values
distinct from explicit zero values and resolve reused group, attribute, effect,
graphic and icon IDs against their definitions. Matching IDs or display names on
their own are insufficient evidence of equivalence.

Write `typeID-review.jsonl` under the candidate review directory. Each held
entry records donor build and `typeID`, target authority and `typeID`, both row
fingerprints, differing fields, reason, and references from affected assets,
items, and recipes. Review can reject the donor row, approve reuse with an
explicit mapping to a verified target definition, or allocate an audited free
target `typeID` and rewrite the donor reference set. Bind decisions to the donor
and target fingerprints and recheck every affected reference before releasing
anything from hold.

Capture source references before remapping. Identify each record by its source
authority, table and key, with activity or assignment where applicable. Start
with the unresolved or stale `typeID` holds, follow references from each held
record to every conversion that depends on it, and repeat until no more
dependents are found. Visit each affected record once per originating conflict
so cycles terminate and each hold retains its originating conflict and reference
path. Include assets or bindings that use the type, other item and catalog rows,
and recipe activities, facility assignments, and acquisition or production
entries. A target item with the same numeric ID cannot satisfy a held donor
reference. A shared asset that has an independently approved use can still
serve that use. Materialize donor assets only for the accepted conversion set.

Project approved item rows through the 3712181 catalog/store generation path
and qualify the corresponding target-native item and graphics lookup. Check
physical behavior where relevant, including fitting, activation, packaging,
stacking and size limits. Publication, market availability, loot placement,
and manufacturing availability each need an explicit content decision.

## Recipes

Use Nebula's indexed `res:/staticdata/blueprints.static` as the source. Retain the
source blueprint identity, activity, materials, products, skills, run time, and
production limit. Carry authored quantities and duration with their units and
retain the source record even when the proposed target conversion is held. Treat
manufacturing as the first conversion scope and retain other activities for their
own compatibility review. The cache supplies historical source evidence, and
each proposed Stillness activity needs its own target support check. The
historical 2703993 station rules are specific to that build.
[Legacy blueprint review](FRONTIER_2703993_LEGACY_BLUEPRINT_REVIEW.md) · [2703993 industry behavior](client-builds/Phase4-Final/nebula-2703993.md#station-industry-for-build-2703993)

The indexed cache contains 5,233 blueprint records, including 5,027 with
manufacturing activities. The read-only reference scan found 3,090 manufacturing
activities with a material, product or skill ID absent in the target-native type
catalog before any import. On the donor side, 21 activities reference types
absent from the donor catalog. Another 1,400 activities reference a `typeID` on
the preliminary item review list. Hold those 1,421 activities pending review.

Of 499 effective 3712181 Chemistry recipe IDs in the complete inventory, 102
overlap donor blueprint keys and all 102 differ in the time and input/output
comparison. These counts use the current target Chemistry composition. Blueprint
`1032` produces one unit of type `399` in 900 seconds in Nebula. The target
Industry definition with that key produces type `89979` in 43,200 seconds, and
the effective Chemistry catalog uses `1032` for Carom Stack. Hold that conversion
for recipe review even if all its item references are approved. [Complete recipe inventory](../_local/nebula-content-conversion/inventory/blueprint-inventory-summary.json)

1. Join every material, product, skill, and any inventory blueprint reference
   through the accepted type mapping. Keep the blueprint key in the source
   identity. Classify unresolved source types separately from target type
   conflicts. A blocker on any required reference holds the whole activity.
2. Compare the mapped input and output slots, units and quantities, primary
   output, run time, limits and semantics against target Industry blueprints,
   Digital Chemistry recipes and local shipyard and legacy conversions. Audit
   recipe and blueprint IDs independently of item `typeID`s. A conflicting recipe
   identifier goes into review with both definitions and existing facility and
   job uses. Equivalent definitions can reuse a verified target recipe.
3. For each approved conversion, specify the target facility and production lane,
   allowed run caps, skill behavior, input and output form, and fee behavior.
   Keep Nebula's `maxProductionLimit` as source metadata and derive target caps
   from the chosen facility and its input and output capacity rules.
   A simple fixed-quantity recipe can use the existing Industry projection when
   compatible. A Digital Chemistry projection also needs explicit slot indices,
   accepted quantity kinds, output defaults and property rules, and facility
   assignment. Hold a recipe if the target lane cannot represent its mechanics.
   [Industry blueprint lookup](../server/src/services/frontier/industryBlueprints.ts) · [Chemistry catalog](../server/src/services/frontier/digitalChemistry3712181Catalog.ts) · [Production job lanes](FRONTIER_SMART_INDUSTRY_JOB_LANES.md)

## Candidate gates and rollout

1. **Inventory and review.** Use a fresh candidate directory such as
   `_local/nebula-content-conversion/candidate`. Emit the source receipt, asset
   dependency manifest, item mapping, recipe crosswalk and held entries. Report
   counts by disposition and blocked dependencies. Repeat against the pinned
   baseline and require the same results for identical inputs.
2. **Build a dependency-closed pilot.** Choose a small set with complete asset
   chains, approved items, and at least one representable manufacturing recipe.
   Verify the exact 3712181 inputs before applying additive candidate data, then
   generate a disposable store and stage with a shared candidate revision and
   its own receipt. Compare the existing reference audit results against the
   baseline and check recipe and overlay relationships separately. Fail the build
   if any candidate output contains a held donor record or reaches one through
   its dependencies, if a new reference is broken, or if an asset addition would
   replace or shadow a pre-existing definition, index mapping or payload.
   [Reference audit](../tools/frontier-static/audit-frontier-references.mts) · [3712181 store builder](../tools/frontier-static/build-3693609-runtime-data.mts)
3. **Exercise the supported workflows.** Check inventory and native rendering in
   a disposable Windows stage. Verify recipe discovery on the approved facility,
   install, exact consumption and delivery, cancellation, restart recovery and
   retry without double delivery. Trace a held type through a dependent item to
   a recipe and facility assignment. Verify that the donor chain stays out of
   the candidate and that the pre-existing target item with the same numeric ID
   resolves normally. Verify in-place reuse without a payload write. Reject
   case-only path collisions, aliases to occupied cache destinations, and donor
   payloads for an existing definition with a missing file before modifying the
   stage. Run existing 3712181 Industry, Chemistry and local shipyard controls
   against the isolated store, including jobs paid before catalog change.
   [Industry persistence](../server/src/services/frontier/industryProduction.ts) · [Isolated test runner](../scripts/Tests/run-isolated-tests.ts)
4. **Release matching data together.** Record the review decisions, validated
   store and client revision, and rollback receipt for each cohort. Rehearse
   restoring the matching stage and store on a copy. After players acquire
   imported items or pay for jobs, pause new acquisition or admission if needed
   and keep the catalog definitions necessary to read those items and settle
   those jobs while reviewing a compatible recovery.

## Local audit evidence

The workspace's `_local/nebula-content-conversion` directory contains the
read-only evidence for this plan. `asset-index-audit.json` fingerprints the
compared indexes and records the cache-size checks. `item-key-audit.json` lists
the observed item and linked-record differences by `typeID`.
`recipe-key-conflicts.jsonl` carries both definitions for overlapping recipe
keys. `recipe-blocked-type-dependencies.jsonl` identifies blocked activities and
their exact input, output, skill or blueprint references. It covers the directly
audited recipe references. Run the full dependency check before selecting a
candidate. The recipe summary records the inputs and report hashes.

Repeat the item and recipe comparisons from the workspace root in PowerShell
7.4 or later. Run them again after a target catalog or runtime build changes.

```powershell
$AuditRoot = '_local/nebula-content-conversion'
$AuditPython = '.\_local\frontier-contract-python312\Scripts\python.exe'
& $AuditPython -B "$AuditRoot/audit-items.py" > "$AuditRoot/item-key-audit.json"
& $AuditPython -B "$AuditRoot/recipe-audit.py"
```
