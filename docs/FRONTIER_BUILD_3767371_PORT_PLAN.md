# Port Stillness 3767371 to the custom Frontier server

**Status, 2026-12-01.** This worktree has the `frontier-3767371` profile, generated catalogs and contracts, composed world, SDE snapshot and initialized game store. The target Docker image and standalone client archive are prepared. The RASP field route, scoped Berth job and initial Mini Printer and Printer workflows passed offline checks. The separate Sui world is published and synchronized. The exact Windows native profile and all 15 standard Stillness code adapters pass offline verification on the isolated stage. The separate legacy ship Creation fitting transaction also passed. Native launch and gameplay qualification remain pending. [Measured build comparison](FRONTIER_BUILD_3767371_COMPARISON_EVIDENCE.json)

## Rebase decision

**Keep the existing merge and port the build-specific differences in place.** The `3767371custom` merge commit `4af35ff` has `3712181` at `64dffe3` as its second parent. The merge already included the 3712181 Chemistry source, data, tests, client adapters and submodule pins. Git reports zero donor-only commits. The adapter port uses the exact 3767371 archive and target retail data.

Use the current target worktree as the implementation starting point. Before the assessment, 45 tracked files had content changes after ignoring end-of-line whitespace, and the Compose override, composed-world profile and RASP assessment were untracked. Capture the reviewed target changes as a separate integration checkpoint before Chemistry work. Retain the build receipts and generation steps for the ignored `_local` artifacts. The `d88b858` snapshot in the comparison baseline below remains the reference for the retail comparison. [Target Compose override](../compose.frontier.3767371.yaml) · [Composed-world profile](../server/src/services/frontier/explorationWorld3767371Profile.json) · [RASP assessment](FRONTIER_3767371_RASP_BERTH_CHEMISTRY_ASSESSMENT.md)

## Implemented offline

| Artifact | Worktree path and result |
| --- | --- |
| Native catalogs | `_local/frontier-catalogs/3767371`. The exporter verified the installed input hashes before and after reading them and normalized 27 tables. The retail catalog has 33,095 type rows. |
| Contracts | `_local/frontier-contracts/3767371`. The full and public protobuf exports match 3712181. The target index and manifest identify build 3767371. |
| Composed world | `_local/frontier-worlds/3551616-for-3767371/candidate/world.json`. The exact 3712181 composition supplied the 3551616 geography. The output records both upstream receipts and the verified target catalog crosswalk. Its world revision is `bc2740e43ca5629f524cfd7dd0ded5dce9176ffe2f53cb2a70be465947df3706`. [Registered world profile](../server/src/services/frontier/explorationWorld3767371Profile.json) |
| Static snapshot and seed | `_local/frontier-sde/3767371` and `_local/frontier-gameStore/3767371`. The seed binds to the world revision and collision bundle. It has 24,026 systems, 670,973 celestial objects, 7,072 gates and 103 stations. The bootstrap starts at station `64000001` in `UR7-5FN`. The independent verifier checked all 40 snapshot files and 155 game-store files. The world loader resolved the starting station and encoded both chart and detail data offline. Evidence is under `_local/frontier-evidence/3767371`. |

The profile selects the verified cycle-7 gateway, initial scene and Destiny framing, Creation layout/power and native fuel attributes. The Windows and shared host paths select the target world, seed and contracts. The [Compose override](../compose.frontier.3767371.yaml) selects `evejs-frontier-local:3767371` and the target game data volume and Sui network. The deployment used local `world-contracts` revision `ff2e743`, which lists 3767371 as compatible after an offline comparison of all 25 chain-backed assembly component records against 3712181. The parent repository pins `6913737`. Target qualification of existing 3712181-only customizations, including legacy hull layouts, remote repair and Smart Assembly extensions, is pending.

A second export produced the same catalog manifest, world, registered profile and SDE composition manifest. Of 155 regenerated game-store data files, 117 matched byte for byte. The other files differed only in generation timestamps, bootstrap timestamps or the output snapshot's directory name. The focused profile, wire, host, RASP and 3712181 Berth tests passed. The broader static suite has a pre-existing failure in `legacy-universe.test.mts`, which calls the unexported `solarSystemRecord` helper.

### Separate localnet and Windows stage

