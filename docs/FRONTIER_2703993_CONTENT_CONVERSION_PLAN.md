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
| Catalytic Dust `10083899` | Refinery `88063`, fitted Refinery/Processor `97518`, Heavy Refinery `88064` | 1 each Gravionite `83891`, Luminalis `83892`, Eclipsite `83893`, and Radiantium `83894` | 40 Catalytic Dust `83899` with native catalyst properties | 30 s | 15 |
| Unstable Fuel `10077818` | Mini Printer `87119` | 50 Water Ice `78423` | 50 Unstable Fuel `77818` | 55 s | 1 |

The Catalytic Dust recipe checks the four ore traits and sets the stock output
properties for density, catalytic activity, porosity, and PGE fraction. The
current Stage 1 overlay offers this recipe at the three refining facilities.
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

### Stage 1 base resources and ores

One run of each installed recipe takes **1,111 Chalcopyrite, 250 Water Ice,
14 Carbon Weave, and one of each of the four ores**. Quantities are whole
inventory units. At the 15-run Catalytic Dust cap, each ore requirement rises
to 15. [Installed Stage 1 recipe definitions](../server/src/services/frontier/data/nebulaStage1Recipes3712181.json)

| Input | Form | Direct use per run |
| --- | --- | --- |
| Chalcopyrite `27029` | Existing unpublished mineral, used as an ordinary stack | 1,111 for Clay Pigeon |
| Water Ice `78423` | Discrete native Chemistry material | 200 for Light Metal Sheets and 50 for Unstable Fuel |
| Carbon Weave `84210` | Discrete manufactured component | 14 for Light Metal Sheets |
| Gravionite `83891` | Discrete ore with ShockResistance `171` | 1 for Catalytic Dust |
| Luminalis `83892` | Discrete ore with Clarity `169` | 1 for Catalytic Dust |
| Eclipsite `83893` | Discrete ore with LightAbsorption `170` | 1 for Catalytic Dust |
| Radiantium `83894` | Discrete ore with Glow `168` | 1 for Catalytic Dust |

Each Catalytic Dust slot checks its exact type ID and trait. Stock ore
variants satisfy the checks. The four slots use Chemistry inventory units,
independent of the larger reprocessing portion sizes on the item definitions.
[Stillness Chemistry types and traits](../server/src/services/frontier/data/chemistry3712181.json)

#### Osmium and Thorium survey belt

The isolated Stage 1 **Nebula Stage 1 Survey Belt** appears in `UR7-5FN`
(`30000004`). Its four composite asteroids use the existing Slag and Comet
substrates. The larger bodies vary between Osmium `78424`, Thorium `78425`,
and both ores, with veins buried under host material. The small end of the
survey belt's range provides a host-only comparison. [Belt definition](../server/src/space/nebulaVoxelStage1Belt3712181.json)

| Radius | Host material | Buried veins |
| ---: | --- | --- |
| 220 m | Massive Ataxite Matrix | Host only |
| 250 m | Hydrated Gossan Matrix | Osmium |
| 300 m | Massive Ataxite Matrix | Thorium |
| 320 m | Hydrated Gossan Matrix | Osmium and Thorium |

The survey belt reuses the native composite and regolith art. Mining the
interior yields the published Stillness mineral in cargo after scoop. The
geometry was exported from the exact 3712181 client and preserves its original
cell indices for depletion and reconnect. [Voxel geometry exporter](../tools/frontier-static/export-stage1-vein-geometry.py)

To prepare the survey belt on another isolated Stage 1 copy, stop the
candidate server and client, prepare its reviewed recipes, then run the
publication command and reapply the candidate client conversion above.

```powershell
& $AuditPython -B tools/frontier-static/prepare-nebula-3712181.py `
  --candidate $NebulaRoot --publish-stage1-veins
