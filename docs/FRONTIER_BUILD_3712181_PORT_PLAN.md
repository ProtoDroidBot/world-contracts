# Port Stillness 3712181 to the EF server

Assessed 2026-11-21 on branch `3712181` at `4b72bcd`. Run commands from `G:\Codex\EveJSFrontierstuff\3712181`. The supplied Windows client is `clientbuilds/EF-3712181/EVE Frontier/stillness`. Its sibling `ResFiles` and `index_stillness.txt` belong to that installation. The prior client used for the comparisons below is `../3693609/clientbuilds/EF-3693609/stillness`.

**Discovery, contract export and server registration are complete.** The supplied Windows client resolves as Stillness 3712181. Two exports produced identical contents for all six payload files. The host and Windows launcher select `frontier-3712181` with version 20.04, MachoNet 489 and birthday 170472. The first playable milestone is a fresh Windows login into UR7-5FN with the pilot's ship present and moving correctly. [Source manifest](client-builds/E6C7mc-Stillness-3712181/source-manifest.json) · [Contract export receipt](client-builds/E6C7mc-Stillness-3712181/contract-receipt.json)

## Starting point

The 3693609 port is the immediate implementation baseline. Its recorded Windows run reached human login, the imported space scene, Reiver construction, restoration and boarding, ordinary acceleration and stop, 216 m³ cargo display and Weapon Receiver power toggling. Warp, structural INSTALL and native partial-stack moves remained open. Custom strafe was disabled following a movement jump. In the server registry, 3693609 enables the shared public gateway. Economy, voxel mining and progression still select 3640684 only. These give the new port specific regressions to reproduce and a separate backlog of unfinished features. [Native validation](FRONTIER_3693609_NATIVE_VALIDATION.md) · [Flight, inventory and fitting](FRONTIER_3693609_FLIGHT_INVENTORY_FITTING.md) · [Capability registry](../server/src/config/clientBuildProfiles.ts)

Discovery now records the geography and collision files that the client supplies. An indexed channel with a missing cache rejects an unrelated ancestor cache. The combined static extractor still checks its required inputs. The contract exporter resolves dependencies for all 949 descriptors and writes a second set containing the 190 public descriptors and their four dependencies. The index identifies 291 selected client modules. The server catalog records packaged client implementations of Digital Chemistry and aimed weapons. All four server capability gates for this build await runtime validation. [Discovery](../tools/frontier-static/lib/frontier-client-discovery.mts) · [Contract exporter](../tools/frontier-contracts/dump_frontier_contracts.py) · [Server catalog](../server/src/config/clientBuildCatalog.json)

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
| Windows launch | Stage, Play and Stop select the worktree-owned stage specifically for 3693609. The isolated runtime also pins that build's profile, contracts, world and seed. | Select the new build consistently in those entry points. Verify a separate Windows stage against the target inputs and local TLS configuration, then launch it with target-specific settings and logs. [Stage launcher](../StageFrontierClient.ps1) · [Play launcher](../PlayFrontier.ps1) · [Runtime](../scripts/FrontierWorld/runtime-3693609.ts) |
| First space scene | The three Python ballpark bootstrap modules have identical payloads after their headers. The server selects its readiness check and 141-byte Destiny state header only for 3693609. The target ships a different `_destiny.pyd` and its navigation integration adds `DoBallsAdded`. | Exercise `GetFormations`, the current-system ballpark bind and the first `AddBalls2`/`SetState` pair in order. Verify the ego ship appears and responds to input on first login and after boarding or undocking. [Readiness selection](../server/src/services/ship/destinyCompatibility.ts) · [Wire profile](../server/src/space/destiny/stream/frontier3693609WireProfile.ts) |
| Gateway and geography | Gateway routing has manifests for 3640684 and 3693609. The world loader accepts those same two target builds. Scan discovery checks the 3693609 donor profile explicitly. | Bind the target descriptors and new donor composition to their own profiles. Test authenticated current-system detail, map pages, reveal notices and reconnect with a 3712181 session. [Gateway selection](../server/src/_secondary/express/gatewayServices/frontierContractProfile.ts) · [World loader](../server/src/services/frontier/explorationWorld.ts) · [Scan discovery](../server/src/services/frontier/explorationDiscovery.ts) |
| Digital Chemistry | The server loads 207 authored recipes and 254 default neotypes for 3712181. Nine facilities have 629 recipe assignments. | Implemented and tested offline. Verify the recipe window, material picker, timer and withdrawal in a staged Windows session. [Catalog exporter](../tools/frontier-static/export_chemistry_3712181.py) · [Job runtime](../server/src/services/frontier/digitalChemistry3712181Runtime.ts) |
| Remote hull repair | The Remote Hull Repairer uses held-beam effect `13067`. When the first collision is a damaged ship, the server repairs its hull and reports the delivered output to the firing pilot. | Verified through the native service entry points with two simulated pilots. A two-client Windows HUD and beam-visual check remains open. [Beam runtime](../server/src/services/frontier/skillShotRuntime.ts) · [Integration tests](../server/tests/frontierRemoteRepair3712181.test.ts) |