The [Sui Compose project](../compose.sui.3767371.yaml) uses the external `evejs-sui-3767371` ledger volume and a dedicated indexer. On this host, the RPC, faucet and GraphQL ports are `19000`, `19123` and `19125` on loopback. To start the existing ledger, run `docker compose --env-file _local/frontier-sui/3767371/compose.env -f compose.sui.3767371.yaml up --detach`. Keep the private environment file and the ledger volume together. Set `EVEJS_SUI_DOCKER_NETWORK=evejs-sui-3767371` when rendering the game Compose files. Set `EVEJS_SUI_RPC_URL=http://127.0.0.1:19000` when running the host-side world sync. [Persistent localnet workflow](FRONTIER_WORLD_SYNC.md#run-sui-in-docker-with-persistent-storage)

The stage at `_local/frontier-windows-stage/3767371` was created with `StageFrontierClient.ps1 -Build 3767371 -NoPatch` and a copied resource cache, then patched with the exact target native profile and the docking/features archive plan. Stage verification passed for the native target, archive members, refreshed manifest, certificate chains and all 49,078 resource-index entries. Retail fingerprints are unchanged, and transaction backups remain under the stage's `.evejs-backups`. The standalone Berth archive at `_local/frontier-client-catalog/3767371/berth-deployment/code.ccp` remains a separate artifact; installing it and validating gameplay are pending.

Standalone retail copies such as `clientbuilds/EF-3767371-Staging` retain their release channel through a single co-located `index_stillness.txt`. Discovery validates its `start.ini`, `code.ccp` and native-blue entries before reporting `stillness`; the folder name is not the release identity. Existing stage markers that recorded the folder name can recover through the same index checks plus every exact profile SHA-256, identity and isolation check. A successful patch records the canonical channel inside the existing backup/rollback transaction. The previously blocked `clientbuilds/stage2/3767371` stage now passes full patch verification with `sourceChannel: stillness`; its source copy remains unchanged. The report is `_local/frontier-evidence/3767371/stage2-verification.json`.

The [native profile](../tools/frontier-client/blue-pyd.3767371.patch.json) was derived from the exact source binary's string references and unwind bounds. Its [source receipt](client-builds/E6C7mc-Stillness-3767371/source-manifest.json) and [control-flow evidence](client-builds/E6C7mc-Stillness-3767371/native-pe-evidence.json) pin the build, input hashes and negative-error path. Independent disposable-copy checks passed patch/check/repeat/restore, tamper rejection and byte-change limits for both the binary and its cache entry. Reports are in `_local/frontier-evidence/3767371/native-pe-verification.json` and `stage-verification.json`.

Reproduce the native checks with the pinned analysis dependencies, or check the existing stage through the Windows wrapper. In the Codex sandbox, the current-user CA trust count is zero, so only staged-bundle trust is qualified here; normal launch still requires the checkout's CA in the Windows current-user root store. A short temporary directory avoids Windows path limits during the disposable-copy verifier.

```powershell
$python = './_local/frontier-python312/Scripts/python.exe'
$source = '../EveJS-Frontier/clientbuilds/EF-3767371/EVE Frontier/stillness'
& $python -B tools/frontier-client/derive_3693609_native.py --build 3767371 --client-root $source
$savedTemp, $savedTmp = $env:TEMP, $env:TMP
New-Item -ItemType Directory -Force './_local/tmp' | Out-Null
try {
  $env:TEMP = $env:TMP = (Resolve-Path './_local/tmp').Path
  & $python -B tools/frontier-client/verify_3693609_native.py --build 3767371 --client-root $source `
    --report '_local/frontier-evidence/3767371/native-pe-verification.json'
} finally { $env:TEMP = $savedTemp; $env:TMP = $savedTmp }
./PatchFrontierClientTrust.ps1 -StagedRoot './_local/frontier-windows-stage/3767371' -Build 3767371 -Check -SkipRootTrust
```

The focused native-profile, archive, patch-plan and Windows-helper Python tests passed. The broader Node Windows suites recorded 13 passes and nine failures: seven Windows sandbox/fixture failures and two pre-existing assertions that still expect hard-coded server ports. The 3767371 copied-cache staging regression passed.

The stock copy at `clientbuilds/EF-3767371-Staging` retains the retail boot configuration and signed manifest. The read-only checker pins the full manifest SHA-256 and validates all 427 file digests recorded in it.

```powershell
python -B tools/frontier-client/frontier_windows_client.py check-retail-3767371-manifest `
  --staged-root 'clientbuilds/EF-3767371-Staging'
```

### Upgrade a staged client

The existing `clientbuilds/stage2/3767371` stage was upgraded in place and verified with all 15 standard adapters plus legacy ship Creation fitting. The archive audit accounted for all 12,350 entries, with changes confined to the 40 selected members. The retail archive matched its original SHA-256. Each transaction recorded a backup of the staged archive, manifest and marker. [Archive audit](../_local/frontier-evidence/3767371/stage2-adapter-archive-audit.json)

Fresh Windows stages receive the standard adapters through `StageFrontierClient.ps1`. For an existing stopped stage, the same command upgrades its archive, or use the direct upgrade below. Legacy ship Creation fitting is a separate opt-in transaction.