```

#### Stillness sources for the installed inputs

The effective 3712181 Chemistry catalog has the following sources for Water
Ice and Carbon Weave. Quantities are per run. The facility labels include
their applicable fitted counterparts where assigned. [Catalog composition](../server/src/services/frontier/digitalChemistry3712181Catalog.ts) · [Converted source recipes](../server/src/services/frontier/industryStaticData.json) · [Facility assignments](../server/src/services/frontier/data/legacyChemistryBlueprints3712181.json)

| Recipe | Facility | Feedstock | Output and coproducts |
| --- | --- | --- | --- |
| `1183` | Field Refinery / Emergency Processor | 20 Hydrated Gossan Matrix `77811` | 150 Water Ice and 10 Hydrocarbon Residue `89258` |
| `1203` | Refinery and fitted Refinery/Processor | 40 Hydrated Gossan Matrix `77811` | 300 Water Ice and 20 Hydrocarbon Residue `89258` |
| `1222` | Heavy Refinery / fitted Heavy Processor | 120 Hydrated Gossan Matrix `77811` | 900 Water Ice and 60 Hydrocarbon Residue `89258` |
| `1197` | Field, standard, or Heavy Refinery and fitted processor equivalents | 100 Primitive Rime Shards `78446` | 349 Water Ice, 500 Tholin Aggregates `77804`, and 1 Chitinous Organics |
| `1185` / `1194` | Field Refinery / Emergency Processor for `1185`, standard or Heavy Refinery and assigned fitted processors for `1194` | 1 or 5 Mummified Corpse `88765` | 7 or 50 Water Ice respectively. The five-unit run also yields 1 Aromatic Carbon Weave and 1 Kerogen Tar. |
| `1020` | Mini Printer, Printer, Heavy Printer, and the assigned fitted printers | 2,800 Tholin Aggregates `77804` | 14 Carbon Weave |
| `1003` | Field Printer / Emergency Printer | 25 Hydrocarbon Residue `89258` | 1 Carbon Weave |
| `1188` | Refinery or Heavy Refinery and assigned fitted processors | 20 Salvaged Materials `88764` | 1 Carbon Weave, 2 Thermal Composites, and 6 Reinforced Alloys |
| `1603` | Refinery and fitted Refinery/Processor | 1 Batched Carbon Weave `88841` | 10 Carbon Weave from unpacking |

For a single feedstock example, six runs of `1197` use 600 Primitive Rime
Shards and yield 2,094 Water Ice and 3,000 Tholin Aggregates. One Mini Printer
run of `1020` makes all 14 Carbon Weave for a Light Metal Sheets run. The
Water Ice also covers an Unstable Fuel run. [Converted source recipes](../server/src/services/frontier/industryStaticData.json)

Stillness Dogma maps Comet `91377` to Hydrated Gossan Matrix `77811` and
Dewdrop `91378` to Primitive Rime Shards `78446`. The normal reprocessing
catalog also lists a base yield of 14 Radiantium per 10 Unrefined Radiantium
`87595`, before yield modifiers. Chalcopyrite, Gravionite, Luminalis, and
Eclipsite have no verified producer in the installed stage. The recipe
delivery tests used provisioned stock. The base 3712181 geography supplies
no authored belts or active landscape resource fields. Stage 1 adds the
survey belt above. [Stillness Dogma export](../_local/frontier-catalogs/3712181/typeDogma.jsonl) · [Candidate reprocessing data](../_local/nebula-content-conversion/candidate/store/data/reprocessingStatic/data.json) · [Stage delivery proof](../_local/nebula-content-conversion/workbook-build/stage1-chemistry-delivery-8qffdE/proof.json) · [Build capabilities](../server/src/config/clientBuildProfiles.ts)

#### Materials across the Stage 1 Review worksheet

All 85 items in worksheet rows 8–92 use 38 distinct legacy ingredient IDs
across 297 input slots. Nineteen ingredient IDs are produced by other rows in
the worksheet. The other 19 are the external dependencies shown below. The
direct count records where a material appears in the recipe. The upstream
count also follows the worksheet's intermediate components. The workbook
retains donor quantities in **Legacy materials per run** and target package
evidence in **Stillness package or inputs**. The current installed recipes
above supply the test quantities and Catalytic Dust facility assignments.
[Stage 1 Review workbook](../outputs/nebula-legacy-blueprint-review/Nebula-2703993-Legacy-Blueprint-Review.xlsx) · [Stage 1 Review item index](#stage-1-review-item-index)

| Type ID | Legacy input | Direct / upstream items | Stillness material and source evidence |
| --- | --- | ---: | --- |
| `77728` | Sophrogon | 2 / 2 | Sophrogon. Crude - Old/Rough `77729` in refining recipe `1195`. |
| `77801` | Iron-Nickel Metals | 9 / 41 | Nickel-Iron Veins. Iron-Rich Nodules in `1192` also yield Platinum-Group Veins. |
| `77802` | Light Metals | 14 / 56 | Native input match unresolved. |
| `77803` | Silicates | 19 / 42 | Silicon Dust. Silica Grains in `1190`. |
| `77804` | Carbonaceous Materials | 22 / 71 | Tholin Aggregates. Primitive Rime Shards in `1197` or Hydrocarbon Residue in `1186` and `1205`. |
| `77805` | Precious Metals and Elements | 15 / 38 | Platinum-Group Veins. Iron-Rich Nodules in `1192`. |
| `78423` | Water Ice | 81 / 83 | Water Ice. See the Gossan, Rime, and Corpse routes above. |
| `78424` | Osmium | 1 / 1 | Existing Stillness mineral published as a buried vein in the [Stage 1 survey belt](#osmium-and-thorium-survey-belt). |
| `78425` | Thorium | 3 / 3 | Existing Stillness mineral published as a buried vein in the [Stage 1 survey belt](#osmium-and-thorium-survey-belt). |
| `78435` | Eupraxite | 1 / 1 | Eupraxite. Crude - Young/Rough `78434` in refining recipe `1196`. |
| `78438` | Vitacore | 1 / 1 | Native input match unresolved. |
| `78440` | Duroform | 3 / 3 | Native input match unresolved. |
| `78441` | Cognitex | 1 / 1 | Native input match unresolved. |
| `78442` | Animite | 1 / 1 | Native input match unresolved. |
| `78445` | Tranquilis | 1 / 1 | Native input match unresolved. |
| `83891` | Gravionite | 2 / 2 | Exact ore accepted by current recipes. Local acquisition unverified. |
| `83892` | Luminalis | 2 / 2 | Exact ore accepted by current recipes. Local acquisition unverified. |
| `83893` | Eclipsite | 2 / 2 | Exact ore accepted by current recipes. Local acquisition unverified. |
| `83894` | Radiantium | 2 / 2 | Exact ore accepted by current recipes. Ordinary reprocessing lists Unrefined Radiantium `87595` as feedstock. |

Silica Grains can come from Crustal Anorthosite Crystals `77800` in `1201`.
Massive Ataxite Matrix `77810` in `1202` and Native Reef Nodules `78426` in
`1204` yield Iron-Rich Nodules. Their Stillness asteroid carriers are Char
`91374`, Slag `91375`, and Ingot `91376` respectively. The seven external materials with assigned
Chemistry production each use the current material identity and recipe units.
[Converted source recipes](../server/src/services/frontier/industryStaticData.json) · [Stillness Dogma export](../_local/frontier-catalogs/3712181/typeDogma.jsonl)

Of the 19 intermediate ingredient IDs, seven have assigned Stillness recipes
at the same ID. These are Apocalypse Protocol Frame `78416`, Fossilized
Exotronics `83818`, Printed Circuits `84180`, Reinforced Alloys `84182`,
Batched Reinforced Alloys `84204`, Packaged Reinforced Alloys `84206`, and
Carbon Weave `84210`. Light Metal Sheets `84805` has the installed Stage 1
recipe. Eleven intermediate IDs still need a qualified target route for
their legacy role. [Stage 1 Review workbook](../outputs/nebula-legacy-blueprint-review/Nebula-2703993-Legacy-Blueprint-Review.xlsx) · [Current Stage 1 recipes](../server/src/services/frontier/data/nebulaStage1Recipes3712181.json)

#### Stage 1 Review item index

The external dependencies column follows intermediate recipes within the
worksheet until it reaches the external material IDs in the preceding table.
Worksheet row numbers locate the original quantities and target design notes.

| Worksheet row | Source item | Direct ingredient type IDs | External dependencies |
| ---: | --- | --- | --- |
| 8 | Lens 3X `77518` | `77805`, `77803`, `77802` | `77802`, `77803`, `77805` |
| 9 | Fuel Catalyst `77795` | `77802`, `78423` | `77802`, `78423` |
| 10 | uSOF-30 Fuel `77818` | `78423` | `78423` |
| 11 | Siege Protocol Frame `78415` | `78423`, `83818`, `84805`, `84806` | `77802`, `77803`, `77804`, `77805`, `78423` |
| 12 | Apocalypse Protocol Frame `78416` | `78423`, `83818`, `84805`, `84806` | `77802`, `77803`, `77804`, `77805`, `78423` |
| 13 | Bastion Program Frame `78417` | `78423`, `83818`, `84805`, `84806` | `77802`, `77803`, `77804`, `77805`, `78423` |
| 14 | Nomad Program Frame `78418` | `78423`, `83818`, `84805`, `84806` | `77802`, `77803`, `77804`, `77805`, `78423` |
| 15 | Shadow Protocol Frame `78419` | `78423`, `83818`, `84805`, `84806` | `77802`, `77803`, `77804`, `77805`, `78423` |
| 16 | Archangel Protocol Frame `78420` | `78423`, `83818`, `84805`, `84806` | `77802`, `77803`, `77804`, `77805`, `78423` |
| 17 | Exterminata Protocol Frame `78421` | `78423`, `83818`, `84805`, `84806` | `77802`, `77803`, `77804`, `77805`, `78423` |
| 18 | Equilibrium Program Frame `78422` | `78423`, `83818`, `84805`, `84806` | `77802`, `77803`, `77804`, `77805`, `78423` |
| 19 | Engine GSC S `78490` | `78415`, `78423`, `84204` | `77801`, `77802`, `77803`, `77804`, `77805`, `78423` |
| 20 | Engine SOF-Fuel GSC XS `78501` | `77801`, `77802`, `77803`, `77805`, `77804`, `78423` | `77801`, `77802`, `77803`, `77804`, `77805`, `78423` |
| 21 | Engine GSC M `78502` | `78416`, `78423`, `84204` | `77801`, `77802`, `77803`, `77804`, `77805`, `78423` |
| 22 | Engine Delegate L `78504` | `78419`, `78423`, `84204` | `77801`, `77802`, `77803`, `77804`, `77805`, `78423` |
| 23 | Engine GSC L `78505` | `78419`, `78423`, `84204` | `77801`, `77802`, `77803`, `77804`, `77805`, `78423` |
| 24 | Engine SNM S `78506` | `78415`, `78423`, `84204` | `77801`, `77802`, `77803`, `77804`, `77805`, `78423` |
| 25 | Engine SNM M `78507` | `78416`, `78423`, `84204` | `77801`, `77802`, `77803`, `77804`, `77805`, `78423` |
| 26 | Engine SNM L `78508` | `78419`, `78423`, `84204` | `77801`, `77802`, `77803`, `77804`, `77805`, `78423` |
| 27 | Engine Delegate M `78510` | `78416`, `78423`, `84204` | `77801`, `77802`, `77803`, `77804`, `77805`, `78423` |
| 28 | Engine Delegate S `78511` | `78415`, `78423`, `84204` | `77801`, `77802`, `77803`, `77804`, `77805`, `78423` |
| 29 | Engine SOF-Fuel PTR M `78512` | `78416`, `78425`, `78440`, `77801`, `77802`, `77803`, `77805`, `77804`, `78423` | `77801`, `77802`, `77803`, `77804`, `77805`, `78423`, `78425`, `78440` |
| 30 | Engine SOF-Fuel PTR L `78513` | `78416`, `78425`, `78440`, `77801`, `77802`, `77803`, `77805`, `77804`, `78423` | `77801`, `77802`, `77803`, `77804`, `77805`, `78423`, `78425`, `78440` |
| 31 | Engine SOF-Fuel PTR S "Charger" `78514` | `78425`, `78440`, `77801`, `77802`, `77803`, `77805`, `77804`, `78423` | `77801`, `77802`, `77803`, `77804`, `77805`, `78423`, `78425`, `78440` |
| 32 | SOF-42 Fuel `78517` | `77795`, `77728` | `77728`, `77802`, `78423` |
| 33 | Chemical Matrix K-2 `78702` | `77801`, `77803`, `77804`, `77805`, `78423`, `78424` | `77801`, `77803`, `77804`, `77805`, `78423`, `78424` |
| 34 | Fuser TTP-A Cartridge `78703` | `77801`, `77803`, `78423` | `77801`, `77803`, `78423` |
| 35 | Shuttergun Shell p12 `78707` | `77801`, `77802`, `77805`, `77803`, `77804`, `78423` | `77801`, `77802`, `77803`, `77804`, `77805`, `78423` |
| 36 | Vanguard Protocol Frame `79196` | `78423`, `83818`, `84805`, `84806` | `77802`, `77803`, `77804`, `77805`, `78423` |
| 37 | HAK-50 Fuel `79457` | `77728`, `77795`, `78435` | `77728`, `77802`, `78423`, `78435` |
| 38 | Salvaged Exotronics `83818` | `77803`, `77805`, `78423` | `77803`, `77805`, `78423` |
| 39 | Radiantium Mining Lens `83895` | `77803`, `78423`, `83894`, `84181` | `77803`, `78423`, `83894` |
| 40 | Gravionite Mining Lens `83896` | `77803`, `78423`, `83891`, `84181` | `77803`, `78423`, `83891` |
| 41 | Luminalis Mining Lens `83897` | `77803`, `78423`, `83892`, `84181` | `77803`, `78423`, `83892` |
| 42 | Eclipsite Mining Lens `83898` | `77803`, `78423`, `83893`, `84181` | `77803`, `78423`, `83893` |
| 43 | Catalytic Dust `83899` | `83891`, `83892`, `83893`, `83894` | `83891`, `83892`, `83893`, `83894` |
| 44 | Basic Processing Unit `84180` | `77803`, `77804`, `78423` | `77803`, `77804`, `78423` |
| 45 | Crystalline Silicates `84181` | `77803`, `78423` | `77803`, `78423` |
| 46 | Steel `84182` | `77804`, `78423`, `77801` | `77801`, `77804`, `78423` |
| 47 | Steel Plates `84204` | `78423`, `84182` | `77801`, `77804`, `78423` |
| 48 | Steel Beams `84206` | `78423`, `84182` | `77801`, `77804`, `78423` |
| 49 | Chassis Components, Large `84207` | `78423`, `84206` | `77801`, `77804`, `78423` |
| 50 | Mounting Platform `84209` | `77802`, `77805`, `78423` | `77802`, `77805`, `78423` |
| 51 | Light Metal Alloy `84210` | `77804`, `78423`, `77802` | `77802`, `77804`, `78423` |
| 52 | Capacitor Components `84211` | `77802`, `77804`, `77805`, `78423` | `77802`, `77804`, `77805`, `78423` |
| 53 | Runner `84216` | `78423`, `84180`, `84206`, `84209`, `84211`, `84703`, `84715` | `77801`, `77802`, `77803`, `77804`, `77805`, `78423` |
| 54 | Chassis Components, Small `84702` | `78423`, `84206` | `77801`, `77804`, `78423` |
| 55 | Bulky Cargo Panels `84703` | `78423`, `84204` | `77801`, `77804`, `78423` |
| 56 | Shield Generator Parts `84712` | `77803`, `78423`, `84180`, `84210` | `77802`, `77803`, `77804`, `78423` |
| 57 | Fuel Tank `84715` | `78423`, `84182`, `84204`, `84210` | `77801`, `77802`, `77804`, `78423` |
| 58 | Projectile Weapons Platform, Small `84764` | `78423`, `84182` | `77801`, `77804`, `78423` |
| 59 | Plasma Weapons Platform, Small `84765` | `78423`, `84182`, `84210` | `77801`, `77802`, `77804`, `78423` |
| 60 | Precursor Weapons Platform, Small `84766` | `78423`, `84182`, `84210` | `77801`, `77802`, `77804`, `78423` |
| 61 | Projectile Weapons Platform `84786` | `78423`, `84182`, `84805` | `77801`, `77802`, `77804`, `78423` |
| 62 | Plasma Weapons Platform `84787` | `78423`, `84182`, `84805` | `77801`, `77802`, `77804`, `78423` |
| 63 | Precursor Weapons Platform `84788` | `78423`, `84182`, `84805` | `77801`, `77802`, `77804`, `78423` |
| 64 | Projectile Weapons Platform, Large `84789` | `78423`, `84182`, `84806` | `77801`, `77802`, `77804`, `78423` |
| 65 | Plasma Weapons Platform, Large `84790` | `78423`, `84182`, `84806` | `77801`, `77802`, `77804`, `78423` |
| 66 | Precursor Weapons Platform, Large `84791` | `78423`, `84182`, `84806` | `77801`, `77802`, `77804`, `78423` |
| 67 | Precursor Ammo Cartridge `84794` | `77802`, `77803`, `77804`, `78423` | `77802`, `77803`, `77804`, `78423` |
| 68 | Projectile Cartridge `84797` | `77801`, `77802`, `77804`, `78423` | `77801`, `77802`, `77804`, `78423` |
| 69 | Plasma Charge Cartridge `84800` | `77802`, `77804`, `77805`, `78423` | `77802`, `77804`, `77805`, `78423` |
| 70 | Radar `84801` | `78423`, `84180` | `77803`, `77804`, `78423` |
| 71 | Advanced Plasma Weapon Parts `84802` | `77804`, `78423` | `77804`, `78423` |
| 72 | Advanced Precursor Weapon Parts `84803` | `77804`, `78423` | `77804`, `78423` |
| 73 | Advanced Projectile Weapon Parts `84804` | `77804`, `78423` | `77804`, `78423` |
| 74 | Light Metal Sheets `84805` | `78423`, `84210` | `77802`, `77804`, `78423` |
| 75 | Light Metal Framing `84806` | `78423`, `84210` | `77802`, `77804`, `78423` |
| 76 | Gunboat `85036` | `78423`, `84206`, `84209`, `84211`, `84702`, `84703`, `84715`, `84801` | `77801`, `77802`, `77803`, `77804`, `77805`, `78423` |
| 77 | Chaotic Vitacore Computer `85119` | `77805`, `78423`, `78438`, `84180` | `77803`, `77804`, `77805`, `78423`, `78438` |
| 78 | Cognitex Processing Unit `85120` | `77803`, `77805`, `78423`, `78441`, `84805` | `77802`, `77803`, `77804`, `77805`, `78423`, `78441` |
| 79 | Metabolic Animite Computer `85121` | `77805`, `78423`, `78442`, `84180` | `77803`, `77804`, `77805`, `78423`, `78442` |
| 80 | Tranquil Processing Unit `85122` | `77803`, `77805`, `78423`, `78445`, `84805` | `77802`, `77803`, `77804`, `77805`, `78423`, `78445` |
| 81 | Densiform Structural Material `85123` | `77804`, `78423` | `77804`, `78423` |
| 82 | Duroform Structural Material `85124` | `77804`, `78423` | `77804`, `78423` |
| 83 | Flexiform Structural Material `85125` | `77804`, `78423` | `77804`, `78423` |
| 84 | Reactiform Structural Material `85126` | `77804`, `78423` | `77804`, `78423` |
| 85 | Mass Driver Weapons Platform, Small `85128` | `78423`, `84204`, `84210` | `77801`, `77802`, `77804`, `78423` |
| 86 | Mass Driver Weapons Platform `85129` | `78423`, `84204`, `84805` | `77801`, `77802`, `77804`, `78423` |
| 87 | Mass Driver Weapons Platform, Large `85130` | `78423`, `84204`, `84806` | `77801`, `77802`, `77804`, `78423` |
| 88 | Mass Driver Ammo Cartidge `85131` | `77802`, `77804`, `78423` | `77802`, `77804`, `78423` |
| 89 | Advanced Mass Driver Weapon Parts `85132` | `77804`, `78423` | `77804`, `78423` |
| 90 | Forager `85156` | `78423`, `84209`, `84702`, `84703` | `77801`, `77802`, `77804`, `77805`, `78423` |
| 91 | Ant `85157` | `78423`, `84209`, `84702`, `84703` | `77801`, `77802`, `77804`, `77805`, `78423` |
| 92 | Usojnica `85158` | `78423`, `84209`, `84702`, `84703` | `77801`, `77802`, `77804`, `77805`, `78423` |

## Stage 1 candidate for 3767371

The isolated candidate under `_local/nebula-content-conversion/3767371-stage1`
uses the 3767371 seed and includes Clay Pigeon, Light Metal Sheets, Catalytic
Dust, and Unstable Fuel. The added item is the unpublished Clay Pigeon Blueprint
`27039`, with its group, category, and Dogma rank. The other recipe materials and
products use their existing 3767371 definitions.

Use Windows CPython 3.12 and Node 24.11 or later. From the repository root,
prepare a fresh candidate and build the server.

```powershell
$python = './_local/frontier-python312/Scripts/python.exe'
$donor = Resolve-Path '../EveJS-Frontier/clientbuilds/EVE Frontier Phase 4 Closed Alpha - Mod'
$candidate = Join-Path (Get-Location) '_local/nebula-content-conversion/3767371-stage1'
& $python -B tools/frontier-static/prepare-nebula-3712181.py --build 3767371 `
  --candidate $candidate --donor-root $donor
npm run build:server
& ./tools/frontier-static/Start-Nebula3767371.ps1 -CandidateRoot $candidate
```

