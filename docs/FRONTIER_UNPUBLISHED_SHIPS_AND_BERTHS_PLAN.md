# Reimplement unpublished ships and Berths in Frontier 3712181

This plan brings selected unpublished hulls and the three Berth shipyards into player gameplay on Stillness 3712181. It starts with a conventional hull and the Mini Berth, proves a player can build and fly that hull, then extends the workflow to the other two tiers. The proposed rollout is opt-in for the local 3712181 profile. The source catalog keeps its original publication flags. [3712181 port plan](FRONTIER_BUILD_3712181_PORT_PLAN.md) · [Target source manifest](client-builds/E6C7mc-Stillness-3712181/source-manifest.json)

The follow-on 3712181 catalog implements all 14 historical legacy recipes, Runner and all 11 native Creations under the same opt-in. The production plan tracks all 65 unpublished hulls by tier and disposition, with individual recipes for later legacy candidates deferred. Legacy recipes can release before fitting conversion. A converted hull keeps its legacy recipe and eligible shipyards. [Unpublished ship rollout](FRONTIER_3712181_SHIPYARD_PRODUCTION_PLAN.md#unpublished-ship-rollout)

## Runner and Mini Berth pilot

Set `frontierLocalShipyardEnabled` to `true` in the local 3712181 server configuration, or set `EVEJS_FRONTIER_LOCAL_SHIPYARD_ENABLED=true` before starting that server. Apply the current 3712181 Windows stage patches. On an already staged client, run `PatchFrontierClientTrust.ps1 -Build 3712181 -StagedRoot <stage-root>` to apply the current archive plan. The client requests the shipyard policy and recipe data from the authenticated local server. The standard build and Industry menus display the enabled content. [Server profile](../server/src/services/frontier/localShipyard3712181.ts) · [3712181 client adapter](../tools/frontier-client/local_shipyard_3712181_adapter.py)

Place a Mini Berth construction site within 80 km of a fueled, online Network Node you own with at least 100 energy available. Deposit the materials in the table below, wait for the 192-second activation, and bring the assembly online through the existing Sui workflow. Then select the hull in the Industry window, deposit the recipe inputs, and run one job. Reflex uses the historical 3502403 recipe. Runner uses locally authored costs for the initial pilot. [Network Node power](frontier-network-node-energy.md) · [Deployment service](../server/src/services/frontier/deploymentMgrService.ts) · [Legacy Industry recipes](../server/src/services/frontier/industryStaticData.json)

| Blueprint | Inputs per run | Time | Output per run |
| --- | --- | ---: | --- |
| `1009` | 1 Nomad Program Frame, 28 Reinforced Alloys, 40 Hydrocarbon Residue | 50 s | 1 packaged Reflex `87847` |
| `10084216` | 1 Nomad Program Frame, 12 Reinforced Alloys, 20 Hydrocarbon Residue | 50 s | 1 packaged Runner `84216` |

Withdraw the packaged ship into a hold with enough free volume. Runner takes 500 m³ and Reflex takes 13,000 m³. A published MAUL with its standard 20,800 m³ hold can carry either. Dock, move the hull from cargo to personal inventory, and use the ordinary Assemble Ship and boarding actions. Disabling the pilot blocks new shipyard placements and production starts. Paid runs can settle and owners can recover their escrow and finished outputs. [Industry inventory](FRONTIER_INDUSTRY_INVENTORY.md) · [Ship assembly](../server/src/services/ship/shipService.ts)

The exact-store server test passed through both recipes, rollback, cargo capacity, station assembly, Runner flight and reconnect into a cold scene. The client archive tests passed menu enumeration and blueprint hash parity. The server test provisions its inputs, haulers and simulated sessions. Fresh-world material availability and the two-client Windows run with live Sui remain open acceptance checks. [Server integration](../server/tests/frontier3712181LocalShipyard.test.ts) · [Client archive tests](../tools/frontier-client/test/test_3712181_local_shipyard.py)

## Berths and Shipyards in the catalog

Builds 3693609 and 3712181 contain **Mini Berth**, **Berth**, and **Heavy Berth**. Their descriptions call them shipyards. Both builds also contain separate prop types named **Deployable Shipyard Big** (`87482`), **Deployable Shipyard Medium** (`87483`), **Deployable Shipyard Small** (`87484`), and **Shipyard Small** (`95719`). The props share graphics with the Berths and lack their deployment and facility records. Indexed English localization for 3675348, 3693609, and 3712181 contains both name families. An earlier display-name change remains unverified. Archived evidence for 2997426 tracks the three completed Berth IDs and uses “shipyard” in the manufacturing service. [2997426 static evidence](client-builds/Era6Cycle2-2997426/evidence/stillness-2997426-static.json) · [2997426 client analysis](client-builds/Era6Cycle2-2997426/evidence/stillness-2997426-analysis.json)

| Berth | Completed type | Site type | Graphic | Authored build materials by type ID | Activation |
| --- | ---: | ---: | ---: | --- | ---: |
| Mini Berth, for shuttles and corvettes | `88069` | `91705` | `28056` | `84180` × 5, `84182` × 20, `84210` × 10 | 192 s |
| Berth, for frigates, destroyers and cruisers | `88070` | `91706` | `28055` | `89088` × 1, `89089` × 20 | 1,440 s |
| Heavy Berth, for battleships and battlecruisers | `88071` | `91707` | `28054` | `89087` × 1, `89089` × 130 | 2,880 s |

The completed types are unpublished Industry assemblies in group `4848`. Their unpublished sites are in construction site group `5021`. The completed definitions use `smartDeployable` with `createOnChain` enabled. The sites use `assemblyConstruction`. In table order, the site radii are 172, 311 and 608 m, and the target collision models have bounding radii of about 187, 324 and 641 m. The completed type rows each give 1 m. Verify that placement, completed collision and any ship launch use clearance consistent with the target geometry. [Deployment runtime](../server/src/services/frontier/deploymentRuntime.ts)

Refuge, Shelter, Heavy Shelter, and Nest use `smartHangar` for ship or Shell berthing. The three Berths have no `smartHangar` component. Their player workflow is construction and Industry, with the existing SmartHangar and magnetic docking paths serving as regression controls. [Berthing runtime](../server/src/services/frontier/berthingRuntime.ts) · [Docking point runtime](../server/src/services/frontier/dockingPointRuntime.ts)

## Hulls and production data

The 3712181 catalog and generated `shipTypes` seed contain **88 category-6 rows**, including **65 unpublished** and **23 published**. The unpublished set includes the Capsule, test entries and variants. Existing `/ship <typeID>` and `/gmships` commands can grant unpublished rows at a station. A grant confirms lookup and item creation. Player readiness also requires an exact model, functional fitting and flight, persistent state, and a way to acquire the hull. [Database creator](../tools/DatabaseCreator/database-creator.ts) · [Ship type registry](../server/src/services/chat/shipTypeRegistry.ts) · [Command guide](CommandGuide.txt)

| Hull sample | Proposed use |
| --- | --- |
| Runner `84216`, a shuttle | First conventional unpublished hull for flight validation and the first locally authored Mini Berth recipe. |
| Crawler `84213` and Jauv `77799` | First Mini Berth follow-on hulls. Both passed isolated server qualification with provisioned hulls and engines. [Mini Berth qualification](FRONTIER_3712181_SHIPYARD_PRODUCTION_PLAN.md#mini-berth-qualification-for-crawler-and-jauv) |
| Samoskyd-1 `81810` and Harpia `82427` | First regular Berth follow-on hulls. Both passed isolated server qualification with provisioned hulls and engines. [Berth qualification](FRONTIER_3712181_SHIPYARD_PRODUCTION_PLAN.md#berth-qualification-for-samoskyd-1-and-harpia) |
| Flegel `82431` | Passed isolated conventional hull qualification for the shared Berth and Heavy Berth cruiser tier. [Flegel qualification](FRONTIER_3712181_SHIPYARD_PRODUCTION_PLAN.md#flegel-qualification-for-berth-and-heavy-berth) |
| Axte `82483`, Caruda `81907` and Grus `81906` | Passed isolated Heavy Berth qualification. A stock Chumaq recovered the two 50,000 m³ battleship packages from Shelter and Heavy Shelter. [Follow-on qualification](FRONTIER_3712181_SHIPYARD_PRODUCTION_PLAN.md#follow-on-hull-qualification-and-shelter-delivery) |
| Racetrack Runner `97233` and RASP `98323` | Native Creations with opt-in regular Berth recipes. The exact-store test covered production, stock assembly and flight for both. [Native Creation testing](FRONTIER_3712181_SHIPYARD_PRODUCTION_PLAN.md#native-creation-pool-at-the-berth) |
| Volcano, Boulder, Ridge, Cliff, and Mountain (`91157`–`91161`) | Authored descriptions identify these as internal test ships. Use them for diagnostics. |
| Dataist Light Cruiser `82429` and `Type 95748` | Hold pending evidence. The Dataist row has zero mass. `95748` uses an invisible model and has no target Dogma or Creation template. |

The existing Creation depot route has four explicit hull recipes (`97520`, `95276`, `98269`, `98324`) and checks the exact hull, template, site and publication flags. Creation depots complete into fitted ships in space. Preserve that workflow for its authored recipes. A Creation template by itself supplies layout and starting state. It leaves the source of the hull and its construction costs open. [Creation recipes](../server/src/services/frontier/creationShipBuildRecipes3693609.ts) · [Creation depot evidence](client-builds/E6C7mc-Stillness-3693609/creation-ship-build-evidence.json)

Reflex `87847` and Runner `84216` use their existing Mini Berth recipes and retain their original type IDs through production and assembly. An owner can activate either hull’s mesh-derived Creation template by boarding the assembled ship at an NPC station and opening Fitting. The hull roster records the conversion status for each unpublished legacy type. [Unpublished Creation fitting](FRONTIER_LEGACY_SHIP_CREATION_CONVERSION_PLAN.md#unpublished-hull-roster)

### Shipyard recipes

All three legacy Industry facility rows in 3712181 have empty blueprint lists. None of the three facilities appears in the target Digital Chemistry facility catalog. The current server's legacy Industry implementation already reads the bundled **3502403** Industry data, which contains these historical assignments. The 3712181 client builds its facility and recipe list from its local catalog, so server recognition alone leaves the native recipe list empty. [Legacy Industry data](../server/src/services/frontier/industryStaticData.json) · [Server blueprint lookup](../server/src/services/frontier/industryBlueprints.ts) · [Digital Chemistry catalog](../server/src/services/frontier/data/chemistry3712181.json)

| Historical facility | Blueprint ID → output hull type in 3712181 |
| --- | --- |
| Mini Berth `88069` | `1224` → Reiver `87848`, `1009` → Reflex `87847`, `1226` → Recurve `87846`, `1227` → Wend `87698`, `1471` → Carom `91107`, `1470` → Stride `91106` |
| Berth `88070` | `1228` → LORHA `82426`, `1229` → MCF `81904`, `1230` → TADES `81808`, `1231` → HAF `82424`, `1232` → USV `81609`, `1483` → LAI `82425` |
| Heavy Berth `88071` | `1233` → MAUL `82430`, `1234` → Chumaq `81611` |

All 14 outputs are published in 3712181. The historical Reiver `87848` and LAI `82425` resolve to different IDs than the modular Reiver `97520` and LAI `95276`. The historical assignments are a source for restoring shipyard operation. Player production of an unpublished hull requires a local recipe with its own input quantities, duration, output type and facility assignment.

## Implementation sequence

### 1. Pin the target data and audit the hull roster

Run `npm run frontier:catalogs-3712181` against the indexed target installation. Join `types.jsonl` to `groups.jsonl` for category and publication, then join `typeDogma.jsonl`, `graphics.jsonl`, `spaceComponentsByType.jsonl`, and `creationTemplates.jsonl` by their authored keys. Verify asset paths, collision data, skill requirements, movement stats, fitting and holds against the target manifest and generated seed. Record each of the 65 unpublished IDs with its evidence, proposed availability and any blocker. Check the Berth site references, resource costs and facility lists from the same export. Keep a deterministic receipt containing build, input hashes, exact IDs and source tables. [Catalog exporter](../tools/frontier-static/export_frontier_catalogs_3693609.py) · [Catalog and seed workflow](FRONTIER_BUILD_3712181_PORT_PLAN.md#implementation-sequence)

### 2. Prove a hull through existing ship entry points

Use `/ship 84216` on an isolated 3712181 store to exercise Runner with a published conventional control hull. Follow normal inventory, boarding, Dogma, fitting and scene handoff paths. Add fixes at the first failing boundary. Verify the original hull ID, stats and asset in Show Info and in space. Record normal acceleration, turn, stop, warp, gate travel, ejection and reboarding, and restoration after reconnect and restart. Check fitting, cargo, fuel and docking according to each tested hull's authored capabilities. Exercise Racetrack Runner and RASP separately using their authored Creation state once the conventional control passes. Calibrate each later hull on its own data. [Ship registry](../server/src/services/chat/shipTypeRegistry.ts) · [Boarding and handoff](../server/src/space/destiny/presentation/shipBoarding.ts) · [3712181 flight tests](../server/tests/frontier3712181Flight.test.ts)

### 3. Expose and deploy a Mini Berth

Use the existing `deploymentMgr` and `deploymentRuntime` site path. They already derive build definitions from `smartDeployable`, including costs, site type, timer and chain policy. The native `BrowseViewMode._initialize_build_entries` filters build-menu entries with `evetypes.IsPublished`. The inspected placement confirmation calls forward the type ID to `deploymentMgr`. Expose the approved Berth IDs in the build menu through the opt-in policy and enforce the same decision at server placement and construction-template entry points. Put the first site through placement clearance, material deposit, site replacement, activation, Sui ownership and authorized onlining. [Placement service](../server/src/services/frontier/deploymentMgrService.ts) · [Deployment runtime](../server/src/services/frontier/deploymentRuntime.ts) · [Construction templates](FRONTIER_SMART_ASSEMBLY_CONSTRUCTION_TEMPLATES.md)

Bind any staged client adapter to the exact 3712181 archive members and obtain the enabled IDs from the same server profile. The build menu lives in `frontier/base_building/client/build/browse_mode/view_mode.pyc`. The Industry consumers are `frontier/industry/common/utility.pyc`, `frontier/industry/common/data_loader.pyc` and `frontier/industry/client/ui/controller.pyc`. Verify an ordinary build-menu session alongside the opted-in stage. Gate admission of new activity separately from completing or recovering a site or job already recorded in a save. [Windows staging](../tools/frontier-client/frontier_windows_client.py) · [Client adapter guidance](../tools/frontier-client/AGENTS.md)

### 4. Restore production and unlock player acquisition

1. Select a historical Mini Berth recipe for the first production test, such as blueprint `1009` for Reflex `87847`. Verify every input and output resolves to the same intended target type and check that players can source the inputs. Carom and Stride use the unpublished Carom Stack `89979` and Stride Stack `89978`, which need their own availability check. Carry forward verified quantities, timers and run caps from the donor. Record each recipe as local 3502403 compatibility data, with its 3712181 mapping and version.
2. Select legacy Berth recipes explicitly for 3712181 at blueprint lookup, load and job start. Project that same facility and recipe data to the client's legacy Industry facility view. Verify that facility recognition, displayed inputs and outputs, and the server's blueprint content hash agree. Existing paid jobs use their persisted recipe snapshots. Preserve existing legacy Industry behavior outside the three scoped shipyards and keep Digital Chemistry on its own catalog. [Industry service](../server/src/services/frontier/industryService.ts) · [Production runtime](../server/src/services/frontier/industryProduction.ts)
3. Use the existing deposit, start, worker completion and withdrawal operations. Production credits a packaged hull. Check that the native facility lists the active ship's cargo or ship maintenance bay when eligible. Prove withdrawal, transport to a station hangar, assembly and boarding for the largest output enabled at each tier. If no existing destination and transport path fits a hull, design an explicit delivery or launch operation that moves the paid item and enforces capacity and ownership. Cover full holds, interrupted jobs, wrong-tier recipes, access denial, offline facilities, and retry or restart during a paid run. Verify that every run consumes inputs and credits each output once. [Industry inventory](FRONTIER_INDUSTRY_INVENTORY.md) · [Withdrawal destinations](../server/src/services/frontier/industryInventoryAccess.ts) · [Ship assembly](../server/src/services/ship/shipService.ts)
4. Use the Runner pilot to qualify ordinary player sourcing, construction, claims and flight. Extend the same workflow to the remaining legacy hulls and native Creations using the tier assignments and qualification order in the follow-on plan. [Unpublished hull roster](FRONTIER_3712181_SHIPYARD_PRODUCTION_PLAN.md#unpublished-ship-rollout) · [Implementation order](FRONTIER_3712181_SHIPYARD_PRODUCTION_PLAN.md#implementation-order)
5. Audit the market, raffles, GM grants, Upwell dummy selection, NPC use and bulk seeding before broadening availability. The market seed already filters publication, while raffle seeding and some admin tools already consume unpublished rows. Scope each new player acquisition path to its approved IDs and account for existing grants and owned items. [Market state](../server/src/services/market/marketState.ts) · [Raffle seeding](../server/src/services/raffles/raffleSeed.ts) · [Structure automation](../server/src/services/structure/structureAutoCommands.ts)

## Acceptance and rollout

| Check | Required result |
| --- | --- |
| Catalog and policy | All 65 unpublished IDs have a recorded disposition. New restoration routes offer only approved unpublished IDs in the opted-in 3712181 profile. Prop IDs, site IDs passed as completed types, and cross-tier recipes are rejected. Compare the ordinary profile and the published controls. |
| Ship runtime | The unpublished hull and published control render, board, fit where supported, and fly in the native 3712181 client. Owners retain the exact hull, fitted items, cargo, fuel and position through a handoff, reconnect and restart. Modular hulls qualify individually after their full Creation state passes. |
| Berth construction | All three site mappings complete into the expected assembly with one material debit, one durable item identity, the authored timer, correct scene and collision, and the expected Sui state. Test out-of-range placement, overlap, insufficient materials, replay, restart, foreign access and dismantle during active work. |
| Production and delivery | Each enabled tier completes a historical control recipe. Qualify new unpublished hulls individually before enabling them. A second pilot exercises access denial and client state refresh. Test full output, cancellation or discontinuation, retry and restart during a paid run, and protected output recovery. The owner can board and fly the delivered hull. |
| Rollback | Disable new restored-site placements and recipe starts in a disposable copy. Existing hulls remain usable and paid work, escrow and finished outputs can settle or be recovered without replacing items. Verify restart in that state before enabling another tier. |

Run the focused suites after `npm run build:server` and `npm run build:tests`. Set `EVEJS_TEST_STORE_BASELINE_ROOT` to the exact 3712181 generated store and verify the runner reports it. Use `npm run test:isolated -- --test-concurrency=1` with the compiled `.js` files for flight, Creation deployment and boarding, assembly activation, Industry blueprint parity, production and worker recovery, and the existing berthing handshake. Add focused regressions for the approved IDs and the first failed service boundaries. [Isolated runner](../scripts/Tests/run-isolated-tests.ts) · [Deployment activation](../server/tests/frontierDeploymentActivation.test.ts) · [Industry blueprint parity](../server/tests/frontierIndustryBlueprintParity.test.ts) · [Production worker](../server/tests/frontierIndustryProductionWorker.test.ts) · [Berthing handshake](../server/tests/frontierHandshakeProfile.test.ts)

Run the shipyard integration and unpublished hull qualification against a disposable copy of the generated 3712181 store. The integration covers deployment, grid power, shared cruiser production, Shelter delivery, paid-run recovery and Runner flight. The hull qualification covers packaged cargo transfer, station assembly, engines, fuel, flight and reconnect for the Mini Berth and Berth candidates, including Flegel for both cruiser shipyards. The client suite exercises the target build menu and Industry recipe model from the exact 3712181 archive. [Server integration](../server/tests/frontier3712181LocalShipyard.test.ts) · [Hull qualification](../server/tests/frontier3712181UnpublishedLegacyShips.test.ts) · [Client archive tests](../tools/frontier-client/test/test_3712181_local_shipyard.py)

```powershell
$env:EVEJS_CLIENT_BUILD = '3712181'
$env:EVEJS_CLIENT_BUILD_PROFILE = 'frontier-3712181'
$env:EVEJS_TEST_STORE_BASELINE_ROOT = '_local/frontier-gameStore/3712181'
$env:EVEJS_TEST_3712181_LOCAL_SHIPYARD = '1'
$env:EVEJS_TEST_3712181_UNPUBLISHED_LEGACY = '1'
npm run test:isolated -- --test-concurrency=1 server/tests/frontier3712181LocalShipyard.test.js server/tests/frontier3712181UnpublishedLegacyShips.test.js
```

Record catalog checks, offline results and native Windows results as distinct milestones. Native acceptance needs two pilot sessions on the staged 3712181 client, an isolated server and Localnet, and a restart of the same disposable save. Start with Runner flight and a historical recipe at the Mini Berth. Then prove the player can build and fly Runner before enabling the other tiers. [Native acceptance precedent](FRONTIER_3693609_NATIVE_VALIDATION.md) · [3712181 staging and ports](FRONTIER_BUILD_3712181_PORT_PLAN.md#implementation-sequence)