```powershell
$python = './_local/frontier-python312/Scripts/python.exe'
$stage = 'clientbuilds/stage2/3767371'
& $python -B tools/frontier-client/frontier_windows_client.py adapters-upgrade --staged-root $stage
& $python -B tools/frontier-client/frontier_windows_client.py legacy-ship-creation-fitting --staged-root $stage
& $python -B tools/frontier-client/frontier_windows_client.py check --staged-root $stage
```

On the 3767371 server, enable `EVEJS_FRONTIER_3767371_RETAIL_CHEMISTRY_ENABLED` for new retail and converted Chemistry jobs and `EVEJS_FRONTIER_LOCAL_SHIPYARD_ENABLED` for new Berth jobs. The 3767371 Compose override defaults both flags to false. The corresponding legacy Industry recipe selection remains available while each flag is off. Paid jobs retain their recovery paths.

### Legacy hull rollout

The 3767371 server and the staged client publish the hulls in the table and Runner from a shared list. Run the standard stage upgrade on a stopped client stage to install both the type publication and Chemistry recipe overlays. Enable `EVEJS_FRONTIER_LOCAL_SHIPYARD_ENABLED` to start the new recipes through Digital Chemistry. [Publication list](../server/src/services/frontier/data/legacyShipPublication3767371.json) · [Local recipes](../server/src/services/frontier/data/legacyShipyardRecipes3767371.json)

| Hull | Facilities | Recipe ID | Local cost and duration source |
| --- | --- | ---: | --- |
| Crawler `84213` | Mini Berth | `10084213` | Runner `10084216`, 50 seconds |
| Jauv `77799` | Mini Berth | `10077799` | Reflex `1009`, 50 seconds |
| Flegel `82431` | Berth and Heavy Berth | `10082431` | MAUL `1233`, 230,063 seconds |
| Samoskyd-1 `81810` | Berth | `10081810` | LORHA `1228`, 8,320 seconds |
| Harpia `82427` | Berth | `10082427` | TADES `1230`, 99,136 seconds |
| Axte `82483` | Heavy Berth | `10082483` | Chumaq `1234`, 324,000 seconds |
| Caruda `81907` | Heavy Berth | `10081907` | Chumaq `1234`, 324,000 seconds |
| Grus `81906` | Heavy Berth | `10081906` | Chumaq `1234`, 324,000 seconds |

The Heavy Berth jobs deliver Caruda and Grus directly into the same stock Chumaq cargo hold. The server check measured one 50,000 m³ package per job and 100,000 m³ used out of 312,000 m³. [Cargo delivery check](../server/tests/frontier3767371BerthChemistry.test.ts)

Run the server checks against the generated 3767371 baseline on Node 24. The flight suite uses provisioned hulls to exercise conventional assembly, fitting, fuel, movement, warp, docking and reconnection. The Chemistry suite checks the facility assignments and produces and delivers packaged ships using the normal job service. It also exercises MAUL at both Berths and Chumaq at Heavy Berth. [Flight checks](../server/tests/frontier3712181UnpublishedLegacyShips.test.ts) · [Production checks](../server/tests/frontier3767371BerthChemistry.test.ts)

```powershell
$env:EVEJS_TEST_STORE_BASELINE_ROOT = '_local/frontier-gameStore/3767371'
$env:EVEJS_TEST_3712181_UNPUBLISHED_LEGACY = $null
$env:EVEJS_TEST_3767371_UNPUBLISHED_LEGACY = '1'
$env:EVEJS_TEST_3767371_BERTH_CHEMISTRY = '1'
npm run test:isolated -- --test-concurrency=1 server/tests/frontier3712181UnpublishedLegacyShips.test.js server/tests/frontier3767371BerthChemistry.test.js
```

The Nebula pilot still uses its separately audited 2703993 content, store and 3712181 deployment. [Nebula candidate](FRONTIER_2703993_CONTENT_CONVERSION_PLAN.md)

### Build standalone client archives

The 3767371 standard stage installs the same 15 adapter families as 3712181. Each adapter verifies the exact 3767371 source members. Production overlays use the target retail catalog and its own default properties, including the regular Berth's 3767371 RASP recipe. The standalone commands below still build the scoped research variants from retail. [RASP archive and tests](FRONTIER_3767371_RASP_BERTH_CHEMISTRY_ASSESSMENT.md#use-and-verify-the-scoped-port)

Use CPython 3.12 and choose a fresh output directory for each build.