Use a new candidate directory when repeating preparation. The launcher uses
loopback game port `26310`, HTTP health at `http://127.0.0.1:26312/health`, TLS
gateway port `26313`, and the client's native XMPP port `5222`. Keep those ports
free when starting the candidate. The launcher enables Chemistry and uses the
candidate's own store, configuration, and logs.

The prepared client stage is `stage/3767371` inside the candidate. It has its own
resource cache and an archive receipt bound to the candidate store. To rebuild
and verify it from the exact Windows source, use a new stage and the following
commands from the repository root.

```powershell
$stage = Join-Path $candidate 'stage/3767371'
& ./StageFrontierClient.ps1 -Build 3767371 -SourceRoot 'clientbuilds/EF-3767371-Staging' `
  -StagingBase (Join-Path $candidate 'stage') -NoPatch
& $python -B tools/frontier-client/frontier_windows_client.py patch --staged-root $stage
$nebulaArgs = @('--build', '3767371', '--staged-root', $stage,
  '--catalog', (Join-Path $candidate 'store/nebula-item-evidence.json'), '--type-id', '27039',
  '--recipes', (Join-Path $candidate 'store/nebula-recipe-overlay.json'))
& $python -B tools/frontier-client/patch_3712181_nebula_items.py @nebulaArgs
& $python -B tools/frontier-client/patch_3712181_nebula_items.py @nebulaArgs --check
```

Start the candidate server first. The manual client launch uses a dedicated
settings profile and logs. `PlayFrontier.ps1` requires the checkout's development
CA in the Windows CurrentUser root store. If it is missing, run
`PatchFrontierClientTrust.ps1 -StagedRoot $stage` from your Windows session.

```powershell
& ./PlayFrontier.ps1 -Build 3767371 -StagedRoot $stage -ServerPort 26310 -GatewayPort 26313 `
  -SettingsProfile EveJSFrontierNebula3767371 -LogRoot (Join-Path $candidate 'client-logs')
```

The survey belt uses a separate voxel-mining workflow.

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
