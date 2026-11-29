# Plan the remaining 3712181 shipyard production

Extend the Runner and Mini Berth pilot to the remaining legacy hulls and the native Creation fleet. Legacy production can go live as soon as each recipe and delivery route passes with the existing conventional hull. The fitting conversion can proceed on its own schedule. A hull converted from legacy fitting keeps its original recipe, output type ID and assigned tier. The regular Berth’s Creation pool consists of the 11 types with native Creation templates in the retail 3712181 export. [Mini Berth pilot](FRONTIER_UNPUBLISHED_SHIPS_AND_BERTHS_PLAN.md#runner-and-mini-berth-pilot) · [Legacy conversion](FRONTIER_LEGACY_SHIP_CREATION_CONVERSION_PLAN.md)

## Shipyard tiers

| Shipyard | Completed type | Site type | Activation | Grid energy | Production pool |
| --- | ---: | ---: | ---: | ---: | --- |
| Mini Berth | `88069` | `91705` | 192 s | 100 | Legacy shuttles (`31`) and corvettes (`237`). |
| Berth | `88070` | `91706` | 1,440 s | 200 | Legacy frigates (`25`) and destroyers (`420`), plus the native Creation pool below. |
| Heavy Berth | `88071` | `91707` | 2,880 s | 300 | Legacy cruisers (`26`), combat battlecruisers (`419`) and battleships (`27`). |

Use the exact 3712181 type IDs and original groups to assign the legacy recipes. Keep those assignments explicit in the recipe catalog through future fitting changes. The retail description of the regular Berth includes cruisers. The local production rule assigns cruisers to the Heavy Berth. Update the applicable build and Industry hints to show the effective rules while retaining the original catalog text. [Construction materials and catalog descriptions](FRONTIER_UNPUBLISHED_SHIPS_AND_BERTHS_PLAN.md#berths-and-shipyards-in-the-catalog) · [Grid costs](../world-contracts/config/assembly-energy.json)

## Published legacy production

The seven legacy groups contain 75 hull rows, 14 published and 61 unpublished. The 14 historical 3502403 shipyard recipes already match the target tiers. Starter rollout can use these exact IDs and donor quantities, durations, and run limits after validating their material chains and delivery. The local pilot already implements Runner and the Reflex control. There are 13 other historical recipes to qualify. [Historical recipe data](../server/src/services/frontier/industryStaticData.json) · [Current pilot policy](../server/src/services/frontier/localShipyard3712181.ts)

| Shipyard | Class | Hull type and blueprint |
| --- | --- | --- |
| Mini Berth | Shuttle | Wend `87698` (`1227`). The unpublished Runner `84216` pilot uses local blueprint `10084216`. |
| Mini Berth | Corvette | Reflex `87847` (`1009`), Reiver `87848` (`1224`), Recurve `87846` (`1226`), Stride `91106` (`1470`), Carom `91107` (`1471`). |
| Berth | Frigate | LORHA `82426` (`1228`), MCF `81904` (`1229`), HAF `82424` (`1231`), USV `81609` (`1232`), LAI `82425` (`1483`). |
| Berth | Destroyer | TADES `81808` (`1230`). |
| Heavy Berth | Cruiser | MAUL `82430` (`1233`). |
| Heavy Berth | Battlecruiser | Chumaq `81611` (`1234`). |
| Heavy Berth | Battleship | The target catalog has eight unpublished legacy battleship records. The first released hull needs a locally authored recipe after qualification. |

Trace all 21 distinct historical inputs to obtainable sources. Every ID resolves in 3712181. Target Digital Chemistry produces Still Knot `88565` and Still Kernel `92483` among those inputs. The other inputs require verified sourcing from their own routes. In particular, Stride and Carom consume unpublished stacks `89978` and `89979`. The target legacy catalog retains corresponding stack blueprint definitions `1031` and `1032` with empty facility assignments. Verify slice availability and an authorized facility or defer those two recipes until the chain works. [Historical recipe data](../server/src/services/frontier/industryStaticData.json) · [Target Digital Chemistry catalog](../server/src/services/frontier/data/chemistry3712181.json)

## Unpublished legacy roster

The first candidates below have enough target data to justify exact-build testing. Author a local blueprint per qualified hull with an explicit facility, input source, cost, duration, run limits, and output ID. The audit column accounts for the other legacy IDs in these seven groups. A catalog row stays in qualification until its model, flight, fitting, and acquisition work for an ordinary player. [Target catalog exporter](../tools/frontier-static/export_frontier_catalogs_3693609.py) · [Unpublished hull controls](FRONTIER_UNPUBLISHED_SHIPS_AND_BERTHS_PLAN.md#hulls-and-production-data)

| Class | Unpublished count | Pilot or first candidates | Other IDs to audit |
| --- | ---: | --- | --- |
| Shuttle | 7 | Runner `84216` (pilot), Crawler `84213`, Explorer `85036` and `87184`, Forager `85156`, Ant `85157` | `93244` |
| Corvette | 5 | Jauv `77799` | `1233`, `9854`, `9860`, `91158` |
| Frigate | 24 | Samoskyd-1 `81810`, Usojnica `85158` | `11019`, `71495`, `72512`, `72636`, `72637`, `72638`, `72716`, `72732`, `72734`, `72735`, `72736`, `72737`, `77744`, `77745`, `77746`, `81895`, `84533`, `84534`, `84535`, `84536`, `86368`, `91160` |
| Destroyer | 3 | Harpia `82427`, Strix `82428` | `91159` |
| Cruiser | 11 | Klinge `81809`, Anser `81905`, Flegel `82431` | `77747`, `77748`, `77749`, `77777`, `79191`, `82429`, `83930`, `91161` |
| Battlecruiser | 3 | Axte `82483` | `24702`, `73199` |
| Battleship | 8 | Caruda `81907`, Grus `81906` | `77750`, `77751`, `77752`, `79190`, `85702`, `91157` |

Keep exact identities for the two Explorers and for Harpia `82427` versus Harpia GI `84534`. The catalog describes `91157`–`91161` as internal test ships. Rifter Test `72512` lacks a graphic and usable mass, Dataist Light Cruiser `82429` has zero mass, and Feral Mooneater `85702` uses a structure model. Those rows need separate evidence before they qualify for production. Capsule `670` uses the clone and recovery lane. The template-less Modular placeholder `95748` has no authored Creation ship to produce. [Catalog evidence and ship data](FRONTIER_UNPUBLISHED_SHIPS_AND_BERTHS_PLAN.md#hulls-and-production-data)

## Native Creation pool at the Berth

Every native Creation template is assigned to the regular Berth, including the larger native models and the role-specific ships. Record this pool by exact retail template IDs. A template added by the legacy conversion uses that hull’s existing legacy production assignment. [Creation template lookup](../server/src/services/frontier/creationStaticData.ts) · [Conversion plan](FRONTIER_LEGACY_SHIP_CREATION_CONVERSION_PLAN.md)

| Hull and type ID | Recipe source and qualification |
| --- | --- |
| Reiver `97520` | First Berth Creation candidate. Use the authored depot bill of materials for site `96050` as the initial cost reference. |
| LAI `95276` | Use depot `97511` as the initial cost reference. |
| EREV `98269` | Use depot `98460` as the initial cost reference. |
| VATRA `98324` | Use depot `98461` as the initial cost reference. |
| Creation `95968` | Define the base hull’s local recipe and qualify its stock layout and flight. |
| Refuge Ship `97521` | Define a local recipe and verify its role and loadout. |
| OLD Refuge Ship `95735` | Define a local recipe after reconciling the stock layout diagnostics and verifying the clone-recovery role. |
| Thunderdome Brawler `97231` and Thunderdome Ranger `97232` | Define local recipes after verifying the event loadouts, actions, and layout diagnostics. |
| Racetrack Runner `97233` | Define a local recipe after qualifying the unpublished template and its layout. Mini Berth Runner `84216` keeps its legacy shuttle recipe. |
| RASP `98323` | Define a local recipe after verifying the unpublished stock loadout, fitting, and flight. |

Give each Berth job its own Industry blueprint ID, duration and run caps. Use the four authored depots as cost evidence and keep player access to native depot construction. For the Berth path, pay and settle through Industry with the exact packaged hull as output. On first assembly, materialize the selected hull’s validated stock template and modules using the same atomic inventory boundary as the authored depot. Verify packaging, full and partial stacks, slot or layout failures, retries, and saved template revisions. New assemblies and separately migrated legacy ships need the same exact-type, one-time initialization checks. [Authored depot recipes](../server/src/services/frontier/creationShipBuildRecipes3693609.ts) · [Depot completion](../server/src/services/frontier/deploymentRuntime.ts#L3950) · [Inventory production and assembly](../server/src/services/inventory/itemStore.ts#L4052)

## Implementation order

1. **Generalize the 3712181 shipyard profile.** Use one versioned catalog for facility, site, exact output ID, blueprint and provenance. Preserve the pilot’s existing IDs, recipe hashes and Mini Berth response shape for existing stages. Project enabled facility and recipe data into the build menu, legacy Industry view and dApp. Check authorization, placement and grid requirements through the existing assembly path. Enforce the exact facility and recipe pair on load, deposits from all inventory sources, start and successor scheduling. Include construction templates and NPC callers in the same policy. [Placement service](../server/src/services/frontier/deploymentMgrService.ts) · [Blueprint lookup](../server/src/services/frontier/industryBlueprints.ts) · [Client adapter](../tools/frontier-client/local_shipyard_3712181_adapter.py) · [dApp blueprint API](../server/src/_secondary/express/smartIndustryBlueprintApi.ts)
2. **Release the Mini Berth and Berth legacy recipes.** Start with Wend and Recurve at Mini Berth. Use LORHA and TADES to qualify Berth’s frigate and destroyer lanes. Release remaining historical recipes as their inputs and delivery paths pass. Add qualified unpublished hulls in the same tiers. The legacy fitting templates can arrive before or after these recipes. [Production runtime](../server/src/services/frontier/industryProduction.ts)
3. **Qualify and release Heavy Berth.** Historical MAUL and Chumaq jobs require about 128,210 m³ and 576,152 m³ of total inputs respectively, at target base volumes. Verify staged deposits fit the per-type escrow caps and an attainable pre-Heavy hauler can collect the result. MAUL and Chumaq package to 10,000 m³ and 15,000 m³, while a legacy battleship packages to 50,000 m³. LORHA’s authored 6,240 m³ cargo hold cannot collect the first MAUL directly. Prove an independently available hold or design an authorized delivery or launch that moves the paid hull exactly once. If using Smart Storage, validate its on-chain capacity calculation for packaged hulls. Release the MAUL and Chumaq controls before adding the first qualified unpublished battleship. Recheck actual hold capacity when the hauler converts to Creation fitting. [Packaging and volume rules](../server/src/services/inventory/itemStore.ts#L185) · [Withdrawal destinations](../server/src/services/frontier/industryInventoryAccess.ts) · [Smart Storage chain inventory](../server/src/services/frontier/smartStorageUnitRuntime.ts)
4. **Release the native Creation pool through the regular Berth.** Prove native Reiver production, withdrawal, first assembly, fitting, boarding and reconnect before adding LAI, EREV and VATRA. Qualify the other seven templates and their recipes individually. Keep the depot route working and test both Reiver IDs and both LAI IDs side by side. [Creation boarding tests](../server/tests/frontier369CreationBoarding.test.ts) · [Ship assembly](../server/src/services/ship/shipService.ts#L1399)

## Acceptance

- The generated roster accounts for 75 legacy class rows and 11 native Creation templates. Every admitted blueprint has one explicit shipyard assignment and exact output ID. Verify a legacy cruiser is rejected at Berth, a native Creation is rejected at Heavy and Mini, and a converted Reflex remains available at Mini and absent from Berth’s Creation list. Test another configured legacy hull after its conversion to exercise the same rule at a different tier.
- The Windows build menu and Industry view agree with the server on each enabled facility, recipe, cost, output, and content hash. An ordinary player can source the materials, power the shipyard, finish a job, claim the correct hull and fly it. Resolve the fresh-world sourcing and native Sui checks from the Mini Berth pilot in the same rollout.
- Test access denial, unavailable power, full output and cargo, withdrawal retries, and production after client reconnect. Rehearse restart during the long Heavy jobs with a controlled clock. A paid job settles against its stored recipe and credits one output per paid run. Disabling new starts or changing a future recipe still allows the owner to recover escrow and completed hulls. [Production worker coverage](../server/tests/frontierIndustryProductionWorker.test.ts) · [Mini Berth integration](../server/tests/frontier3712181LocalShipyard.test.ts)
- Prove the legacy operations with conventional fitting, then run the same recipe and delivery checks after Reflex converts. Compare exact output identity, one-time template assembly, fitted inventory and two-client presentation. Include the authored depot and ordinary published hull controls in isolated 3712181 server tests and staged Windows acceptance. [Reflex conversion acceptance](FRONTIER_LEGACY_SHIP_CREATION_CONVERSION_PLAN.md)