```powershell
$stock = '../EveJS-Frontier/clientbuilds/EF-3767371/EVE Frontier/stillness/code.ccp'
$profiles = '_local/frontier-client-catalog/3767371/patch-profiles-rebuild'
$expectedStock = '7C43D81DB6D05C3F3984FDA56C896195687716734CD875B9691BBA09EA18AFC4'
if ((Get-FileHash -Algorithm SHA256 -LiteralPath $stock).Hash -ne $expectedStock) { throw 'Unexpected stock archive SHA-256' }
if (Test-Path -LiteralPath $profiles) { throw 'Choose a fresh output directory' }
New-Item -ItemType Directory -Path "$profiles/baseline", "$profiles/rasp-catalog", "$profiles/berth-deployment" | Out-Null

$baseline = "$profiles/baseline/code.ccp"
Copy-Item -LiteralPath $stock -Destination $baseline
python -I -B tools/frontier-client/patch_frontier_docking.py --build 3767371 --archive $baseline
python -I -B tools/frontier-client/patch_frontier_features.py --build 3767371 --archive $baseline
python -I -B tools/frontier-client/patch_frontier_docking.py --build 3767371 --archive $baseline --check
python -I -B tools/frontier-client/patch_frontier_features.py --build 3767371 --archive $baseline --check

python -I -B tools/frontier-client/prepare_3767371_rasp_berth_catalog.py --source-archive $stock `
  --output-archive "$profiles/rasp-catalog/code.ccp"
python -I -B tools/frontier-client/prepare_3767371_rasp_berth_catalog.py --source-archive $stock `
  --output-archive "$profiles/berth-deployment/code.ccp" --berth-deployment
```

### Regenerate the target artifacts

Use Node 24.x x64 and Windows x64 CPython 3.12. The registered world profile pins the catalog manifest, which records the decoder version. The artifact here was generated with CPython 3.12.10. Build the server and tools via `npm run build:server` and `npm run build:tools` after installing the repository dependencies. For the contract exporter, set `EVEJS_FRONTIER_PYTHON312` to an isolated CPython 3.12 with protobuf installed. Generate into fresh output directories.

```powershell
$install = '..\EveJS-Frontier\clientbuilds\EF-3767371\EVE Frontier'
$donor = '..\EveJS-Frontier\_local\frontier-worlds\3551616-for-3712181\candidate\world.json'
$catalog = '_local/frontier-catalogs/3767371'
$world = '_local/frontier-worlds/3551616-for-3767371/candidate'
$sde = '_local/frontier-sde/3767371'
$seed = '_local/frontier-gameStore/3767371'

npm run frontier:catalogs-3767371 -- --client-root $install
npm run frontier:contracts -- --build 3767371 --client-root $install
python -I -B tools/frontier-static/build-3712181-world.py --build 3767371 --donor-world $donor `
  --catalog $catalog --out "$world/world.json" --report "$world/build-report.json" --profile "$world/profile.json"
npm run frontier:seed-3767371 -- --world "$world/world.json" --catalog $catalog --snapshot $sde --out $seed
python -I -B tools/frontier-static/verify_3693609_seed.py --build 3767371 --world "$world/world.json" `
  --catalog $catalog --snapshot $sde --generated $seed --report '_local/frontier-evidence/3767371/seed-verification.json'
```

## Comparison baseline

| Input | What was compared |
| --- | --- |
| Server and customizations | `C:\Users\ProtoDroid\Downloads\ce4\3767371custom`, branch `3767371custom`, commit `d88b858cee36fddeb88cd0db5487c684e533e59f`. Its registered Stillness profile and custom gameplay target 3712181. The sibling `3712181` branch is one documentation commit ahead (`64dffe3`). |
| Retail baseline | `..\EveJS-Frontier\clientbuilds\3712181\EVE Frontier\stillness`. Its `code.ccp` SHA-256 matches the [checked-in 3712181 receipt](client-builds/E6C7mc-Stillness-3712181/contract-receipt.json). The separately customized `EF-Staging-3712181` installation was excluded from the retail comparison. |
| Retail target | `..\EveJS-Frontier\clientbuilds\EF-3767371\EVE Frontier\stillness`, with `ResFiles` and `index_stillness.txt` in the parent. `start.ini` gives build and sync `3767371`, `FRONTIER`, version `20.04`, region `ccp`, branch `//frontier/cycle-7`. The intermediate retail `EF-3746036` narrows down when changes appeared. |

### What the installed files establish