## Implementation sequence

1. **Completed — discover, export and register.** The archive inventory is under `_local/frontier-evidence/3712181`. The contract snapshots are under `_local/frontier-contracts/3712181`. The checked-in receipts bind those outputs to the supplied client archive. [Source inspector](../tools/frontier-contracts/inspect_frontier_source.py) · [Target contract receipt](client-builds/E6C7mc-Stillness-3712181/contract-receipt.json)

2. **Prepare a Windows stage.** Use a copied cache and a worktree-owned stage at `_local/frontier-client-stage/3712181`. Bind its marker to the target channel, archive, executable, native modules and source hashes. Reassess the supported local client configuration, certificate trust, docking/feature settings, XMPP port and strafe policy against this build. Make staged changes reversible and preserve certificate and manifest verification. Exit when source files still hash correctly, mismatched inputs reject, repeat staging gives the same result, restore recovers the originals and the staged client trusts the local server. Record native launch separately from file verification.

3. **Export target catalogs and compose the world.** Adapt the geography-independent exporter behind `frontier:catalogs-3693609` to select the exact target identity, inputs and output path. The standalone reader in the neighboring 3693609 worktree validated 91 of 108 target `.fsdbinary` tables, 85 with named layouts and six with physical field layouts only. Its 17 unsupported layouts include types, Dogma effects, recipes, inputs, outputs and facilities. The target supplies matching native loader files for all 18 changed `.fsdbinary` tables. Verify the loaders against the target index and export the missing tables, or update the standalone layouts. The other four changed static resources are SQLite caches. Compare normalized rows by ID and recheck localization, fitting requirements, recipe inputs/outputs and Dogma references. [Catalog exporter](../tools/frontier-static/export_frontier_catalogs_3693609.py) · [Standalone reader invocation](../tools/frontier-static/README.md)

   Carry forward the selected **3551616 FSD** geography. The target checkout lacks the import, composed world and generated seed. The documented import was also absent in the adjacent 3693609 and main worktrees, and the donor installation was absent at the path in the receipt. Recover the 39-file import and verify it against the receipt, or regenerate it from the exact donor. This blocks the proposed full world and live scene. Discovery, contracts, staging and target catalogs can proceed independently. Build `3551616-fsd-for-3712181-v1` with target metadata. Recheck the 17 used type mappings, positions, parent IDs, reciprocal gates, bootstrap references and radii. Retain dungeon definitions separately from authored site placements. Validate all 24,026 donor systems through the target Universe reader and generate a fresh seed. [Donor receipt](client-builds/Era6Cycle7x-Umb-3551616/import-for-3693609/validation-receipt.json) · [World conversion](FRONTIER_3693609_WORLD.md)

