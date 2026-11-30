# Port Stillness 3712181 to the EF server

Assessed 2026-11-21 on branch `3712181` at `4b72bcd`. Run commands from `G:\Codex\EveJSFrontierstuff\3712181`. The supplied Windows client is `clientbuilds/EF-3712181/EVE Frontier/stillness`. Its sibling `ResFiles` and `index_stillness.txt` belong to that installation. The prior client used for the comparisons below is `../3693609/clientbuilds/EF-3693609/stillness`.

**Discovery, contract export and server registration are complete.** The supplied Windows client resolves as Stillness 3712181. Two exports produced identical contents for all six payload files. The host and Windows launcher select `frontier-3712181` with version 20.04, MachoNet 489 and birthday 170472. The first playable milestone is a fresh Windows login into UR7-5FN with the pilot's ship present and moving correctly. [Source manifest](client-builds/E6C7mc-Stillness-3712181/source-manifest.json) · [Contract export receipt](client-builds/E6C7mc-Stillness-3712181/contract-receipt.json)

The [client-side patch port](#client-side-patch-port) tracks the optional adapters inherited from earlier builds.

The [Smart Assembly relocation guide](FRONTIER_SMART_ASSEMBLY_RELOCATION.md) covers the implemented Field Storage and Refuge flow and the rollout for the full assembly catalog.

The [unpublished ships and Berths plan](FRONTIER_UNPUBLISHED_SHIPS_AND_BERTHS_PLAN.md) covers shipyard identity, hull eligibility, deployment and player production for this build.

The [legacy ship conversion plan](FRONTIER_LEGACY_SHIP_CREATION_CONVERSION_PLAN.md) covers the 14 published slot-fitting hulls, their Creation layouts and the migration of existing ships.

The [remote control plan](FRONTIER_REMOTE_CONTROL_PLAN.md) proposes browser control of ships and Smart Assemblies, with an optional RTS-style map.

## Starting point

The 3693609 port is the immediate implementation baseline. Its recorded Windows run reached human login, the imported space scene, Reiver construction, restoration and boarding, ordinary acceleration and stop, 216 m³ cargo display and Weapon Receiver power toggling. Warp, structural INSTALL and native partial-stack moves remained open. Custom strafe was disabled following a movement jump. In the server registry, 3693609 enables the shared public gateway. Economy, voxel mining and progression still select 3640684 only. These give the new port specific regressions to reproduce and a separate backlog of unfinished features. [Native validation](FRONTIER_3693609_NATIVE_VALIDATION.md) · [Flight, inventory and fitting](FRONTIER_3693609_FLIGHT_INVENTORY_FITTING.md) · [Capability registry](../server/src/config/clientBuildProfiles.ts)

Discovery now records the geography and collision files that the client supplies. An indexed channel with a missing cache rejects an unrelated ancestor cache. The combined static extractor still checks its required inputs. The contract exporter resolves dependencies for all 949 descriptors and writes a second set containing the 190 public descriptors and their four dependencies. The index identifies 291 selected client modules. The server catalog records packaged client implementations of Digital Chemistry and aimed weapons. The server enables the shared public gateway for 3712181. Economy, voxel mining and progression remain gated to 3640684. [Discovery](../tools/frontier-static/lib/frontier-client-discovery.mts) · [Contract exporter](../tools/frontier-contracts/dump_frontier_contracts.py) · [Server catalog](../server/src/config/clientBuildCatalog.json) · [Capability registry](../server/src/config/clientBuildProfiles.ts)

## Evidence from the supplied installation

| Checked input | Result and implication |
| --- | --- |
| Identity and cache | `start.ini` gives build/sync **3712181**, version **20.04**, `FRONTIER`, region `ccp` and branch `//frontier/cycle-7`. The application index and resource cache are under `EF-3712181/EVE Frontier`. Its Utopia sibling is 3366068. |
| Handshake and wallet | CPython 3.12 inspection of the target bytecode finds MachoNet **489** and handshake birthday **170472**. The wallet service consumes the Sui signer/provider and zkLogin messenger. Verify session binding, signing and chain execution in the candidate runtime. |
| Installed files | All **437** Stillness app-index entries and all **120** indexed static resources match size and MD5. Every entry in the base (**49,077**), Windows (**3,216**) and prefetch (**37,960**) resource indexes exists at its declared size. These indexes overlap. |
| Resources vs 3693609 | The same 49,077 logical paths occur in both resource indexes. **33** indexed payloads changed: **22** static, **10** localization and **1** audio. The changed static inputs include types, type Dogma, effects, traits, recipe facilities/inputs/outputs, property derivation, skins and dbuffs. Creation tables, dungeon/ecosystem definitions and the collision bundle have matching input hashes. |
| Geography | Neither the installed files nor the app index contain `bin64/staticdata/mapObjects.db`. The resource index lacks the packaged system geography and landscape placement tables. Continue the server-fed map and separate donor workflow. |
| Client code | Python DLL file version **3.12.9**, bytecode magic `cb0d0d0a`. The archive contains **12,349 occurrences**, **12,344 distinct names**, **949 protobuf modules** and five duplicate names with differing payloads. Nine names were added and none removed. Four concern remote repair and its HUD, four concern neotype catalog/craft validation, and one is a map-view test. Check the consuming code for changes in existing modules too. |
| Native components | `blue.pyd`, the executable and `_destiny.pyd` have new hashes. Carbon lists Destiny `v3.6.1-3-g424300e` and Trinity `v8.0.0-hotfix.1-0-gb4e0b478`. Recheck the initial space scene, native motion and renderer on Windows. |

**Protocol comparison.** Both builds produced the same deterministic protobuf descriptor set for all 949 files (747 internal EVE, 190 public and 12 Google). Its SHA-256 is `0b431e1b2a2016a19d5239adf48ed3af2eae63b8a13db42ceafcf0c444587c06`. Including dependencies gives 194 files in the public export, also identical. All 21 packaged modules under `flatbuffers/generated/eve/universe/` have identical payloads after the 16-byte bytecode header. Reuse the schemas and test the actual target gateway routes, Macho calls, world pages and native Destiny stream. [Baseline export receipt](client-builds/E6C7mc-Stillness-3693609/contract-receipt.json)

**Python comparison.** After removing each 16-byte bytecode header, 65 shared module names have changed marshal payloads. Prioritize the changed consumers in Digital Chemistry, Creation, skillshot/HUD, inventory, berthing, navigation, chat, smart assemblies and roaming traders. The Sui wallet/provider and signer payloads match the baseline. Pin the full target file hashes for staging even when only the header changed.

Selected SHA-256 values are relative to `clientbuilds/EF-3712181/EVE Frontier`.

| Input | SHA-256 |
| --- | --- |
| `index_stillness.txt` | `b020d359896fadb9f692cfc14962a7efaf9ce61ac498708f43246a2cd61669a0` |
| `stillness/start.ini` | `c8948344e85f254d8ebfaac6be2452cef0dd7df2e61defcc46434edec8a68b73` |
| `stillness/code.ccp` | `d76a534b1a1f953ffe21aa078467f8ae1434ab29ef4efb5b7971b92065c3c228` |
| `stillness/resfileindex.txt` | `f67c0390847c1136a4ffa153d388d763985d4c2a1fffceb33aa0e6f11f3842b8` |
| `stillness/manifest.dat` | `a9de7953160d20fa7cfdceddec61ff5f9550715d24a4ae562fceadac2fb3d0fa` |
| `stillness/bin64/blue.pyd` | `40383b6e6e4a9a69b44052160d86737b3365ea6d2dad236296c72e51e8be9d8b` |
| `stillness/bin64/_destiny.pyd` | `1162fa4430662a67fd14aa6c9eecdd861a571a5bf202b3f0bb20c935ee33e46f` |
| `stillness/bin64/bundle.collision` | `46efc59bf7c39206e00547413f6e5d6c78846e009b437eb87379b02df4190c20` |

## Server and client changes

| Area | Evidence in this checkout | Required port work |
| --- | --- | --- |
| Windows launch | `-Build 3712181` selects the worktree-owned stage, build-specific settings, and generated world, contracts and seed. | Verify the stage against the exact client inputs and local TLS configuration, then capture a native run. [Stage launcher](../StageFrontierClient.ps1) · [Play launcher](../PlayFrontier.ps1) · [Server launcher](../StartFrontierServer.ps1) |
| First space scene | The three Python ballpark bootstrap modules have identical payloads after their headers. The server selects cycle-7 readiness and the 141-byte Destiny state header for both builds. The target ships a different `_destiny.pyd` and its navigation integration adds `DoBallsAdded`. | Verify the ego ship appears and responds to input on first login and after boarding or undocking. [Readiness selection](../server/src/services/ship/destinyCompatibility.ts) · [Wire profile](../server/src/space/destiny/stream/frontier3693609WireProfile.ts) |
| Gateway and geography | The target is registered for the shared public gateway and its own donor world profile. Active scan discovery still checks the 3693609 donor profile explicitly. | Exercise authenticated map pages and reconnect. Track scan reveals and sites separately from map window behavior. [Gateway selection](../server/src/_secondary/express/gatewayServices/frontierContractProfile.ts) · [World loader](../server/src/services/frontier/explorationWorld.ts) · [Scan discovery](../server/src/services/frontier/explorationDiscovery.ts) |
| Digital Chemistry | The retail catalog has 207 recipes, 254 default neotypes, and 629 assignments across nine facility and module types. The local catalog extends the five published facilities with 180 Industry assignments and adds Assembler, Nursery, all three Berth tiers, and both Field facilities. | Implemented and tested offline. Verify the recipe window, material picker, timer and withdrawal in a staged Windows session. [Catalog exporter](../tools/frontier-static/export_chemistry_3712181.py) · [Job runtime](../server/src/services/frontier/digitalChemistry3712181Runtime.ts) |
| Remote hull repair | The Remote Hull Repairer uses held-beam effect `13067`. It repairs the hull of damaged ships and completed Smart Assemblies when they are the first collision. | Tests exercise the native service entry points, persisted ship and Heavy Refinery repair, and the serialized beam lifecycle. A live Windows audio and visual check remains open. [Beam runtime](../server/src/services/frontier/skillShotRuntime.ts) · [Integration tests](../server/tests/frontierRemoteRepair3712181.test.ts) |
| Smart Assembly fitting | The Mini Printer has an authored layout and an assembly-targeted fitting editor and presets. | Extend Creation layouts and fitting to all 39 buildable types while preserving their published availability and native services. [Smart Assembly fitting plan](FRONTIER_SMART_ASSEMBLY_FITTING_PLAN.md) |

## Implementation sequence

1. **Completed — discover, export and register.** The archive inventory is under `_local/frontier-evidence/3712181`. The contract snapshots are under `_local/frontier-contracts/3712181`. The checked-in receipts bind those outputs to the supplied client archive. [Source inspector](../tools/frontier-contracts/inspect_frontier_source.py) · [Target contract receipt](client-builds/E6C7mc-Stillness-3712181/contract-receipt.json)

2. **Prepared the Windows stage.** `clientbuilds/EF-Staging-3712181` has its own copied cache and a marker bound to the exact client. The stage uses the local game port 26000, TLS gateway 26103 and packaged XMPP port 5222. Windows launch requires the workspace CA in the current user's trusted root store. The bundled certificate files are already staged.

3. **Generated the target catalogs and composed the world.** `frontier:catalogs-3712181` checks the client and its native loader hashes before decoding. The export contains 27 normalized catalogs and 108 complete native tables, plus the target collision bundle. The independent checks covered all 258 outputs. [Catalog exporter](../tools/frontier-static/export_frontier_catalogs_3693609.py)

   Composed `3551616-fsd-for-3712181-v1` with the selected **3551616 FSD** geography recovered from the adjacent `go2frontier/transplant` checkout. The 244,546,107-byte recovered world matches the historical 3693609 world receipt. The composer verifies that receipt, applies all 17 used type mappings against the exact 3712181 catalog, and preserves the donor positions, IDs and topology. The world contains 24,026 systems and 103 stations. The 3712181 world and its build report are under `_local/frontier-worlds/3551616-for-3712181/candidate`. [Historical world receipt](client-builds/E6C7mc-Stillness-3693609/runtime-data-validation-receipt.json) · [World composer](../tools/frontier-static/build-3712181-world.py)

   To repeat the composition from the verified donor world and exact target catalog, use a new output directory or pass `--replace` for the existing outputs.

   ```powershell
   $candidate = '_local/frontier-worlds/3551616-for-3712181/candidate'
   & .\_local\frontier-contract-python312\Scripts\python.exe -I -B tools/frontier-static/build-3712181-world.py `
     --donor-world '../go2frontier/transplant/_local/frontier-worlds/3551616-for-3693609/candidate/world.json' `
     --catalog _local/frontier-catalogs/3712181 --out "$candidate/world.json" `
     --report "$candidate/build-report.json" --profile "$candidate/profile.json"
   ```

4. **Validate transport and the first scene.** The shared gateway and cycle-7 Destiny path are registered. Verify error and notice handling, ownership checks and reconnect against the target. The Windows smoke test reached UR7-5FN with the saved ship and HUD visible. The remaining flight checks are acceleration, turns, stop and the dock/undock round trip. [Gateway implementation baseline](FRONTIER_3693609_IMPLEMENTATION.md) · [Native scene and movement baseline](FRONTIER_3693609_NATIVE_VALIDATION.md)

5. **Carry gameplay forward by feature.** Audit both the capability registry and direct 3693609/3640684 conditionals. Port and test the target-supported behaviors below. Record each result as offline, native or pending.

   | Area | First acceptance checks |
   | --- | --- |
   | Creation, inventory and fitting | Build, restore and board a Reiver. Verify target-derived capacity, fuel use, receiver power toggles, partial-stack moves and structural INSTALL through the native UI and after restart. |
   | Combat, industry and economy | Trace new remote-repair targeting, effects and HUD feedback from the client to the responsible service. Verify supported repair behavior with two pilots. Exercise affected Dogma, chemistry, production recipes, item debits/credits, cancellation and duplicate requests against target catalogs. |
   | Flight, discovery and resources | Check warp speed, fuel/capacitor and arrival clearance, gate travel and docking/refuel. Validate scans, map reveals, voxel extraction and scoop accounting where the world has verified placements. |
   | Progression, structures and chain | Validate shell/crown/medical flows, trade and claims, Smart Assembly ownership, storage, industry, network energy and gate operations. Verify Sui/dApp identity, signing, confirmation and recovery in the selected local world. |

6. **Run acceptance in an isolated runtime.** The Windows launcher uses the build-specific generated database, composed world and contract index. The client defaults to a build-specific Windows settings profile. Test native login, a second client, disconnect/reconnect, and restart before considering a default change.

## Client-side patch port

Reviewed 2026-11-23 at `b6b6bbd`. This plan covers the supplied Windows client. Use 3693609 as the cycle-7 behavioral comparison and 3502403 as the source for the ten optional client adapters. The 3693609 and 3640684 archive plans select only docking and feature switches. The current 3712181 stage applies those two adapters plus station cache and dApp configuration. All ten optional families are still outside the 3712181 dispatch. [3693609 adapter audit](client-builds/E6C7mc-Stillness-3693609/code-adapter-audit.md) · [Exact-build dispatch](../tools/frontier-client/frontier_windows_client.py)

Direct comparison of the two retail archives against the 35 optional member names found 34 unique members on each build. Of those, 32 matched after the 16-byte `.pyc` header. The two changed payloads are `eve/client/script/ui/services/menusvc.pyc` and `frontier/creation/client/management/integration.pyc`. The legacy `frontier/hud/leap_hint.pyc` is absent on both cycle-7 builds. Zero full target hashes match the recorded 3502403 fingerprints. This comparison identifies where to inspect first. Each port still needs a check of the target's callable, data, and service behavior. [Donor comparison inputs](client-builds/E6C7mc-Stillness-3693609/code-adapter-receipt.json)

The user reports inventory and map working on the current stage and confirms the custom strafing patch can be dropped. The inventory-view, map-lifecycle and custom strafe adapters are out of the port queue. Map scanning and site data stay in the server backlog, where the earlier local trace recorded `GetSystemSites` returning 404 and an unhandled signature readout. [Scan discovery](../server/src/services/frontier/explorationDiscovery.ts)

### Port order and acceptance

| Order | Patch family | Work and acceptance |
| --- | --- | --- |
| 0 | Base stage and first scene | The independent verifier pins all five changed archive members, including the shipped dApp adapter, and issued a passing receipt. The client launched and rendered the saved ship and HUD in UR7-5FN. The user took over the remaining acceleration, turn, stop, dock/undock and reconnect checks. [Stage verifier](../tools/frontier-client/verify_3693609_stage.py) · [Stage receipt](../_local/frontier-evidence/3712181/staging-receipt.json) |
| 2 | Creation transforms and presets | The 3D fitting view uses its native XYZ rotation controls and adds a Presets overlay. The focused server suite covers native 3D add, move and hardpoint placement, rejected placements, Reiver construction and boarding, and preset preview, apply and SQLite persistence. The manual Windows retry saved two presets that were verified in SQLite after correcting a CarbonUI field collision. Native structural INSTALL remains open. [Controls and presets](FRONTIER_CREATION_PRESETS.md#build-3712181) · [Client patcher](../tools/frontier-client/patch_3712181_creation_presets.py) · [Reiver preset regression](../server/tests/frontierCreationPresets3712181.test.ts) |
| 2 | Fitting, NPC actions, action bar and aimed weapons | Split command and Creation routing, NPC menu/primary actions, action-bar behavior, and aimed-weapon input into separate changes. Audit the changed menu module and find the native leap UI before deciding whether it needs an adapter. Check cargo display against the 3712181 catalog, Weapon Receiver OFF/ON, action-bar selection and deactivation, NPC command denial, and two-client auto-cannon and held-beam behavior including the native repair HUD. [Fitting patcher](../tools/frontier-client/patch_frontier_fitting.py) · [Repair tests](../server/tests/frontierRemoteRepair3712181.test.ts) |
| 3 | Collision VFX, asteroid visual scale and turret tracking | Verify each presentation adapter independently. Check contact effect cleanup after separation and scene exit, dungeon asteroid scale against target data, and ordinary fitted models across lock, target switch and unlock. Confirm aimed weapons retain their own aiming behavior. [Collision patcher](../tools/frontier-client/patch_frontier_collision_vfx.py) · [Asteroid patcher](../tools/frontier-client/patch_frontier_asteroid_visual_scale.py) · [Turret patcher](../tools/frontier-client/patch_frontier_turret_tracking.py) |
| 4 | Industry and Smart Storage | Map the target facility, job, blueprint and storage calls and notices before porting each UI path. Validate lane and blueprint refresh, reopening during a running job, allowed and denied cross-storage transfers, withdrawal retry, and reconnect with an active job. Keep native Digital Chemistry recipe, material picker, timer and withdrawal tests in the acceptance pass. [Industry patcher](../tools/frontier-client/patch_frontier_industry_storage.py) · [Industry job lanes](FRONTIER_SMART_INDUSTRY_JOB_LANES.md) |
| 5 | Dungeon prop holograms and Physics Gun | Validate the target type, Dogma, Creation and localization data and the server's prop actions first. Exercise the shared Michelle preview and interpolation lifecycle together. Check preview cleanup, a second pilot observing the same prop, release, and restart persistence. [Hologram patcher](../tools/frontier-client/patch_frontier_dungeon_prop_hologram.py) · [Physics Gun patcher](../tools/frontier-client/patch_frontier_physics_gun.py) · [Physics Gun plan](PHYSICS_GUN_PLAN.md) |

Use the unmodified 3712181 behavior for each family when the baseline already meets its acceptance checks. Create a target adapter for a reproduced gap with a working server contract. Track missing server support before admitting the corresponding client UI. Keep the 3693609 XMPP port override conditional on an actual port conflict. [3693609 stage policy](FRONTIER_3693609_STAGING.md)

### Verification and rollout

1. Start with the retail archive and a disposable build-numbered stage, for example `StageFrontierClient.ps1 -Build 3712181 -StagingBase _local/frontier-client-port/phase-1`. Start the server with `StartFrontierServer.ps1 -Build 3712181`. Launch with `PlayFrontier.ps1 -Build 3712181 -StagedRoot <candidate> -SettingsProfile EveJSFrontier3712181Phase1`. Use the local CPython 3.12 executable via `EVEJS_FRONTIER_NATIVE_PYTHON312` if launcher discovery needs it. Native runs require the workspace CA trusted by the Windows user and a ready synchronized Sui localnet. [Stage launcher](../StageFrontierClient.ps1) · [Play launcher](../PlayFrontier.ps1)
2. For every admitted family, record the exact source and output member hashes and the expected behavior change. Test the adapter with injected failures in an individual operation and verify that the original client path and unrelated actions remain usable. Use the existing Python adapter suites for behavioral fixtures and add a disposable 3712181 archive test for the target hooks. Verify that a repeated patch changes no bytes, unrelated archive occurrences retain payloads and metadata, and wrong-build, altered, partial or ambiguous inputs reject. [Client adapter resilience](../tools/frontier-client/AGENTS.md) · [Adapter tests](../tools/frontier-client/test)
3. Verify clean staging and the completed-stage upgrade. The 3712181 upgrade handles station cache, dApp configuration and Creation Presets. The transaction verifies the archive, manifest and stage marker after upgrade and restores those three files on failure. Extend the independent verifier with the approved changes for each additional adapter. [Stage transaction](../tools/frontier-client/frontier_windows_client.py) · [Stage verifier](../tools/frontier-client/verify_3693609_stage.py)

On 2026-11-23 the focused Python suites passed 18 tests and the isolated ballpark, Destiny frame and gateway suites passed 15. The base stage verifier checked 437 installed files, all 52,752 cache payloads and 12,349 archive occurrences, with five expected changes. TLS and Authenticode checks passed, as did repeat and restore on disposable copies. Earlier full-suite checks found host restrictions on link creation and failures in legacy Industry/map upgrade and archive-verifier fixtures. Establish the regression baseline on the Windows acceptance host before judging a new port against those suites. [Base stage receipt](../_local/frontier-evidence/3712181/staging-receipt.json)

The Creation Presets upgrade passed the independent scan with six expected archive changes, and the launcher opened the updated client for manual testing. The focused server suite passed 30 tests. [Creation Presets stage receipt](../_local/frontier-evidence/3712181/creation-presets-staging-receipt.json)

The saved deployment referenced chain `ec99d2ed`. With the user's approval, the project published and configured both world package sets on the already-running `75778ffc` chain and synchronized EveJS and the dApp. The current SQLite runtime was reused after taking an integrity-checked backup. The Windows client connected to the loopback server, the user signed in, and the saved ship and HUD rendered in UR7-5FN. The user took over the remaining native checks. [Client run logs](../_local/frontier-evidence/3712181/native-smoke-20261123) · [Server log](../_local/frontier-runtime/3712181/server.stdout.log)

```powershell
$frontierPython = '.\_local\frontier-contract-python312\Scripts\python.exe'
& $frontierPython -B -m unittest discover -s tools/frontier-client/test -p 'test_3712181_*.py'
& $frontierPython -B -m unittest discover -s tools/frontier-client/test -p 'test_frontier_patch_plan.py'
npm run build:server
npm run build:tests
npm run test:frontier-chemistry-3712181
npm run test:frontier-repair-3712181
```

## Generated database and Windows stage

The build 3712181 seed is in `_local/frontier-gameStore/3712181`. It uses the
target catalog and collision bundle with the verified 3551616 geography. The
independent seed verifier checked all 155 generated files, 24,026 systems,
670,973 celestial objects, 7,072 gates, and 103 stations. The original client
Universe readers decoded all 47 detail pages. Verification outputs are in
`_local/frontier-evidence/3712181`.

From the repository root, regenerate into fresh output directories with the
following arguments. The command uses the verified catalog and world above.

```powershell
npm run build:tools
npm run frontier:seed-3712181 -- --world _local/frontier-worlds/3551616-for-3712181/candidate/world.json `
  --catalog _local/frontier-catalogs/3712181 --snapshot _local/frontier-sde/3712181 `
  --out _local/frontier-gameStore/3712181
```

The base stage receipt covers both station-cache and dApp adapters, the copied
cache, both TLS bundles, and the disposable repeat and restore paths. See the
[client-side patch port](#client-side-patch-port) for the native smoke results.

## Sui world compatibility

The `world-stuff-0607` merge removed `contracts/world`, which the game server,
Smart Assembly dApp, builder extensions, and ten feature contracts still use.
The port restores that package from `world-stuff-001` and publishes it alongside
the modular 0607 packages on one localnet. Gameplay uses the restored package
and its extensions. The modular SDK reads `world-contracts/deployments/localnet/world.json`.

```powershell
npm run frontier:world -- up --build 3712181
npm run frontier:world -- status --build 3712181
```

The sync checks that both deployments have the same chain identifier and binds
their artifacts to the build-specific server config. It also refreshes the dApp's
gameplay package IDs. The 25 `smartDeployable.createOnChain` type IDs from the
client's `spacecomponentsbytype.fsdbinary` match the deployed assembly energy
catalog. Build 3712181 uses that catalog with its original build recorded in
the synchronized config.

The build selects the verified cycle-7 public gateway descriptors for assembly
requests and authenticated wallet reports. MachoNet sends
`smart_assembly_base_dapp_url` to the native client. The packaged `zk_signer.exe`
derives the expected local wallet and signs the gameplay transaction format.
The Docker localnet completed publish, configure, seed, and sync. EveJS created
and recovered a test character through live Sui gRPC, and the dApp loaded the
same deployment. Native gameplay requires a Windows session with the staged client.

## Digital Chemistry

The [Smart Assembly production audit](FRONTIER_3712181_SMART_ASSEMBLY_PRODUCTION_AUDIT.md) lists the built-in Chemistry facilities, fitted production hosts, and remaining legacy Industry routes by type ID.

The retail 3712181 catalog provides built-in recipes for five deployed assemblies and fitted recipes for four Creation module types. The port uses the `digitalChemistry` Macho service for built-in jobs and `digital_chemistry_*` Creation abilities for fitted jobs. Of the 207 retail recipes, 205 have a facility assignment. Recipes 2 and 11 have none. The client and server planners agreed on all 205 assigned recipes using the same default ingredients, including the variable yields from reprocessing Inkstone and the remote hull repairer from recipe 248. [Retail catalog](../server/src/services/frontier/data/chemistry3712181.json) · [Planner](../server/src/services/frontier/digitalChemistry3712181Plan.ts)

The local catalog includes the published printers and refineries' complete Industry and Chemistry recipe sets, all 117 Assembler recipes, all three Nursery Shell recipes, all 26 shipyard recipes, and both Field facilities' historical and Emergency module recipes. The fitted Emergency modules also include their full historical catalogs. The fitted standard and Heavy production modules offer the converted recipes of their corresponding deployed tiers. Refresh a stopped 3712181 stage with `PatchFrontierClientTrust.ps1 -Build 3712181 -StagedRoot <stage-root>` to load the full catalog in the deployed owner panels and fitted recipe picker. The same command upgrades stages with earlier conversion catalogs. New Berth jobs require `EVEJS_FRONTIER_LOCAL_SHIPYARD_ENABLED=true`. Run the conversion tests against the generated `3712181` game store after building the server and tests. [Published facilities](FRONTIER_3712181_SMART_ASSEMBLY_PRODUCTION_AUDIT.md#published-production-assemblies) · [Emergency modules and Nursery](FRONTIER_3712181_SMART_ASSEMBLY_PRODUCTION_AUDIT.md#emergency-module-and-nursery-cutover) · [Standard fitted modules](FRONTIER_3712181_SMART_ASSEMBLY_PRODUCTION_AUDIT.md#standard-fitted-printer-and-refinery) · [Heavy fitted modules](FRONTIER_3712181_SMART_ASSEMBLY_PRODUCTION_AUDIT.md#fitted-heavy-printer-and-heavy-processor) · [Field facilities](FRONTIER_3712181_SMART_ASSEMBLY_PRODUCTION_AUDIT.md#field-printer-and-field-refinery-conversion) · [Berth conversion](FRONTIER_3712181_SHIPYARD_PRODUCTION_PLAN.md#digital-chemistry-implementation)

```powershell
$env:EVEJS_TEST_STORE_BASELINE_ROOT = '_local/frontier-gameStore/3712181'
node scripts/Tests/run-isolated-tests.js server/tests/frontierDigitalChemistry3712181PublishedFacilities.test.js server/tests/frontierDigitalChemistry3712181LegacyAssemblies.test.js server/tests/frontierDigitalChemistry3712181ShipyardDelivery.test.js server/tests/frontierDigitalChemistry3712181FieldFacilities.test.js server/tests/frontierDigitalChemistry3712181FittedFacilities.test.js server/tests/frontierHeavyCreationModules3712181.test.js
```

Jobs debit inputs and record their frozen plan in one SQLite transaction. Discontinuation finishes the run in progress. Withdrawal delivers the produced items and unused material together, and a full destination leaves the job available for retry. Variant inventory rows retain their actual quantity and properties across moves and server restarts. The client reads these via `invbroker.GetVariantDetails`. Inputs and destinations use the pilot's authorized local inventory. Chain-custodied and virtual bays require separate transfer support.

The Hull Repairer and Cutting Laser have an optional material picker and stat preview in Digital Chemistry. Standard production starts with the required materials alone. Already-paid Industry jobs retain their saved bonuses and use Industry recovery. [Optional production plan and validation](FRONTIER_OPTIONAL_PRODUCTION_INPUTS.md)

Run the chemistry suite from the repository root. It exercises the Macho assembly calls, fitted Creation abilities, inventory detail requests and the timer and withdrawal paths against an isolated store.

```powershell
npm run build:server
npm run build:tests
npm run test:frontier-chemistry-3712181
```

To regenerate the catalog or produce reference plans with the installed client, use 64-bit Windows CPython 3.12. The server reads the checked-in JSON at runtime.

```powershell
& .\_local\frontier-contract-python312\Scripts\python.exe -I -B tools/frontier-static/export_chemistry_3712181.py `
  --client-root 'clientbuilds/EF-3712181/EVE Frontier/stillness' `
  --reference-plans _local/3712181-chemistry-all-oracles.json
$env:EVEJS_CHEMISTRY_REFERENCE_PLANS = (Resolve-Path _local/3712181-chemistry-all-oracles.json).Path
npm run test:frontier-chemistry-3712181
```

## Remote hull repair

On `frontier-3712181`, the stock Reiver (97520) has a Weapon Receiver (95303) with an empty weapon hardpoint. Attach a Remote Hull Repairer (98295), switch on the receiver and load Focused Repair Charges (98325). Aim at a damaged ship or completed Smart Assembly and hold fire. Digital Chemistry recipes 248 and 249 produce the module and charges. [Fitting and ammunition tests](../server/tests/frontierRemoteRepair3712181.test.ts)

The beam stops at the first collidable object. Each four-second cycle consumes one charge and 12.5 GJ. The loaded module has a 5 km range and starts at 54 hull HP per cycle. Sustained fire ramps output to 1.2963 times base after 16 seconds. [Extracted Dogma and beam profile](../server/src/services/frontier/data/remoteRepair3712181.json)

The server applies the receiver's remote repair impedance, caps restoration at missing hull HP, persists the resulting condition and sends the recipient's hull update. The firing pilot receives `OnRemoteRepairBeamTick(module_id, target_ball_id, share)`. The client displays the share as a percentage. The server defines it as HP actually restored divided by the beam's available repair that cycle. The packaged client supplies the display contract and leaves the allocation rule unspecified.

After building the server and tests, run `npm run test:frontier-repair-3712181` for the two-pilot service tests in an isolated store. To reproduce the static data, use the same x64 Python 3.12 environment as the chemistry exporter. [Exporter](../tools/frontier-static/export_remote_repair_3712181.py)

```powershell
& .\_local\frontier-contract-python312\Scripts\python.exe -I -B tools/frontier-static/export_remote_repair_3712181.py `
  --client-root 'clientbuilds/EF-3712181/EVE Frontier/stillness'
```

## Reproducing the first milestone

Use Node.js 24 with the repository's locked development dependencies. This checkout has a local CPython 3.12.10 environment with protobuf 7.36.0 in `_local/frontier-contract-python312`. The exporter finds it automatically. On another machine, install the same dependency in a CPython 3.12 environment and set `EVEJS_FRONTIER_PYTHON312` to its Python executable.

```powershell
$client = (Resolve-Path 'clientbuilds/EF-3712181/EVE Frontier/stillness').Path
npm run build:tools
npm run frontier:discover -- --build 3712181 --client-root "$client" --json
npm run frontier:contracts -- --build 3712181 --client-root "$client"
npm run frontier:host -- server status --build 3712181
```

The export command above creates a fresh snapshot. To replace an existing exporter-owned snapshot, pass `--force`. To select the registered identity directly in the server environment, set `EVEJS_CLIENT_BUILD_PROFILE=frontier-3712181`. To reproduce the source inventory, run the inspector against the same client.

```powershell
& .\_local\frontier-contract-python312\Scripts\python.exe -I -B tools/frontier-contracts/inspect_frontier_source.py `
  --client-root $client --out _local/frontier-evidence/3712181/source-manifest.json `
  --inventory-out _local/frontier-evidence/3712181/archive-inventory.json
```

Native Windows login, ship rendering and the HUD were observed in UR7-5FN. The remaining native checks are acceleration, turns, stop, dock/undock and reconnect to the same saved ship.
