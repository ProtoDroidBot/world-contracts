# Smart Assembly production in Stillness 3712181

Digital Chemistry is the built-in production system for the five published printers and refineries. EveJS also accepts legacy Smart Industry blueprints on those five. **Mini Berth, Berth, and Heavy Berth** use Digital Chemistry for all new ship production under the 3712181 local shipyard opt-in. The port also moves all 117 **Assembler** recipes to Digital Chemistry and adds all three **Nursery** recipes. Field Refinery and Field Printer retain legacy Industry production. [Retail Chemistry catalog](../server/src/services/frontier/data/chemistry3712181.json) · [Converted recipes](../server/src/services/frontier/data/legacyChemistryBlueprints3712181.json) · [Industry blueprint admission](../server/src/services/frontier/industryBlueprints.ts) · [Shipyard policy](../server/src/services/frontier/localShipyard3712181.ts)

This audit covers the 39 completed assembly types with construction costs in the exact 3712181 export and generated server seed. The retail client **has zero legacy blueprint assignments across all 16 Industry facility rows**. The three blueprint definitions it retains (`1031`, `1032`, `1495`) have no facility links. The legacy counts below come from server-side compatibility data and local shipyard policy. [Assembly roster](FRONTIER_SMART_ASSEMBLY_FITTING_PLAN.md#buildable-assembly-roster) · [Retail source manifest](client-builds/E6C7mc-Stillness-3712181/source-manifest.json) · [Bundled build 3502403 Industry catalog](../server/src/services/frontier/industryStaticData.json)

## Published production assemblies

| Assembly | Type ID | Built-in Digital Chemistry | Legacy Industry blueprints on the server | Fitted Digital Chemistry module |
| --- | ---: | --- | ---: | --- |
| Mini Printer | `87119` | 81 manufacturing recipes | 66 | Emergency Printer `95302` |
| Printer | `88067` | 93 manufacturing recipes | 32 | Printer `97517` |
| Heavy Printer | `87120` | 127 manufacturing recipes | 21 | Printer `97517` |
| Refinery | `88063` | 65 reprocessing recipes | 38 | Refinery `97518` |
| Heavy Refinery | `88064` | 65 reprocessing recipes | 23 | Refinery `97518` |

Built-in recipes run through the `digitalChemistry` Macho service. Legacy jobs use the `industry` service and the Smart Industry dApp blueprint lookup, with their own selection, job state, and escrow. When an eligible owner opens the Mini Printer's Industry page, the staged Windows optional-production adapter adds Cutting Laser `1512` and Hull Repairer `1515` to its picker. The broader historical recipe counts in the table describe server eligibility. [Chemistry service](../server/src/services/frontier/digitalChemistryService.ts) · [Industry service](../server/src/services/frontier/industryService.ts) · [dApp blueprint lookup](../server/src/_secondary/express/smartIndustryBlueprintApi.ts) · [Staged optional-production adapter](../tools/frontier-client/optional_production_3712181_adapter.py) · [Optional blueprint admission](../server/src/services/frontier/industryProduction.ts)

## Unpublished production assemblies

| Assembly | Type ID | Legacy blueprint records | Availability on 3712181 |
| --- | ---: | ---: | --- |
| Mini Berth | `88069` | 7 | Digital Chemistry opt-in. Six historical recipes plus Runner. |
| Berth | `88070` | 18 | Digital Chemistry opt-in. Seven historical recipes plus eleven native Creation hull recipes. |
| Heavy Berth | `88071` | 2 | Digital Chemistry opt-in. MAUL and Chumaq. |
| Field Refinery | `87161` | 11 | Server retains the historical catalog. |
| Field Printer | `87162` | 26 | Server retains the historical catalog. The same picker adapter applies to the Industry page of an eligible deployed Field Printer. |
| Assembler | `88068` | 117 | All 117 recipes use Digital Chemistry for new runs. Historical blueprint records support Industry job and escrow recovery. |
| Nursery | `91978` | 3 | Server retains the historical catalog. All three Shell recipes also run through Digital Chemistry. |

All seven have zero assignments in the retail Digital Chemistry catalog. Their published status and building rules come from the existing deployment policy. For migrated assemblies, the historical Industry records support recovery. Fresh player placement and material sourcing for the four non-shipyard facilities still need live verification. [Construction definitions](../server/src/services/frontier/deploymentRuntime.ts) · [Industry blueprint admission](../server/src/services/frontier/industryBlueprints.ts)

`EVEJS_FRONTIER_LOCAL_SHIPYARD_ENABLED=true` enables new Berth placement and Chemistry jobs on 3712181. There are **26 distinct ship recipes across 27 assignments** because MAUL `1233` is shared by Berth and Heavy Berth. The stage loads the same ingredients, output IDs, durations, and batch caps as the server. Disabling the opt-in preserves paid Chemistry jobs. Already-paid Industry runs and escrow can still be recovered through the legacy workflow. [Shared shipyard catalog](../server/src/services/frontier/data/localShipyardBlueprints3712181.json) · [Windows Chemistry adapter](../tools/frontier-client/patch_3712181_legacy_chemistry.py) · [Shipyard and delivery plan](FRONTIER_3712181_SHIPYARD_PRODUCTION_PLAN.md)

The Mini Berth's Stride and Carom recipes consume stacks `89978` and `89979`. The historical Mini Printer can make them with blueprints `1031` and `1032`. Retail 3712181 leaves both blueprints unassigned, and the Digital Chemistry catalog produces neither stack. Fresh-world sourcing for those two inputs remains open. [Historical blueprint data](../server/src/services/frontier/industryStaticData.json) · [Chemistry catalog](../server/src/services/frontier/data/chemistry3712181.json) · [Shipyard material sourcing](FRONTIER_3712181_SHIPYARD_PRODUCTION_PLAN.md#published-legacy-production)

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

The 3712181 Windows stage upgrade loads the matching recipe definitions in the owner panels of existing unpublished Assembler and Nursery assemblies. For an Assembler with a paid legacy run, Industry finishes that run and leaves the remaining escrow available for withdrawal. Owners can access the legacy recovery workflow through the Smart Industry dApp where the facility is registered. [Windows adapter](../tools/frontier-client/patch_3712181_legacy_chemistry.py) · [Industry admission](../server/src/services/frontier/industryBlueprints.ts) · [Industry dApp lookup](../server/src/_secondary/express/smartIndustryBlueprintApi.ts)

## Assemblies with fitted Digital Chemistry only

Eight published assemblies can run the 31 manufacturing recipes of a fitted, powered **Emergency Printer** (`95302`) through Creation's `digital_chemistry_*` abilities. The job belongs to the fitted module and requires the assembly to be online. [Fitting layouts](../server/src/services/frontier/smartAssemblyLayouts.ts) · [Creation abilities](../server/src/services/frontier/creationDigitalChemistryAbilities.ts) · [Chemistry access](../server/src/services/frontier/digitalChemistry3712181Access.ts)

| Assembly | Type ID | Assembly | Type ID |
| --- | ---: | --- | ---: |
| Field Storage | `87566` | Relay | `90184` |
| Mini Storage | `88082` | Storage | `88083` |
| Heavy Storage | `77917` | Refuge | `87160` |
| Nest | `91871` | Network Node | `88092` |

The same Emergency Printer type retains historical Industry data for Creation-hosted use. Assembly fitting opens its Digital Chemistry recipes. On the Mini Printer, a powered module can also add one built-in Chemistry lane while keeping its own fitted jobs. The Emergency Processor (`95486`) has fitted Chemistry recipes for ships and appears on none of the current assembly layouts. [Creation Industry handlers](../server/src/services/frontier/creationIndustryAbilityHandlers.ts) · [Assembly fitting workflow](FRONTIER_CREATION_PRESETS.md#mini-printer-fittings) · [Chemistry lane integration test](../server/tests/frontierDigitalChemistry3712181AssemblyLane.test.ts)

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

The isolated 3712181 server tests exercise direct and fitted Chemistry, compare the 27 Berth assignments with their legacy blueprint definitions, and exercise paid-run and Shelter recovery on the generated seed. The Assembler and Nursery conversion test previews all 120 recipes and runs Velocity CD82, Crude Extractor, and Aggressive Shell from material debit to withdrawal. The Windows tests use offline archives. Live Windows gameplay and Sui transactions remain open for the conversion. [Chemistry planner tests](../server/tests/frontierDigitalChemistry3712181Plan.test.ts) · [Industry tests](../server/tests/frontierIndustryProduction.test.ts) · [Shipyard delivery test](../server/tests/frontierDigitalChemistry3712181ShipyardDelivery.test.ts) · [Conversion test](../server/tests/frontierDigitalChemistry3712181LegacyAssemblies.test.ts) · [Windows conversion tests](../tools/frontier-client/test/test_3712181_legacy_chemistry.py)
