# Plan 3712181 shipyard production and unpublished hulls

Extend the Runner and Mini Berth pilot across the legacy and native Creation fleets. The rollout accounts for all 65 unpublished ship types in the 3712181 catalog. Legacy production can release with the existing conventional fitting once the hull and its delivery route pass. A later fitting conversion keeps the hull’s recipe, exact output type ID and eligible shipyards. The regular Berth’s Creation pool consists of the 11 types with native Creation templates in the retail 3712181 export. [Mini Berth pilot](FRONTIER_UNPUBLISHED_SHIPS_AND_BERTHS_PLAN.md#runner-and-mini-berth-pilot) · [Legacy conversion](FRONTIER_LEGACY_SHIP_CREATION_CONVERSION_PLAN.md)

## Legacy recipe implementation

The 3712181 opt-in admits all 14 historical hull recipes plus Runner. MAUL uses blueprint `1233` at Berth and Heavy Berth with the same inputs, output, duration, caps and content hash. The catalog uses explicit facility and blueprint IDs, so installing a Creation template on a legacy hull preserves its legacy production eligibility. The regular Berth also offers all 11 native Creation recipes. [Shipyard policy](../server/src/services/frontier/localShipyard3712181.ts) · [Canonical recipe lookup](../server/src/services/frontier/industryBlueprints.ts)

Start the 3712181 server with `EVEJS_FRONTIER_LOCAL_SHIPYARD_ENABLED=true` and refresh the Windows stage using `PatchFrontierClientTrust.ps1 -Build 3712181 -StagedRoot <stage-root>`. The staged build menu and Industry view use the server’s facility list, and the dApp uses the same recipe lookup. Each shipyard still follows normal build pack, site, activation and grid checks. Disabling the profile closes placement and new production while retaining paid-run settlement and escrow recovery. [Deployment service](../server/src/services/frontier/deploymentMgrService.ts) · [Windows adapter](../tools/frontier-client/local_shipyard_3712181_adapter.py) · [dApp blueprint catalog](../server/src/_secondary/express/smartIndustryBlueprintApi.ts)

The exact-store integration built and powered all three shipyards. It matched dApp and game recipe hashes, staged the historical inputs, and produced one packaged MAUL at each eligible facility. Both outputs survived disabling the profile and rebuilding the scene. The integration also checked recipe eligibility with simulated legacy fitting conversions and repeated Runner and Reflex delivery. The Windows archive suites verified an upgrade from the original Mini Berth adapter. A fresh-world sourcing and first-hauler check and a live Windows/Sui run remain open. [Server integration](../server/tests/frontier3712181LocalShipyard.test.ts) · [Client archive tests](../tools/frontier-client/test/test_3712181_local_shipyard.py)

## Shipyard tiers

| Shipyard | Completed type | Site type | Activation | Grid energy | Production pool |
| --- | ---: | ---: | ---: | ---: | --- |
| Mini Berth | `88069` | `91705` | 192 s | 100 | Legacy shuttles (`31`) and corvettes (`237`). |
| Berth | `88070` | `91706` | 1,440 s | 200 | Legacy frigates (`25`), destroyers (`420`) and cruisers (`26`), plus the native Creation pool below. |
| Heavy Berth | `88071` | `91707` | 2,880 s | 300 | Legacy cruisers (`26`), combat battlecruisers (`419`) and battleships (`27`). |

Use the exact 3712181 type IDs and original groups to assign the legacy recipes. Each qualified legacy cruiser recipe is available at both Berth and Heavy Berth. Record both facility assignments against the same blueprint and output ID so eligibility survives fitting conversion. Update build and Industry hints to show the shared cruiser capability and the other classes supported by each shipyard. [Construction materials and catalog descriptions](FRONTIER_UNPUBLISHED_SHIPS_AND_BERTHS_PLAN.md#berths-and-shipyards-in-the-catalog) · [Grid costs](../world-contracts/config/assembly-energy.json)

## Shelter delivery

Mini Berth, Berth and Heavy Berth can withdraw packaged products directly to a nearby Shelter `88093` or Heavy Shelter `88094` owned by the same pilot. Select the Shelter as the destination in the Industry output transfer picker. The Shelter must be deployed, online and within 5 km. Its bay checks the combined packaged volume of the stored hulls against the catalog capacity of 120,000 m³ or 3,000,000 m³. All 26 currently enabled packaged outputs fit individually in a regular Shelter. Both conventional and native Creation packages use this inventory route. [Industry inventory contract](FRONTIER_INDUSTRY_INVENTORY.md)

The build menu offers the two Shelters through the 3712181 local shipyard profile for pilots with the appropriate building pack. Use the Shelter’s inventory to move a package into a compatible hold, then assemble it at a station. This delivery path lets a pilot empty the Berth’s output escrow before a hauler arrives. [Deployment service](../server/src/services/frontier/deploymentMgrService.ts) · [Station assembly](../server/src/services/ship/shipService.ts)

The exact-store integration moved paid Runner, MAUL and native Reiver packages from the three shipyard tiers. It checked that rejected transfers preserve escrow, a successful withdrawal credits the Shelter once, and the Reiver can be collected through normal inventory and taken to a station. Heavy Berth’s paid output remained recoverable after disabling new shipyard work. Exact client checks confirmed the existing destination picker and the two build cards. Live Windows and Sui acceptance remains open. [Shipyard integration](../server/tests/frontier3712181LocalShipyard.test.ts) · [Client archive tests](../tools/frontier-client/test/test_3712181_local_shipyard.py)

## Published legacy production

The seven legacy groups contain 75 hull rows, 14 published and 61 unpublished. All 14 published hulls have active recipes under the local opt-in using their 3502403 blueprint IDs, quantities, durations and run limits. MAUL also has a regular Berth assignment alongside its historical Heavy Berth assignment. The live sourcing and delivery checks apply to those recipes. [Historical recipe data](../server/src/services/frontier/industryStaticData.json) · [Current shipyard policy](../server/src/services/frontier/localShipyard3712181.ts)

| Shipyard | Class | Hull type and blueprint |
| --- | --- | --- |
| Mini Berth | Shuttle | Wend `87698` (`1227`). |
| Mini Berth | Corvette | Reflex `87847` (`1009`), Reiver `87848` (`1224`), Recurve `87846` (`1226`), Stride `91106` (`1470`), Carom `91107` (`1471`). |
| Berth | Frigate | LORHA `82426` (`1228`), MCF `81904` (`1229`), HAF `82424` (`1231`), USV `81609` (`1232`), LAI `82425` (`1483`). |
| Berth | Destroyer | TADES `81808` (`1230`). |
| Berth and Heavy Berth | Cruiser | MAUL `82430` (`1233`). |
| Heavy Berth | Battlecruiser | Chumaq `81611` (`1234`). |

All 21 distinct historical input IDs resolve in 3712181 and have recipes in the bundled legacy catalog. The Mini Printer, Heavy Printer, Printer and refineries cover most inputs between them. Target Digital Chemistry also produces Still Knot `88565` and Still Kernel `92483`. Stride and Carom consume unpublished stacks `89978` and `89979`. The historical Mini Printer `87119` lists stack recipes `1031` and `1032`, and the target legacy catalog retains their definitions. Verify the required slices, the full material chain and a usable hauler in a fresh live save. [Historical recipe data](../server/src/services/frontier/industryStaticData.json) · [Target Digital Chemistry catalog](../server/src/services/frontier/data/chemistry3712181.json)

## Unpublished ship rollout

The 3712181 catalog contains 65 unpublished ships. Of those, 61 belong to the seven legacy classes below, two have native Creation templates, and two have other dispositions. Runner `84216` is already in the opt-in Mini Berth catalog. Racetrack Runner `97233` and RASP `98323` are already in the opt-in regular Berth’s native Creation pool. Preserve the catalog’s publication flags and expose production through exact facility and hull IDs. [Catalog audit](FRONTIER_UNPUBLISHED_SHIPS_AND_BERTHS_PLAN.md#hulls-and-production-data) · [Shipyard policy](../server/src/services/frontier/localShipyard3712181.ts) · [Native Creation recipes](../server/src/services/frontier/creationShipyardRecipes3712181.ts)

| Legacy class | Planned shipyards | Count | Enabled or first candidates to qualify | Later audit | Hold for evidence or role review |
| --- | --- | ---: | --- | --- | --- |
| Shuttle | Mini Berth | 7 | Runner `84216` (enabled). Crawler `84213`, Explorer `85036` and `87184`, Forager `85156`, Ant `85157` | | `93244` |
| Corvette | Mini Berth | 5 | Jauv `77799` | | `1233`, `9854`, `9860`, `91158` |
| Frigate | Berth | 24 | Samoskyd-1 `81810`, Usojnica `85158` | `71495`, `72636`, `72637`, `72638`, `72716`, `72732`, `72734`, `72735`, `72736`, `72737`, `77744`, `77745`, `77746`, `84533`, `84534`, `84535`, `84536` | `11019`, `72512`, `81895`, `86368`, `91160` |
| Destroyer | Berth | 3 | Harpia `82427`, Strix `82428` | | `91159` |
| Cruiser | Berth and Heavy Berth | 11 | Klinge `81809`, Anser `81905`, Flegel `82431` | `77747`, `77748`, `77749`, `77777`, `79191`, `83930` | `82429`, `91161` |
| Combat battlecruiser | Heavy Berth | 3 | Axte `82483` | `24702`, `73199` | |
| Battleship | Heavy Berth | 8 | Caruda `81907`, Grus `81906` | `77750`, `77751`, `77752`, `79190` | `85702`, `91157` |

The first candidates have target models, positive mass and movement data, and collision metadata. Start with exact-ID grants in an isolated world to qualify boarding, fitting, cargo, fuel, docking, flight and reconnect. Use both Explorer IDs independently, and distinguish Harpia `82427` from Harpia GI `84534`. Corvette hull `1233` is the Polaris Enigma Frigate type, while blueprint `1233` produces MAUL `82430`. [Target catalog exporter](../tools/frontier-static/export_frontier_catalogs_3693609.py) · [3712181 flight tests](../server/tests/frontier3712181Flight.test.ts)

Reserve the internal test hulls `91157`–`91161`, Testerspheres `86368` and Tumble v1 `93244` for diagnostics during this rollout. Rifter Test `72512` lacks a graphic and usable mass. Dataist Light Cruiser `82429` has zero mass and Feral Mooneater `85702` uses a structure model. Review the role and balance of the three Polaris corvettes, Cockroach `11019` and Steamroach `81895` before qualifying them for player production. Capsule `670` belongs to clone recovery. Modular placeholder `95748` has an invisible model and lacks target Dogma and a Creation template. [Catalog evidence](FRONTIER_UNPUBLISHED_SHIPS_AND_BERTHS_PLAN.md#hulls-and-production-data)

Individual recipes are deferred. When authoring them, record each hull’s exact output ID, eligible facilities, obtainable inputs, quantities, duration and run limits. [Historical recipe data](../server/src/services/frontier/industryStaticData.json)

### Mini Berth qualification for Crawler and Jauv

Crawler and Jauv passed isolated 3712181 server qualification. Both packages transferred through a stock MAUL hold and back to the station hangar, then assembled and boarded under the original item IDs. Both ships accepted their class-specific engines and a full station refuel, flew and stopped at subwarp, and completed outbound and return warp with fuel and capacitor debit. A cold-scene reconnect restored position, fuel and fitted engine, and both ships docked at their origin station. The opt-in shipyards continue to expose their existing recipes while the candidates’ recipes are deferred. [Exact-store qualification](../server/tests/frontier3712181UnpublishedLegacyShips.test.ts)

The installed mesh and SOF assets for both hulls matched their retail index checksums. The target collision bundle contains profiles for both graphics. Exact native menu checks exercised Show Info, Assemble and Make Active for both unpublished types. Live Windows rendering, flight and reconnect remain open. [3712181 source manifest](client-builds/E6C7mc-Stillness-3712181/source-manifest.json) · [Catalog and hull controls](FRONTIER_UNPUBLISHED_SHIPS_AND_BERTHS_PLAN.md#hulls-and-production-data)

| Hull | Graphic ID | Base speed | Cargo | Fuel capacity | Packaged volume | Engine used for qualification |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Crawler `84213` | `27630` | 250 m/s | 440 m³ | 150 m³ | 500 m³ | Embark `77753` |
| Jauv `77799` | `26977` | 290 m/s | 520 m³ | 360 m³ | 20,500 m³ | Sojourn `81846` |

Jauv’s packaged volume uses its catalog volume. A stock conventional MAUL has a 20,800 m³ cargo hold, so it has 300 m³ left after taking one packaged Jauv. Check the hauler’s fitted capacity and clear the required space before the eventual Mini Berth delivery trial. The qualification engines were provisioned for the tests. Historical Industry data assigns Embark to the Assembler and Sojourn to the Assembler, Mini Printer and Field Printer. Prove an ordinary source for compatible engines before release. [Packaging rules](../server/src/services/inventory/itemStore.ts#L185) · [Historical engine recipes](../server/src/services/frontier/industryStaticData.json)

### Berth qualification for Samoskyd-1 and Harpia

Both hulls passed isolated 3712181 server qualification with conventional fitting. They transferred individually through a stock LORHA’s 6,240 m³ cargo hold, then assembled and boarded under their original item IDs. Each fitted and onlined its engine, loaded EU-40 through the station refuel RPC, accelerated and stopped, and warped out and back with fuel and capacitor debit. A cold-scene reconnect restored the original hull, engine, fuel and position, and both ships docked at the origin station. The test checks that neither appears in the shipyard catalogs while recipes are deferred. [Exact-store qualification](../server/tests/frontier3712181UnpublishedLegacyShips.test.ts)

Samoskyd-1 `81810` is a conventional frigate and Harpia `82427` is a conventional destroyer. Harpia GI `84534` is a separate frigate that shares Harpia’s graphic and has its own fitting and handling data. Both Berth candidates have collision profiles in the target bundle, and their installed model assets matched the retail index checksums. Exact native menu checks exercised Show Info, Assemble and Make Active for both unpublished types. [3712181 source manifest](client-builds/E6C7mc-Stillness-3712181/source-manifest.json)

| Hull | Graphic ID | Base speed | Cargo | Fuel capacity | Packaged volume | High / mid / low slots |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Samoskyd-1 `81810` | `27369` | 305 m/s | 5,720 m³ | 300 m³ | 2,500 m³ | 0 / 2 / 4 |
| Harpia `82427` | `27402` | 324 m/s | 3,120 m³ | 1,020 m³ | 5,000 m³ | 3 / 4 / 3 |

Both hulls have one engine slot and accept Velocity CD81 `78490` with refined crude fuel. EU-40 Fuel `78516` has a target Digital Chemistry printer recipe. The engine is unpublished and the historical 3502403 data assigns its recipe to the Assembler. The retail 3712181 Assembler has an empty recipe list. The qualification used provisioned engines. Ordinary engine sourcing and live Windows flight and reconnect remain open. [Historical Industry data](../server/src/services/frontier/industryStaticData.json) · [Target Digital Chemistry catalog](../server/src/services/frontier/data/chemistry3712181.json)

## Native Creation pool at the Berth

Every native Creation template is assigned to the regular Berth, including the larger native models and the role-specific ships. Record this pool by exact retail template IDs. A template added by the legacy conversion uses that hull’s existing legacy production assignments. [Creation template lookup](../server/src/services/frontier/creationStaticData.ts) · [Conversion plan](FRONTIER_LEGACY_SHIP_CREATION_CONVERSION_PLAN.md)

| Hull and type ID | Berth blueprint | Time | Material source |
| --- | ---: | ---: | --- |
| Reiver `97520` | `10097520` | 60 s | Exact bill of materials from depot `96050`. |
| LAI `95276` | `10095276` | 300 s | Exact bill of materials from depot `97511`. |
| EREV `98269` | `10098269` | 1,200 s | Exact bill of materials from depot `98460`. |
| VATRA `98324` | `10098324` | 1,500 s | Exact bill of materials from depot `98461`. |
| RASP `98323` | `10098323` | 1,800 s | Local recipe using 1.5 times EREV’s material quantities. |
| Creation `95968` | `10095968` | 90 s | Local recipe based on Reiver’s four-part frame and the stock production equipment. |
| Refuge Ship `97521` | `10097521` | 120 s | Local recipe based on Reiver’s four-part frame and the stock production equipment. |
| OLD Refuge Ship `95735` | `10095735` | 360 s | Local recipe based on LAI’s 11-part frame and the stock production equipment. |
| Thunderdome Brawler `97231` | `10097231` | 360 s | Local recipe based on the 11-part LAI-family frame and stock R50 propulsion and repair equipment. |
| Thunderdome Ranger `97232` | `10097232` | 360 s | Same local bill of materials as Thunderdome Brawler. |
| Racetrack Runner `97233` | `10097233` | 330 s | Local recipe based on the 11-part LAI-family frame and stock R50 propulsion. |

Local bills of materials for one hull use the following quantities.

| Hull | Structural Plate | Control Board | Signal Wiring | Chamber (Thruster grade) | Heat Frame |
| --- | ---: | ---: | ---: | ---: | ---: |
| RASP | 1,800 | 60 | 360 | 6 | 18 |
| Creation | 45 | 5 | 24 | 1 | 0 |
| Refuge Ship | 60 | 6 | 36 | 1 | 2 |
| OLD Refuge Ship | 360 | 14 | 84 | 2 | 6 |
| Thunderdome Brawler and Ranger, each | 360 | 13 | 78 | 3 | 6 |
| Racetrack Runner | 330 | 12 | 72 | 3 | 5 |

Each recipe has space for one run’s inputs and one packaged hull in output. The Berth uses local production timers and existing Digital Chemistry inputs. The four authored depots remain available through their existing construction route. Mini Berth Runner `84216` keeps its legacy shuttle recipe. [Berth recipes](../server/src/services/frontier/creationShipyardRecipes3712181.ts) · [Authored depot recipes](../server/src/services/frontier/creationShipBuildRecipes3693609.ts) · [Target Digital Chemistry catalog](../server/src/services/frontier/data/chemistry3712181.json)

Withdraw and haul the packaged hull to a station hangar, then use Assemble Ship. First assembly commits the hull and stock fitting in one inventory transaction. A single packaged hull keeps its item ID. Assembling from a stack leaves the remaining packages on the original stack ID and issues a new ID for the assembled hull. Fuel and loose cargo use the ordinary loading and refueling paths. Paid packages and their assembly remain usable after the shipyard opt-in is switched off. [Inventory transactions](../server/src/services/inventory/itemStore.ts) · [Station assembly](../server/src/services/ship/shipService.ts#L1401)

The exact-store integration produced, withdrew and assembled all 11 native hulls and checked their authored stock fittings. Creation, both Refuge Ships, both Thunderdome ships, Racetrack Runner, Reiver and RASP refueled, undocked and flew. The test also covered a partial-stack assembly failure and retry, recovery of a paid RASP job after disabling the profile, completion at all four original depots, and RASP reconnect into a reconstructed scene. Client bytecode checks cover recipe hashes, the four depot cards and the station assembly action. Live Windows and Sui acceptance remains open. [Creation shipyard integration](../server/tests/frontier3712181CreationShipyard.test.ts) · [Exact client checks](../tools/frontier-client/test/test_3712181_local_shipyard.py)

The 3712181 fitting validator still flags older module coordinates on OLD Refuge Ship, Thunderdome Brawler, Thunderdome Ranger and Racetrack Runner. It also flags older hardpoint positions on the Thunderdome and Racetrack hulls. These diagnostics can block refit commits. [Retail template diagnostics](FRONTIER_LEGACY_SHIP_CREATION_CONVERSION_PLAN.md) · [Draft validation](../server/src/services/frontier/creationRuntime.ts)

## Implementation order

1. **Generalize the 3712181 shipyard profile.** Use one versioned catalog for facility, site, exact output ID, blueprint and provenance. Preserve the pilot’s existing IDs, recipe hashes and Mini Berth response shape for existing stages. Project enabled facility and recipe data into the build menu, legacy Industry view and dApp. Check authorization, placement and grid requirements through the existing assembly path. Enforce the exact facility and recipe pair on load, deposits from all inventory sources, start and successor scheduling. Include construction templates and NPC callers in the same policy. [Placement service](../server/src/services/frontier/deploymentMgrService.ts) · [Blueprint lookup](../server/src/services/frontier/industryBlueprints.ts) · [Client adapter](../tools/frontier-client/local_shipyard_3712181_adapter.py) · [dApp blueprint API](../server/src/_secondary/express/smartIndustryBlueprintApi.ts)
2. **Qualify the implemented Mini Berth and Berth legacy recipes.** Use Runner, Wend and Recurve at Mini Berth, and LORHA, TADES and MAUL at Berth, as sourcing and delivery controls before expanding to unpublished candidates. [Production runtime](../server/src/services/frontier/industryProduction.ts)
3. **Qualify shared cruiser delivery and Heavy Berth.** Historical MAUL and Chumaq jobs require about 128,210 m³ and 576,152 m³ of total inputs respectively, at target base volumes. Verify staged deposits fit the per-type escrow caps. MAUL and Chumaq package to 10,000 m³ and 15,000 m³, and a legacy battleship packages to 50,000 m³. LORHA’s authored 6,240 m³ cargo hold cannot collect the first MAUL from either facility. Prove an independently available hold or design an authorized delivery or launch that moves the paid hull exactly once. If using Smart Storage, validate its on-chain capacity calculation for packaged hulls. Use MAUL and Chumaq as Heavy Berth controls. Recheck actual hold capacity when a hauler converts to Creation fitting. [Packaging and volume rules](../server/src/services/inventory/itemStore.ts#L185) · [Withdrawal destinations](../server/src/services/frontier/industryInventoryAccess.ts) · [Smart Storage chain inventory](../server/src/services/frontier/smartStorageUnitRuntime.ts)
4. **Qualify the native Creation pool through the regular Berth.** Complete staged-client acceptance for all 11 recipes. Exercise both production routes and test both Reiver IDs and both LAI IDs side by side. [Creation boarding tests](../server/tests/frontier369CreationBoarding.test.ts) · [Ship assembly](../server/src/services/ship/shipService.ts#L1401)
5. **Qualify the next unpublished legacy hulls by tier.** Start with Crawler and Jauv at Mini Berth, Samoskyd-1 and Harpia at Berth, Flegel at both cruiser shipyards, and Axte at Heavy Berth. Qualify Caruda and Grus for Heavy Berth once a player can collect a 50,000 m³ packaged battleship. Exercise the other named candidates next, then review the remaining variants individually. When recipes are authored, verify sourcing and delivery with an ordinary player before enabling each output. [Unpublished ship roster](#unpublished-ship-rollout) · [Mini Berth integration](../server/tests/frontier3712181LocalShipyard.test.ts)

## Acceptance

- Reconcile all 65 unpublished IDs with the target export and verify that only enabled hulls appear as outputs. Each admitted blueprint specifies its eligible shipyards and exact output ID. Build MAUL `82430` from blueprint `1233` at both Berth and Heavy Berth, and verify Mini rejects it. Verify the regular Berth rejects battlecruiser and battleship recipes and that all 11 native Creation recipes are exclusive to the regular Berth. A converted Reflex uses Mini Berth, and a converted cruiser retains both legacy shipyard assignments. Check the Creation pool against the native retail IDs after each conversion.
- The Windows build menu and Industry view agree with the server on each enabled facility, recipe, cost, output, and content hash. An ordinary player can source the materials, power the shipyard, finish a job, claim the correct hull and fly it. Resolve the fresh-world sourcing and native Sui checks from the Mini Berth pilot in the same rollout.
- Test access denial, unavailable power, full output and cargo, withdrawal retries, and production after client reconnect. Rehearse restart during the long Heavy jobs with a controlled clock. A paid job settles against its stored recipe and credits one output per paid run. Disabling new starts or changing a future recipe still allows the owner to recover escrow and completed hulls. [Production worker coverage](../server/tests/frontierIndustryProductionWorker.test.ts) · [Mini Berth integration](../server/tests/frontier3712181LocalShipyard.test.ts)
- Prove the legacy operations with conventional fitting, then run the same recipe and delivery checks after Reflex converts. Compare exact output identity, one-time template assembly, fitted inventory and two-client presentation. Include the authored depot and ordinary published hull controls in isolated 3712181 server tests and staged Windows acceptance. [Reflex conversion acceptance](FRONTIER_LEGACY_SHIP_CREATION_CONVERSION_PLAN.md)