| Surface | 3712181 → 3767371 | Port implication |
| --- | --- | --- |
| Application index | 437 paths in each, 176 with different payloads. Every target application file matched its indexed size and MD5. | Use a fresh target stage and record its own file hashes. |
| Resource indexes | Base 49,077 → 49,078 paths. Of the shared paths, 34 changed (23 static data, 10 localization, one audio). One build-menu image was added, `98323_128.png`. Windows has 3,216 identical entries. Prefetch has 33 changed and one added. | All target entries resolved at indexed size. The 120 static-data payloads also matched MD5. These indexes overlap. |
| Protocol and scene | MachoNet `489`, protocol birthday `170472`. All 949 protobuf files resolve, including 190 public files (194 with dependencies). Both deterministic descriptor-set hashes match the baseline. All 21 generated universe FlatBuffers members match after the bytecode header. | Reuse the existing cycle-7 encoders. Exercise routing, world pages, the initial space scene and motion under the exact build. |
| Client code and binaries | `code.ccp` has 12,350 entries and 12,345 distinct names. Comparing every occurrence after the `.pyc` header gives nine changed names, one addition and zero removals. The whole-file hashes of the executable, `_destiny.pyd` and `_pyfsd.pyd` differ. The collision bundle and `carbon.json` match. | Use target loaders and collision data with recorded provenance. 3746036 already has the Chemistry and UI code changes. Only the construction utility and inventory constants changed between 3746036 and 3767371 under this comparison. |

The [comparison evidence](FRONTIER_BUILD_3767371_COMPARISON_EVIDENCE.json) lists changed application and base-resource paths, archive members, per-build hashes and the coverage of each integrity check. Payload differences alone can overstate a change. For example, `dbuffcollections.static` changed bytes while its 122 decoded records matched.

## Gameplay conflicts

### RASP now has a retail construction route

The target publishes hull `98323` (group `5128`, previously unpublished) and adds site `99396` (group `5021`). Both are named RASP and use graphic `35976`. The target's `inventorycommon/const.pyc` identifies `98323` as `typeCreationCombat`. The construction utility maps that hull to `99396` and supplies its five material costs. Before this port, the server's field-construction table contained four older hulls and its selector accepted only 3693609 and 3712181. The fork also offers RASP at a regular Berth through optional blueprint `10098323`, with an explicit local price and 1,800-second duration. [Field selector](../server/src/services/frontier/creationShipBuildRecipes3693609.ts) · [Four field recipes](../server/src/services/frontier/data/creationShipBuildRecipes3693609.json) · [Local Berth catalog](../server/src/services/frontier/data/localShipyardBlueprints3712181.json) · [Berth cost selection](../server/src/services/frontier/creationShipyardRecipes3712181.ts)

| Route to hull 98323 | Structural Plate 98214 | Control Board 98376 | Signal Wiring 98210 | Chamber Thruster Grade 98381 | Heat Frame 98176 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Retail 3767371 field site `99396` | 1,200 | 40 | 240 | 4 | 12 |
| Fork Berth blueprint `10098323`, 3712181 | 1,800 | 60 | 360 | 6 | 18 |
| Fork Berth blueprint `10098323`, 3767371 | 1,200 | 40 | 240 | 4 | 12 |

**Resolution.** The target field and Berth definitions share the same material costs. The Berth retains its 1,800-second duration. Existing 3712181 prices and saved job terms remain in use for that build. Offline tests exercised field placement and completion, and started, recovered and delivered a 3767371 Berth job in two fresh Node processes. The client catalog entry is available as a separately prepared archive. [Scoped Berth workflow and verification](FRONTIER_3767371_RASP_BERTH_CHEMISTRY_ASSESSMENT.md)

### Digital Chemistry, variants and fitting

The [Digital Chemistry and RASP Berth assessment](FRONTIER_3767371_RASP_BERTH_CHEMISTRY_ASSESSMENT.md) records the offline planner comparisons, target recipe and remaining server, client and persistence work.

The target export retains the full retail tables and sidecars. The Mini Printer and Printer stock catalogs include the five RASP material recipes. The adapter port composes 294 local recipes alongside 207 target retail recipes, with 18 deployed and fitted facility type assignments. The earlier retail comparison matched 205 of 205 default single-run plans for each build using that build's data. Live facility, multi-run, property and refund checks remain pending. [Service dispatch](../server/src/services/frontier/digitalChemistryService.ts) · [Offline results](FRONTIER_3767371_RASP_BERTH_CHEMISTRY_ASSESSMENT.md#offline-checks-performed)

