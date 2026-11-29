# Smart Assembly production in Stillness 3712181

The five published printers and refineries use Digital Chemistry for all new production, including 180 historical Industry assignments and the existing 431 Chemistry assignments. **Mini Berth, Berth, and Heavy Berth** use Digital Chemistry for new ship production under the 3712181 local shipyard opt-in. The port also moves all 117 **Assembler** recipes to Chemistry and adds all three **Nursery** recipes. **Field Printer** and **Field Refinery** use Chemistry for new jobs and offer both their historical recipes and the complete recipe lists from their Emergency module counterparts. [Retail Chemistry catalog](../server/src/services/frontier/data/chemistry3712181.json) · [Converted recipes](../server/src/services/frontier/data/legacyChemistryBlueprints3712181.json) · [Industry blueprint admission](../server/src/services/frontier/industryBlueprints.ts) · [Shipyard policy](../server/src/services/frontier/localShipyard3712181.ts)

This audit covers the 39 completed assembly types with construction costs in the exact 3712181 export and generated server seed. The retail client **has zero legacy blueprint assignments across all 16 Industry facility rows**. The three blueprint definitions it retains (`1031`, `1032`, `1495`) have no facility links. The legacy counts below come from server-side compatibility data and local shipyard policy. [Assembly roster](FRONTIER_SMART_ASSEMBLY_FITTING_PLAN.md#buildable-assembly-roster) · [Retail source manifest](client-builds/E6C7mc-Stillness-3712181/source-manifest.json) · [Bundled build 3502403 Industry catalog](../server/src/services/frontier/industryStaticData.json)

## New legacy Industry job admission

**Zero Smart Assembly or fitted Creation module types can start a new legacy Industry job on `frontier-3712181`.** The re-audit checked all 39 buildable assembly types, the 49 retail Creation module types, and both local Heavy modules. It found zero admitted blueprints on each roster with the shipyard opt-in both off and on. The server's complete legacy facility registry contains 12 deployed assembly types and two ship-fitted Emergency module types. They all block new work. Other fitted module types lack Industry facility admission, even if their shared behavior advertises an `industry_*` ability. [Facility registry and blueprint gate](../server/src/services/frontier/industryBlueprints.ts) · [Facility and host validation](../server/src/services/frontier/industryRuntime.ts) · [Assembly-fitted abilities](../server/src/services/frontier/smartAssemblyFittingRuntime.ts)

The direct Industry service, Smart Industry dApp, ship Creation abilities, and NPC Industry scheduler all use the same production-start check. An old selected blueprint and its saved hash still identify recovery state. Start and input deposit require an admitted blueprint. The background worker uses the saved recipe to finish the single run already paid for and checks admission again before paying for any successor. An empty new-blueprint list can therefore coexist with a visible saved blueprint and escrow. [Industry RPC](../server/src/services/frontier/industryService.ts) · [dApp start endpoint](../server/src/_secondary/express/smartIndustryEndpoints.ts) · [Creation start bridge](../server/src/services/frontier/creationIndustryAbilityHandlers.ts) · [NPC Industry scheduler](../server/src/space/npc/npcIndustryJobService.ts) · [Production start and settlement](../server/src/services/frontier/industryProduction.ts)

## Emergency module and Nursery cutover

The Emergency modules retain their retail Chemistry recipes and add every historical blueprint with its original inputs, outputs, run time, and batch cap. The Nursery keeps its existing three Shell recipes in Digital Chemistry. [Combined catalog](../server/src/services/frontier/digitalChemistry3712181Catalog.ts) · [Blueprint admission](../server/src/services/frontier/industryBlueprints.ts)

| Facility | Existing Chemistry | Added Chemistry | Total Chemistry | Legacy records for recovery |
| --- | ---: | ---: | ---: | ---: |
| Nursery (`91978`) | 3 | 0 | 3 | 3 |
| Emergency Printer (`95302`) | 31 | 58 | 89 | 58 |
| Emergency Processor (`95486`) | 71 | 22 | 93 | 22 |

The Emergency Printer exposes the same Chemistry recipes on a ship and on supported Smart Assemblies. The Emergency Processor exposes its recipes on ships. Converted Cutting Laser `1512` and Hull Repairer `1515` support optional materials in Chemistry alongside retail recipes `82` and `80`. The Nursery's Aggressive Shell `1475`, Rugged Shell `1476`, and Reaping Shell `1487` use their existing Chemistry definitions. [Creation abilities](../server/src/services/frontier/creationDigitalChemistryAbilities.ts) · [Optional production](FRONTIER_OPTIONAL_PRODUCTION_INPUTS.md)

### Converted Emergency module recipe IDs

- **Emergency Printer** (`95302`) — `1003`, `1007`, `1010`, `1016`, `1033`, `1053`, `1056`, `1115`, `1180`, `1181`, `1191`, `1193`, `1501`, `1502`, `1504`, `1506`, `1507`, `1508`, `1510`, `1511`, `1512`, `1513`, `1515`, `1516`, `1517`, `1518`, `1521`, `1525`, `1526`, `1529`, `1530`, `1553`, `1558`, `1559`, `1560`, `1561`, `1562`, `1563`, `1564`, `1565`, `1573`, `1574`, `1576`, `1577`, `1578`, `1582`, `1583`, `1585`, `1606`, `1607`, `1608`, `1610`, `1611`, `1612`, `1613`, `1614`, `1615`, `1618`. [Historical assignments](../server/src/services/frontier/industryStaticData.json)
- **Emergency Processor** (`95486`) — `1179`, `1182`, `1183`, `1184`, `1185`, `1186`, `1190`, `1192`, `1195`, `1196`, `1197`, `1198`, `1199`, `1200`, `1204`, `1480`, `1481`, `1497`, `1498`, `1499`, `1500`, `1523`. [Historical assignments](../server/src/services/frontier/industryStaticData.json)

Open **Industry recovery** in the active ship's Creation fitting view to recover a fitted Emergency module's legacy jobs. An already-paid run can settle, and the owner can withdraw unused inputs and finished output, including an enhanced Cutting Laser or Hull Repairer. The Nursery's owner panel opens Chemistry. Its legacy recovery remains available to authorized owners through the Smart Industry service. [Creation Industry handlers](../server/src/services/frontier/creationIndustryAbilityHandlers.ts) · [Windows recovery entry](../tools/frontier-client/creation_preset_view_3712181_adapter.py) · [Smart Industry API](../server/src/_secondary/express/smartIndustryBlueprintApi.ts)

## Recovery-only Industry assignments

These 12 deployed types return an empty new Industry blueprint list. The saved blueprint lookup can still resolve the listed records. A run already paid for can finish from its saved recipe. Owners can recover completed outputs and unused escrow, subject to the normal access rules. A saved blueprint selection supplies recovery metadata and cannot start a new run or advance a continuous job to its next run after cutover. [Stored and admitted blueprint lookups](../server/src/services/frontier/industryBlueprints.ts) · [Paid-run completion](../server/src/services/frontier/industryProduction.ts) · [dApp status and blueprint list](../server/src/_secondary/express/smartIndustryBlueprintApi.ts)

| Deployed Smart Assembly | Type ID | Historical Industry assignments | Stored Industry lookup | New Industry jobs |
| --- | ---: | ---: | ---: | ---: |
| Mini Printer | `87119` | 66 | 66 | 0 |
| Printer | `88067` | 32 | 32 | 0 |
| Heavy Printer | `87120` | 21 | 21 | 0 |
| Refinery | `88063` | 38 | 38 | 0 |
| Heavy Refinery | `88064` | 23 | 23 | 0 |
| Field Printer | `87162` | 26 | 26 | 0 |
| Field Refinery | `87161` | 11 | 11 | 0 |
| Assembler | `88068` | 117 | 117 | 0 |
| Mini Berth | `88069` | 6 | 7 | 0 |
| Berth | `88070` | 6 | 18 | 0 |
| Heavy Berth | `88071` | 2 | 2 | 0 |
| Nursery | `91978` | 3 | 3 | 0 |
| **Total** | | **351** | **364** | **0** |

The Berth lookup counts include the 3712181 local shipyard additions, including the Runner on Mini Berth and the shared MAUL and eleven Creation hull recipes on Berth. `EVEJS_FRONTIER_LOCAL_SHIPYARD_ENABLED` controls Chemistry starts. The deployment catalog allows Berth construction with either flag value. New Industry jobs stay disabled on all three Berth types. Shelter `88093` and Heavy Shelter `88094` can receive recovered ship packages from Berth escrow. They have no recipe assignments of their own. [Deployment catalog](FRONTIER_SMART_ASSEMBLY_FITTING_PLAN.md#in-game-deployment-catalog) · [Shipyard policy](../server/src/services/frontier/localShipyard3712181.ts) · [Shelter inventory access](../server/src/services/frontier/shelterInventoryRuntime.ts)

### Deployed assembly recovery

- **Paid run and status.** The Industry worker resumes persisted jobs after server restart. It can finish the run already paid for and keep it available for retry if output escrow is full. An authorized Industry client can read the saved lane and blueprint, discontinue after the paid run, and withdraw unused input and finished output separately. The Nursery uses this same path. [Industry worker](../server/src/services/frontier/industryProductionWorker.ts) · [Industry RPC](../server/src/services/frontier/industryService.ts)
- **Smart Industry dApp.** Where the facility is available in Smart Industry, the owner can read saved status and transfer input or output rows into eligible nearby storage. **Empty active blueprint** transfers both sides of a stopped lane to eligible storage in one operation. The facility and destination still enforce ownership, range, storage rules, and capacity. [dApp transfer](../server/src/_secondary/express/smartIndustryStorageApi.ts) · [Empty blueprint operation](../server/src/_secondary/express/smartIndustryBlueprintApi.ts) · [Withdrawal validation](../server/src/services/frontier/industryRuntime.ts)
- **Berth ship delivery.** The owner can withdraw packaged hulls from a Berth's legacy output escrow directly into an eligible Shelter or Heavy Shelter cargo bay. Both sides enforce access and inventory capacity. [Berth withdrawal rules](../server/src/services/frontier/industryRuntime.ts) · [Shelter cargo access](../server/src/services/frontier/shelterInventoryRuntime.ts)

### Ship-fitted Emergency module recovery

The saved Industry lookup still resolves 58 blueprint assignments for the Emergency Printer `95302` and 22 for the Emergency Processor `95486`. In the active ship's Creation fitting view, open **Industry recovery** beside **Hardpoints** and select the module's tab. The fitted module can be offline. The view displays the saved blueprint and job status, offers Discontinue while the job is running, and permits withdrawal of inputs and outputs to an eligible inventory. In space, the existing jettison actions remain available under their normal rules. Enhanced outputs can be selected by item through **Find modified outputs** and **Withdraw selected output**. Their saved properties and item identity are preserved. An active job or uncleared escrow blocks unfit. [Windows recovery entry](../tools/frontier-client/creation_preset_view_3712181_adapter.py) · [Recovery controls](../tools/frontier-client/optional_production_3712181_adapter.py) · [Creation Industry abilities](../server/src/services/frontier/creationIndustryAbilityHandlers.ts) · [Unfit guard](../server/src/services/frontier/creationRuntime.ts)

The ship-fitted legacy recovery paths require the owner's active ship and its actual installed module. When docked, Industry withdrawal targets an eligible hold on that ship. Emergency Printers installed on Smart Assemblies expose the fitted Chemistry panel. The standard and Heavy fitted production types have no legacy Industry records. [Ship-host access](../server/src/services/frontier/industryRuntime.ts) · [Destination policy](../server/src/services/frontier/industryInventoryAccess.ts) · [Assembly-fitted abilities](../server/src/services/frontier/smartAssemblyFittingRuntime.ts)

## Published production assemblies

| Assembly | Type ID | Retail Chemistry | Converted Industry | Total Chemistry | Fitted Digital Chemistry module |
| --- | ---: | ---: | ---: | ---: | --- |
| Mini Printer | `87119` | 81 | 66 | 147 | Emergency Printer `95302` |
| Printer | `88067` | 93 | 32 | 125 | Printer `97517` |
| Heavy Printer | `87120` | 127 | 21 | 148 | Printer `97517` or Heavy Printer `190000002` |
| Refinery | `88063` | 65 | 38 | 103 | Refinery `97518` |
| Heavy Refinery | `88064` | 65 | 23 | 88 | Refinery `97518` or Heavy Processor `190000003` |

The 180 historical assignments represent 138 distinct recipes. Converted recipes keep their Industry IDs, exact ingredients, output types, quantities, and run times. Their batch caps use the lower historical escrow limit. Retail recipe definitions, property transforms, and caps stay on the same facilities. A converted recipe and a retail recipe that make the same item can both appear in the picker under separate recipe IDs. [Retail Chemistry catalog](../server/src/services/frontier/data/chemistry3712181.json) · [Historical blueprints](../server/src/services/frontier/industryStaticData.json) · [Combined catalog](../server/src/services/frontier/digitalChemistry3712181Catalog.ts)

Already-paid Industry runs finish through the legacy service. Owners can withdraw their outputs and unused escrow, including through the Smart Industry dApp where their facility is registered. For new Mini Printer jobs, the converted Cutting Laser `1512` and Hull Repairer `1515` support optional materials through Chemistry. [Industry recovery](../server/src/services/frontier/industryBlueprints.ts) · [dApp blueprint lookup](../server/src/_secondary/express/smartIndustryBlueprintApi.ts) · [Optional production](FRONTIER_OPTIONAL_PRODUCTION_INPUTS.md)

## Standard fitted Printer and Refinery

The fitted Printer and Refinery have no direct legacy blueprint assignments. Each now offers the historical recipes of its standard deployed counterpart alongside its retail Chemistry recipes. [Fitted recipe mapping](../server/src/services/frontier/data/fittedChemistryLegacyFacilities3712181.json) · [Combined catalog](../server/src/services/frontier/digitalChemistry3712181Catalog.ts)

| Fitted Creation module | Type ID | Historical source | Retail Chemistry | Converted Industry | Total Chemistry |
| --- | ---: | --- | ---: | ---: | ---: |
| Printer | `97517` | Printer `88067` | 69 | 32 | 101 |
| Refinery/Processor | `97518` | Refinery `88063` | 27 | 38 | 65 |

The standard fitted modules use standard batch caps for recipes shared with a Heavy tier. Existing paid fitted Chemistry jobs continue from their saved plans. Paid Industry jobs on the original deployed facilities remain recoverable through Industry. [Fitted production tests](../server/tests/frontierDigitalChemistry3712181FittedFacilities.test.ts) · [Paid Chemistry job tests](../server/tests/frontierDigitalChemistry3712181Jobs.test.ts) · [Industry recovery tests](../server/tests/frontierIndustryProduction.test.ts) · [Windows catalog patch](../tools/frontier-client/patch_3712181_legacy_chemistry.py)

## Fitted Heavy Printer and Heavy Processor

| Fitted Creation module | Type ID | Historical source | Digital Chemistry recipes |
| --- | ---: | --- | ---: |
| Heavy Printer | `190000002` | Heavy Printer `87120` | 21 |
| Heavy Processor | `190000003` | Heavy Refinery `88064` | 23 |

Each fitted module uses its deployed counterpart's historical recipe IDs, ingredients, products, durations, and Heavy batch caps. For example, the fitted Heavy Printer can run up to 116 batches of SOF-80 Fuel `1033`, and the fitted Heavy Processor can run up to 998 batches of corpse reprocessing recipe `1194`. The fitted modules run their own jobs. The deployed facilities keep their complete Chemistry catalogs and their existing Industry recovery path for paid jobs and escrow. [Heavy module definitions](../server/src/services/frontier/data/heavyCreationModules3712181.json) · [Heavy fitting and production tests](../server/tests/frontierHeavyCreationModules3712181.test.ts) · [Industry recovery tests](../server/tests/frontierIndustryProduction.test.ts)

## Unpublished production assemblies

| Assembly | Type ID | Stored Industry lookup | Availability on 3712181 |
| --- | ---: | ---: | --- |
| Mini Berth | `88069` | 7 | Digital Chemistry opt-in. Six historical recipes plus Runner. |
| Berth | `88070` | 18 | Digital Chemistry opt-in. Seven historical recipes plus eleven native Creation hull recipes. |
| Heavy Berth | `88071` | 2 | Digital Chemistry opt-in. MAUL and Chumaq. |
| Field Refinery | `87161` | 11 | 97 Digital Chemistry recipes. All 93 Emergency Processor recipes plus four Field-only recipes. |
| Field Printer | `87162` | 26 | 99 Digital Chemistry recipes. All 89 Emergency Printer recipes plus ten Field-only recipes. |
| Assembler | `88068` | 117 | All 117 recipes use Digital Chemistry for new runs. Historical blueprint records support Industry job and escrow recovery. |
| Nursery | `91978` | 3 | All three Shell recipes use Digital Chemistry for new runs. Industry retains paid-job and escrow recovery. |

All seven have zero assignments in the retail Digital Chemistry catalog. Their published status and building rules come from the existing deployment policy. For migrated assemblies, the historical Industry records support recovery. Fresh player placement and material sourcing for the four non-shipyard facilities still need live verification. [Construction definitions](../server/src/services/frontier/deploymentRuntime.ts) · [Industry blueprint admission](../server/src/services/frontier/industryBlueprints.ts)

`EVEJS_FRONTIER_LOCAL_SHIPYARD_ENABLED=true` enables new Berth Chemistry jobs on 3712181. There are **26 distinct ship recipes across 27 assignments** because MAUL `1233` is shared by Berth and Heavy Berth. The stage loads the same ingredients, output IDs, durations, and batch caps as the server. Disabling the opt-in preserves paid Chemistry jobs. Already-paid Industry runs and escrow can still be recovered through the legacy workflow. [Shared shipyard catalog](../server/src/services/frontier/data/localShipyardBlueprints3712181.json) · [Windows Chemistry adapter](../tools/frontier-client/patch_3712181_legacy_chemistry.py) · [Shipyard and delivery plan](FRONTIER_3712181_SHIPYARD_PRODUCTION_PLAN.md)

The Mini Berth's Stride and Carom recipes consume stacks `89978` and `89979`. The local Mini Printer makes them through converted recipes `1031` and `1032` using the original Stack Slices `89980`–`89989`. Fresh-world sourcing for those slices remains open. [Historical blueprint data](../server/src/services/frontier/industryStaticData.json) · [Combined catalog](../server/src/services/frontier/digitalChemistry3712181Catalog.ts) · [Shipyard material sourcing](FRONTIER_3712181_SHIPYARD_PRODUCTION_PLAN.md#published-legacy-production)

## Field Printer and Field Refinery conversion

The owner opens Digital Chemistry directly on either online Field assembly. Each portable has one job lane and uses eligible nearby inventories. Each offers the complete recipe list of its Emergency counterpart, including the newly converted recipes. The Field assembly keeps its existing batch cap on recipes it shared with the module. [Module equivalents](../server/src/services/frontier/data/fieldChemistryEquivalentFacilities3712181.json) · [Chemistry access](../server/src/services/frontier/digitalChemistry3712181Access.ts) · [Windows catalog adapter](../tools/frontier-client/patch_3712181_legacy_chemistry.py)

The 37 historical recipes keep their ingredients, outputs, and run times. Historical neotype outputs use the type's default properties. Shared IDs such as Cargo Grid II `1100` use one definition with a separate cap for each facility. The Field Printer's converted Cutting Laser `1512` and Hull Repairer `1515` still accept optional inputs. Industry finishes already-paid runs and permits recovery of their products and unused escrow. [Historical blueprints](../server/src/services/frontier/industryStaticData.json) · [Optional production](FRONTIER_OPTIONAL_PRODUCTION_INPUTS.md) · [Legacy Industry recovery test](../server/tests/frontierIndustryProduction.test.ts)

## Assembler and Nursery conversion

The local Chemistry catalog derives the ingredients, quantities, exact output types, and per-run durations from the original Industry blueprints. All 117 Assembler and three Nursery Chemistry recipe IDs match the original blueprint IDs. The batch cap is the lower of the two historical escrow limits. Engines, Shells, and the other non-neotype products withdraw as ordinary inventory stacks. [Full recipe list](../server/src/services/frontier/data/legacyChemistryBlueprints3712181.json) · [Server catalog](../server/src/services/frontier/digitalChemistry3712181Catalog.ts) · [Historical blueprints](../server/src/services/frontier/industryStaticData.json)

The table includes the four engines used by the shipyard rollout, the Crude Extractor, and the Nursery's three Shells.

| Facility | Product | Recipe ID | Output type | Seconds per run | Batch cap |
| --- | --- | ---: | ---: | ---: | ---: |
| Assembler | Sojourn | `1011` | `81846` | 39 | 84 |
| Assembler | Velocity CD82 | `1102` | `78502` | 1,883 | 10 |
| Assembler | Crude Extractor | `1115` | `95503` | 120 | 29 |
| Assembler | Embark | `1175` | `77753` | 89 | 37 |
| Assembler | Velocity CD81 | `1176` | `78490` | 825 | 19 |
| Nursery | Aggressive Shell | `1475` | `91967` | 46,400 | 50 |
| Nursery | Rugged Shell | `1476` | `91968` | 37,100 | 50 |
| Nursery | Reaping Shell | `1487` | `91749` | 50,800 | 50 |

Crude Extractor `1115` keeps its historical ingredients and produces a Chemistry variant with the type's default properties. Retail recipe `102` remains available at its existing facilities with its own ingredients and property transforms. [Retail Chemistry catalog](../server/src/services/frontier/data/chemistry3712181.json) · [Server catalog](../server/src/services/frontier/digitalChemistry3712181Catalog.ts)

The 3712181 Windows stage upgrade loads the matching recipe definitions in the owner panels of existing unpublished Assembler and Nursery assemblies. For either assembly with a paid legacy run, Industry finishes that run and leaves the remaining escrow available for withdrawal. Owners can access the legacy recovery workflow through the Smart Industry dApp where the facility is registered. [Windows adapter](../tools/frontier-client/patch_3712181_legacy_chemistry.py) · [Industry admission](../server/src/services/frontier/industryBlueprints.ts) · [Industry dApp lookup](../server/src/_secondary/express/smartIndustryBlueprintApi.ts)

## Assemblies with fitted Digital Chemistry only

Eight published assemblies can run the 89 recipes of a fitted, powered **Emergency Printer** (`95302`) through Creation's `digital_chemistry_*` abilities. The job belongs to the fitted module and requires the assembly to be online. [Fitting layouts](../server/src/services/frontier/smartAssemblyLayouts.ts) · [Creation abilities](../server/src/services/frontier/creationDigitalChemistryAbilities.ts) · [Chemistry access](../server/src/services/frontier/digitalChemistry3712181Access.ts)

| Assembly | Type ID | Assembly | Type ID |
| --- | ---: | --- | ---: |
| Field Storage | `87566` | Relay | `90184` |
| Mini Storage | `88082` | Storage | `88083` |
| Heavy Storage | `77917` | Refuge | `87160` |
| Nest | `91871` | Network Node | `88092` |

On the Mini Printer, a powered Emergency Printer can also add one built-in Chemistry lane while keeping its own fitted jobs. [Assembly fitting workflow](FRONTIER_CREATION_PRESETS.md#mini-printer-fittings) · [Chemistry lane integration test](../server/tests/frontierDigitalChemistry3712181AssemblyLane.test.ts)

## Assemblies without a production route

These 19 types have neither built-in recipe assignments nor a supported fitted production module. Shelter and Heavy Shelter can receive packaged ships from nearby Chemistry shipyards and recover packages from legacy Industry escrow. The 17 published utility and combat layouts accept the Structural Brace. [Assembly fitting layouts](../server/src/services/frontier/smartAssemblyLayouts.ts) · [Shelter delivery](FRONTIER_3712181_SHIPYARD_PRODUCTION_PLAN.md#shelter-delivery)

| Assemblies | Type IDs |
| --- | --- |
| Mini Gate, Heavy Gate | `88086`, `84955` |
| Mini Catapult, Heavy Catapult | `95627`, `95677` |
| Mini Turret, Turret, Heavy Turret | `92279`, `92401`, `92404` |
| Monolith 1, Monolith 2 | `88098`, `88099` |
| Wall 1, Wall 2 | `88100`, `88101` |
| SEER I, SEER II | `89775`, `89776` |
| HARBINGER I, HARBINGER II | `89777`, `89778` |
| RAINMAKER I, RAINMAKER II | `89780`, `89779` |
| Shelter, Heavy Shelter | `88093`, `88094` |

## Verification

Run `npm run frontier:catalogs-3712181` to export the exact client tables. Join `types.jsonl` and `spaceComponentsByType.jsonl` by `_key` for the assembly roster. Count each facility's `blueprints` in `frontierIndustryFacilities.jsonl` for retail Industry, then compare against the server's bundled Industry catalog, local Berth policy, and Chemistry `facilities` map. Each count in the tables is a facility assignment count. [Catalog exporter](../tools/frontier-static/export_frontier_catalogs_3693609.py) · [Chemistry exporter](../tools/frontier-static/export_chemistry_3712181.py)

The re-audit checked 304 known legacy and local Berth recipe IDs against each of the 90 assembly and module types under both Berth flag settings. It verified stored lookups and denied new admission for saved lane-one or lane-two selections. The exact-seed tests covered replay of paid Industry runs, escrow withdrawal and emptying, and normal paid Chemistry recovery from frozen plans. [Industry production tests](../server/tests/frontierIndustryProduction.test.ts) · [Ship-fitted Industry tests](../server/tests/frontierCreationIndustryAbilities.test.ts) · [Escrow inventory tests](../server/tests/frontierIndustryInventory.test.ts) · [Paid Chemistry jobs](../server/tests/frontierDigitalChemistry3712181Jobs.test.ts)

The Windows recovery controls were verified offline. During the November 29, 2026 re-audit, `clientbuilds/EF-Staging-3712181/code.ccp` reported `outdated` for Creation Presets and `source` for the legacy Chemistry and optional-production patches. That archive predates the documented recovery controls and needs the current 3712181 patch before live use. [Windows stage refresh](FRONTIER_BUILD_3712181_PORT_PLAN.md#digital-chemistry) · [Windows recovery tests](../tools/frontier-client/test/test_3712181_creation_presets.py)

Compare `listBlueprintsForFacility` and `getStoredBlueprintForFacility` to check new Industry admission and paid-run recovery independently. Test both Berth opt-in modes when auditing the full roster. Fitted Emergency recovery uses the 3712181 Refuge Ship template, which supplies both modules in its stock fit. [Legacy admission and lookup](../server/src/services/frontier/industryBlueprints.ts) · [Creation Industry tests](../server/tests/frontierCreationIndustryAbilities.test.ts)

The exact-seed server tests compare all 180 historical assignments on the published facilities with their legacy definitions and verify their retail assignments and caps. Separate tests exercise historical and Emergency recipes on both portable facilities, all 27 Berth assignments, and paid Industry recovery. The Windows tests use offline archives. Live Windows gameplay remains open for the conversion. [Published facility tests](../server/tests/frontierDigitalChemistry3712181PublishedFacilities.test.ts) · [Industry tests](../server/tests/frontierIndustryProduction.test.ts) · [Shipyard delivery test](../server/tests/frontierDigitalChemistry3712181ShipyardDelivery.test.ts) · [Field facility tests](../server/tests/frontierDigitalChemistry3712181FieldFacilities.test.ts) · [Windows conversion tests](../tools/frontier-client/test/test_3712181_legacy_chemistry.py)