4. **Validate transport and the first scene.** Compare complete protobuf descriptors and dependencies, remote call shapes, Macho handshake and Universe FlatBuffers. Verify request, response, error and notice fixtures, ownership checks and reconnect behavior against the target. Admit the shared gateway for 3712181 after those tests pass. Recheck the 3693609 bootstrap ordering from `GetFormations` through ballpark readiness, `AddBalls2` and `SetState` against the new Destiny library. Capture a Windows login showing the ego ship, HUD, imported planet and current-system detail in UR7-5FN. Exercise acceleration, stop and turns, and verify the client/server strafe policy together. [Gateway implementation baseline](FRONTIER_3693609_IMPLEMENTATION.md) · [Native scene and movement baseline](FRONTIER_3693609_NATIVE_VALIDATION.md)

5. **Carry gameplay forward by feature.** Audit both the capability registry and direct 3693609/3640684 conditionals. Port and test the target-supported behaviors below. Record each result as offline, native or pending.

   | Area | First acceptance checks |
   | --- | --- |
   | Creation, inventory and fitting | Build, restore and board a Reiver. Verify target-derived capacity, fuel use, receiver power toggles, partial-stack moves and structural INSTALL through the native UI and after restart. |
   | Combat, industry and economy | Trace new remote-repair targeting, effects and HUD feedback from the client to the responsible service. Verify supported repair behavior with two pilots. Exercise affected Dogma, chemistry, production recipes, item debits/credits, cancellation and duplicate requests against target catalogs. |
   | Flight, discovery and resources | Check warp speed, fuel/capacitor and arrival clearance, gate travel and docking/refuel. Validate scans, map reveals, voxel extraction and scoop accounting where the world has verified placements. |
   | Progression, structures and chain | Validate shell/crown/medical flows, trade and claims, Smart Assembly ownership, storage, industry, network energy and gate operations. Verify Sui/dApp identity, signing, confirmation and recovery in the selected local world. |

6. **Run acceptance in an isolated runtime.** Put contracts, catalogs and stages under their respective `_local/frontier-{contracts,catalogs,client-stage}/3712181` directories. Give the world, seed, mutable SQLite store, settings and logs their own target paths. Bind runtime ownership to the world and seed hashes and select available loopback ports. Add a focused 3712181 runner, set `EVEJS_FRONTIER_CONTRACT_INDEX` to the target export, and retain the 3693609 runner as a regression check. Run typecheck/build, affected discovery/host/staging tests, target contract and data fixtures, then native Windows acceptance including a second client, disconnect/reconnect, server restart and rollback to the previous profile. Publish the feature results and remaining gaps before considering a default change.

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
same deployment. Windows login and a native gameplay session remain pending
with the world data and staging work above.

## Digital Chemistry

Build 3712181 uses the `digitalChemistry` Macho service for five deployed assemblies and seven `digital_chemistry_*` Creation abilities for four fitted module types. Selecting `frontier-3712181` loads the checked-in catalog. Of the 207 authored recipes, 205 have a facility assignment. Recipes 2 and 11 have none. The client and server planners agreed on all 205 assigned recipes using the same default ingredients, including the variable yields from reprocessing Inkstone and the remote hull repairer from recipe 248. [Catalog](../server/src/services/frontier/data/chemistry3712181.json) · [Planner](../server/src/services/frontier/digitalChemistry3712181Plan.ts)

Jobs debit inputs and record their frozen plan in one SQLite transaction. Discontinuation finishes the run in progress. Withdrawal delivers the produced items and unused material together, and a full destination leaves the job available for retry. Variant inventory rows retain their actual quantity and properties across moves and server restarts. The client reads these via `invbroker.GetVariantDetails`. Inputs and destinations use the pilot's authorized local inventory. Chain-custodied and virtual bays require separate transfer support.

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

On `frontier-3712181`, the stock Reiver (97520) has a Weapon Receiver (95303) with an empty weapon hardpoint. Attach a Remote Hull Repairer (98295), switch on the receiver and load Focused Repair Charges (98325). Aim at a damaged ship and hold fire. Digital Chemistry recipes 248 and 249 produce the module and charges. [Fitting and ammunition tests](../server/tests/frontierRemoteRepair3712181.test.ts)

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

Native Windows acceptance is pending. It requires a fresh login to UR7-5FN, a visible pilot ship and HUD, current-system map detail, working acceleration, turns and stop, and a reconnect to the same saved ship.