| Confirmed change | Worktree conflict and resolution |
| --- | --- |
| There are 207 retail recipe IDs in each build. 3767371 removes `258` (Howitzer Ammo 1 (M)) and `260` (Rapid Plasma Ammo 1 (M)), and adds `263` (Aromatic Carbon Weave) and `270` (Mummified Corpse). Among shared IDs, 43 have changed input records and 20 have changed output records. Six of nine facility rows change. Refinery `97518` goes from 27 to 78 assignments. | The service selects its facility and lane-aware runtime only for 3712181, and that runtime loads a 3712181 catalog. Export the target recipes, facilities and derivation tables together. Apply the custom fitted, shipyard and historical recipes as a separate layer after checking ID and facility overlaps. Compare the menu, preview and actual job debit/credit. [Service dispatch](../server/src/services/frontier/digitalChemistryService.ts) · [Catalog](../server/src/services/frontier/digitalChemistry3712181Catalog.ts) · [Fitted abilities](../server/src/services/frontier/creationDigitalChemistryAbilities.ts) |
| Inkstone recipe `12` changes input `97937` from 1 to 10 and its first authored output, `96711`, from 1,346 to 13,469. The neotype planner changes output transforms and property conformance. A new `frontier/digitalchemistry/common/rederive.pyc` contains logic for out-of-range properties and refunds. | Generate target reference plans for facility-assigned recipes, including variable yield, before enabling the local planner. Use copies of paid jobs and existing variants to test discontinue, refund and withdrawal across restart. The new module establishes client-side logic. A new server RPC would require evidence of a caller. [Planner](../server/src/services/frontier/digitalChemistry3712181Plan.ts) · [Reference-plan exporter](../tools/frontier-static/export_chemistry_3712181.py) |
| Gravity Sensor `95718` changes occupancy from **3 × 3 × 1** to **1 × 1 × 1** (width, length, height). `CreationModuleDogmaItem` gains a charge-group check. The neotype variant-detail loader changes pending-request handling. | Refresh the target Creation catalog. Load an old fitted ship and place the sensor in one cell on a fresh ship. Exercise modules with and without charges. The fork's Chemistry storage and singleton adapters call the changed detail loader. Move each kind of stack, reopen the panel and verify quantity and properties survive restart. [Creation compatibility](../server/src/services/frontier/creationCompatibility.ts) · [Chemistry storage](../tools/frontier-client/chemistry_storage_adapter.py) · [Singleton storage](../tools/frontier-client/storage_singletons_adapter.py) |
| The radial-menu code delays `OpenCreationIndustry` until the current view closes. Keeper now subscribes to button changes. | Retest opening Industry from the radial menu, closing/reopening Keeper, and refreshing optional menu entries. These are UI acceptance cases. The previous stage's adapter results apply to 3712181. [Previous custom stage inventory](FRONTIER_3712181_STAGING_INTEGRATION.md) |

### Digital Chemistry port sequence

Catalog and server work can proceed offline while the exact Windows stage is prepared. A native Berth pilot depends on both. The paid-job and rollback tests apply before wider recipe admission.

1. **Build a versioned 3767371 catalog.** Add a repeatable export with exact target archive and table receipts for recipes, facilities, quantity kinds, properties, transforms and yields. Keep the retail catalog and local assignments distinct so each overlay can be checked for ID, facility and input-slot conflicts. Reuse the existing planner and run both builds' reference plans with their own data. Start with the local Berth assignment only. [Reference exporter](../tools/frontier-static/export_chemistry_3712181.py) · [Existing catalog composer](../server/src/services/frontier/digitalChemistry3712181Catalog.ts)
2. **Qualify one RASP job on a disposable target seed.** Admit recipe `10098323` only at an authorized online regular Berth (`88070`), under the local shipyard opt-in, on lane 1 with a one-run cap. Reuse the facility job lifecycle with explicit build selection for service dispatch, inventory and variant access, wire serialization and assembly occupancy. Give 3767371 its own job keys and sequence. Persist the accepted debit, outputs and quantity interpretation, and recover paid jobs with the admission flag off. Verify atomic debit and job creation, restart, discontinue, full or unauthorized destination, dismantle protection and exactly-once delivery to eligible owner cargo. Keep legacy Industry settlement available for its paid runs. [Server and persistence gates](FRONTIER_3767371_RASP_BERTH_CHEMISTRY_ASSESSMENT.md#what-needs-to-be-ported) · [Offline acceptance](FRONTIER_3767371_RASP_BERTH_CHEMISTRY_ASSESSMENT.md#offline-acceptance-before-enabling-new-target-jobs)
3. **Qualify the exact Windows client.** The 3767371 `blue.pyd` profile and minimal archive patch plan are registered and verified offline. Reach a playable baseline on the isolated stage, then add the single Berth assignment from the same versioned recipe used by the server. Check the owner panel, slot order, discrete quantities, previews, job notifications, batched variant details and withdrawal. Assemble, board and fly the delivered RASP. Verify the field site separately. Confirm a player can acquire all five materials and deploy and activate a usable Berth before exposing the job in a player-facing build. [Windows patch plan](../tools/frontier-client/frontier_windows_client.py) · [Recipe, materials and Berth requirements](FRONTIER_3767371_RASP_BERTH_CHEMISTRY_ASSESSMENT.md)
4. **Qualify retail behavior by facility.** Test added, removed and reassigned recipes, variable yield, continuous quantities, mixed variant lookups, multi-run settlement, and property bounds and refunds. Compare with the exact target planner and confirm client call sites before adding any server behavior for rederivation. Validate that paid jobs settle with their accepted terms when a recipe has changed or disappeared. [Retail differences](FRONTIER_3767371_RASP_BERTH_CHEMISTRY_ASSESSMENT.md#what-changed-in-retail-digital-chemistry)
5. **Qualify the integrated adapters in groups.** Qualify historical recipes and facility assignments, then fitted and field equivalents and storage custody, then additional lanes and destinations, other Berth tiers, optional inputs, Heavy modules and the Cycle Controller pilot. For each group, compare menu visibility, authorization, item accounting and restart recovery against the 3712181 control on its own seed. Scope the Legacy Industry cutover to the converted facilities. Schedule Creation presets and legacy hulls, remote repair, and Smart Assembly fitting, signatures, Sui synchronization and dApp features as separate acceptance groups. Keep the Nebula conversion on its existing candidate path. [3712181 staging inventory](FRONTIER_3712181_STAGING_INTEGRATION.md#implemented-changes-and-staging-coverage) · [Production assignments](FRONTIER_3712181_SMART_ASSEMBLY_PRODUCTION_AUDIT.md) · [Hardpoints pilot](FRONTIER_DIGITAL_CHEMISTRY_HARDPOINTS_PLAN.md)

## Integration conflicts observed before the port

| Where | Current behavior on 3767371 | Required change |
| --- | --- | --- |
| [Build catalog](../server/src/config/clientBuildCatalog.json), [host selection](../tools/frontier-host/config.mts), [server capability gates](../server/src/config/clientBuildProfiles.ts), [gateway contract map](../server/src/_secondary/express/gatewayServices/frontierContractProfile.ts) | Explicit selection fails because the ID is absent. Automatic selection yields no matching profile. The public-gateway feature and its separate descriptor map both omit the target. The packaged Sui wallet, provider and signer modules match the baseline after the bytecode header. | Register `frontier-3767371` with the measured identity. Bind the shared cycle-7 contracts in both places and verify the Sui wallet flow against the selected local world. Economy, voxel mining and progression have separate 3640684-only gates and need independent evidence before expansion. |
| [Setup](../tools/frontier-host/setup.mts), [combined extractor](../tools/frontier-static/extract-frontier-static.mts), [catalog CLI](../tools/frontier-static/export-frontier-catalogs.mts), [native catalog pins](../tools/frontier-static/export_frontier_catalogs_3693609.py), [seed builder](../tools/frontier-static/build-3693609-runtime-data.mts) | Discovery succeeds. Fresh setup requests `bin64/staticdata/mapObjects.db`, absent on disk and in the app index. The separate catalog exporter and seed builder accept only their registered builds and archive hashes. | Route target setup through exact catalog export, donor composition and seed generation. Retain hash checks. Generate `_local/frontier-{catalogs,sde,gameStore,contracts}/3767371` artifacts with target identities. |
| [World composer](../tools/frontier-static/build-3712181-world.py), [world loader](../server/src/services/frontier/explorationWorld.ts), [donor receipt](client-builds/E6C7mc-Stillness-3693609/runtime-data-validation-receipt.json) | The 3712181 composer requires the exact historical 3693609 artifact containing 3551616 geography. The available sibling `_local/frontier-worlds/3551616-for-3712181/candidate/world.json` has a different fingerprint. The server rejects an unregistered target composition. | Use the available 3712181 composition as a verified geometry input in an explicit new conversion, or recover the exact historical input. Preserve the original 3551616 provenance. All 17 donor type rows matched in the target comparison. Recheck their groups, categories, graphics and radii and bind the output to the target catalog and store hashes. |
| [Destiny stream](../server/src/space/destiny/stream/frontier3693609WireProfile.ts), [initial scene bind](../server/src/services/ship/destinyCompatibility.ts), [Creation](../server/src/services/frontier/creationCompatibility.ts), [fuel](../server/src/services/frontier/fuelPropertyCompatibility.ts) | These predicates explicitly select earlier builds. An unregistered target misses the cycle-7 initial scene and movement paths, structured Creation layout/power and native ship fuel attributes. | Extend the specific verified capability at each caller. Compare first scene, move/stop/warp, fuel debit, module state and reconnect under both builds. |
| [Windows staging](../StageFrontierClient.ps1), [stage path selection](../tools/frontier-client/FrontierWindows.Common.psm1), [launcher](../PlayFrontier.ps1) | Local checkout source discovery and named stage/settings handling special-case 3712181. Forced cache copies apply only to 3693609 and 3712181. An explicit 3767371 selection otherwise takes generic defaults that can share the retail cache or settings. | Pass the supplied sibling source explicitly, select an independent cache and use build-specific stage, settings and log paths. Existing native preparation and verification receipts cover older builds. Establish a supported native launch on an exact target stage before porting optional gameplay adapters. Check source fingerprints again after staging. |
| [Windows server](../StartFrontierServer.ps1), [Docker image](../Dockerfile), [Compose](../compose.frontier.yaml), [container startup](../docker/frontier-runtime.ts), [Sui world sync](../FrontierWorld.ps1) | Windows has fixed composed world/index paths for 3712181. Docker pins the identity, mounts five old build paths and checks the old world/store IDs. Its persistent volume can already hold a 3712181 database. Modular world validation and travel relocation also have 3712181-specific branches. | Select image identity, mounts and startup validation together. Give the candidate a separate database or Compose volume. Verify world sync, chain ID, packages, registry, energy catalog and dApp against the same candidate. Qualify travel relocation separately. |

## Implementation order and remaining acceptance

1. **Checkpoint the existing candidate.** Review the current target changes and use the recorded offline profile, artifacts and RASP evidence. The committed submodule pins match. Git could not read the linked `builder-scaffold` metadata in this worktree, so verify the pinned `world-contracts`, `builder-scaffold` and `smart-assembly-control` checkouts before integration. Confirm that the host and server report `frontier-3767371`, the full and public contract hashes match the evidence and cross-build inputs fail validation. [Profile tests](../server/tests/frontierBuildProfiles.test.ts) · [Build-switching tests](../tools/frontier-host/build-switching.test.mts)
2. **Verify the target data and world in a disposable runtime.** Use a copy of the generated target seed with the recorded 3767371 catalogs, contract index and composed world. Resolve the starting station and system and retrieve galaxy and system pages. Retain the reproducibility evidence and source and output hashes. [Existing world acceptance tests](../server/tests/explorationWorld.test.ts)
3. **Reach the first playable Windows scene.** Use the isolated stage and store. Exercise normal login, character selection, initial scene in the donor system UR7-5FN, undock, accelerate/stop, warp, dock and reconnect. Check the same ship, position, inventory and fuel after restart. Record the exact stage, profile, world revision and native/server logs. Use the existing [initial-scene](../server/tests/frontier3693609BallparkBootstrap.test.ts) and [motion](../server/tests/frontier3693609StrafingWire.test.ts) fixtures as target-specific regression cases.
4. **Qualify the fork's gameplay.** Follow the Chemistry port sequence and run the 3712181 regression cases with a separate store. For chain-backed work, qualify the target assembly-energy manifest and isolated Sui deployment before testing Berth activation, storage binding, network grants, relocation, travel or dApp integration. Record native, Docker and Sui results separately. [Chemistry sequence](#digital-chemistry-port-sequence) · [World sync](FRONTIER_WORLD_SYNC.md)
5. **Rehearse rollback and any save migration.** Start target qualification with a fresh 3767371 store. Before offering migration, use a backup copy of a stopped 3712181 store to check pilots, fitted items, paid jobs and escrow across restart. Confirm one delivery or refund per job, including a removed recipe. Verify a second launch through each supported host workflow. For rollback, stop the candidate and reselect the matched 3712181 stage, store or volume and world deployment together.

### Repeat the read-only checks

From this worktree, with Node 24.x x64 (24.11 or later), select the supplied installation explicitly. The discovery script is tracked and can run before installing project dependencies.

```powershell
$install = (Resolve-Path '..\EveJS-Frontier\clientbuilds\EF-3767371\EVE Frontier').Path
node tools/frontier-static/discover-frontier-client.mjs --client-root $install --build 3767371 --json
Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $install 'stillness\code.ccp')
git merge-base --is-ancestor 3712181 3767371custom
git rev-list --left-right --count 3712181...3767371custom
git diff --name-status 3712181 3767371custom
git ls-tree HEAD builder-scaffold smart-assembly-control world-contracts
```

The expected archive SHA-256 is `7c43d81db6d05c3f3984fda56c896195687716734cd875b9691bba09ea18afc4`. To repeat the manifest comparison, join each old and new index on its first CSV column (logical path) and compare columns three and four (MD5 and uncompressed size). For protocols, the repo's exporter reads the `_pb2.pyc` descriptors, resolves dependencies and serializes them in filename order. Compare both full and public digests against the [evidence](FRONTIER_BUILD_3767371_COMPARISON_EVIDENCE.json) and the [3712181 contract receipt](client-builds/E6C7mc-Stillness-3712181/contract-receipt.json).
