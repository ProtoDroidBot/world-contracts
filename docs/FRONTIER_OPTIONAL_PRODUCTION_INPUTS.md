# Optional Production Inputs in Frontier 3712181

Digital Chemistry and Smart Industry let players add a material to change the stats of a finished product. **Standard production** starts with the required materials alone. The Hull Repairer and Cutting Laser each have one optional slot that accepts a stack of either supported material. The server previews its cost and effect before Start. [Optional input rules](../server/src/services/frontier/optionalProductionInputs.ts) · [Client controls](../tools/frontier-client/optional_production_3712181_adapter.py)

## Hull Repairer Pilot

Both workflows make Hull Repairer item type `95316`. Each run produces one unit. The repair amount below is the module's base hull HP per cycle, before any applicable fitting or skill modifiers. [Chemistry catalog](../server/src/services/frontier/data/chemistry3712181.json) · [Industry catalog](../server/src/services/frontier/industryStaticData.json) · [Live repair cycle](../server/src/space/modules/localCycleRuntime.ts)

| Optional selection | Extra material per enhanced run | Hull HP per cycle |
| --- | --- | --- |
| Standard production | None | 300 |
| Silica Grains (`89259`) | 2 | 312 (+4%) |
| Nickel-Iron Veins (`77801`) | 4 | 324 (+8%) |

| Workflow | Required materials per run | Duration per run | Scope of the modifier |
| --- | --- | --- | --- |
| Digital Chemistry recipe `80` | 1 Fusion Head, 8 Heat Frame, 1 Arc Shroud, 1,709 Structural Plate | 320 seconds | Every run in the selected batch |
| Smart Industry blueprint `1515` | 1 Brace Weld, 1 Nickel-Iron Veins, 2 Silica Grains, 1 Water Ice | 75 seconds | First paid run on the selected lane |

The optional cost is additional to the required materials. In Industry, for example, a Silica Grains selection uses four units for the first run, including the two required units. Later runs use the standard recipe and produce standard units. Industry uses the server's pilot blueprint on compatible facilities because the 3712181 client catalog has empty facility blueprint assignments. [Industry production runtime](../server/src/services/frontier/industryProduction.ts) · [Industry blueprint picker](../tools/frontier-client/optional_production_3712181_adapter.py)

## Cutting Laser

Each run produces one Cutting Laser (`95317`) and one standard Recycled Mining Lens (`83463`). The modifier applies to the laser's live base mining amount before lens effects and beam ramp. Standard Chemistry outputs still carry the property values computed by the native recipe. Chemistry applies the selected modifier to the entire batch. Industry applies it to the first paid run on the selected lane. [Chemistry catalog](../server/src/services/frontier/data/chemistry3712181.json) · [Industry catalog](../server/src/services/frontier/industryStaticData.json) · [Mining stat calculation](../server/src/services/mining/miningDogma.ts)

| Optional selection | Extra material per enhanced run | Base mining amount |
| --- | --- | --- |
| Standard production | None | 13 m³ |
| Silicon Dust (`77803`) | 2 | 14.3 m³ (+10%) |
| Cinderwrack (`95345`) | 1 | 15.6 m³ (+20%) |

| Workflow | Required materials per run | Duration per run |
| --- | --- | --- |
| Digital Chemistry recipe `82` | 1 Beam Head (Laser grade), 83 Structural Plate, 1 Lens Blank (Recycled grade), 17 Cinderwrack | 60 seconds |
| Smart Industry blueprint `1512` | 1 Cinderwrack, 2 Silicon Dust | 15 seconds |

For Chemistry, select a separate cargo stack when using Cinderwrack as the optional input. For Industry, deposit the optional quantity on top of the required materials in the same lane, then choose a stack with enough surplus. The server supplies both available blueprint choices to compatible Industry facilities. [Chemistry planner](../server/src/services/frontier/digitalChemistry3712181Plan.ts) · [Industry production runtime](../server/src/services/frontier/industryProduction.ts)

## Production Plan

1. **Author rules per recipe or blueprint.** Keep optional definitions separate from required slots and the native blueprint hash. Each definition identifies the eligible material types, quantities, affected output, and bounded stat changes. A recipe with an empty optional selection uses the standard calculation for materials, yield, duration, and run limits. [Pilot rules](../server/src/services/frontier/optionalProductionInputs.ts) · [Blueprint hashing](../server/src/services/frontier/industryBlueprints.ts)
2. **Preview a specific inventory stack.** Show eligible stacks and the per-run cost in **Optional inputs**. For a populated selection, show the server's before-and-after stat and total consumption. Changing the recipe, lane, or batch inputs requires a current preview. If the selected stack is unavailable, refresh the picker or choose **Standard production**. [Client controls](../tools/frontier-client/optional_production_3712181_adapter.py)
3. **Validate and pay at Start.** Recheck the recipe, facility, inventory access, item type, stock, and selected stack. Commit the debit and frozen outcome together. Chemistry finds ordinary stacks in authorized ship cargo or the facility's onboard cargo when applicable. Industry owners select surplus in the lane's input inventory after accounting for the required draw. A stale selection fails before the debit, and the player can clear it and start standard production. [Chemistry job runtime](../server/src/services/frontier/digitalChemistry3712181Runtime.ts) · [Industry production runtime](../server/src/services/frontier/industryProduction.ts)
4. **Deliver the saved outcome.** Chemistry finishes the in-progress run on discontinuation and returns unused optional material at withdrawal. Industry completes the paid enhanced run and starts standard successors while required stock and output capacity permit. Enhanced outputs retain their stat and item identity through withdrawal and fitting. The live repair and mining calculations read the saved value for the affected module. [Item store](../server/src/services/inventory/itemStore.ts) · [Item stat resolution](../server/src/services/fitting/liveFittingState.ts)
5. **Expand after native acceptance.** For each additional recipe or blueprint, verify the live stat consumer and the supported delivery destinations, author the allowed inputs and bounds, and repeat the standard-start, stale-selection, and item-persistence checks. If Industry adds a modifier budget for multiple runs, preview the paid run count and the behavior when that budget runs out.

## Automated Validation

Run from the repository root with Node.js 24 and Windows CPython 3.12. The focused server cases cover deployed and fitted flows, standard and stale selections, Industry lane isolation and exact withdrawal, the live repair cycle, and both Cutting Laser outputs. The client suite includes picker state, preview invalidation, standard Start, extra material deposit, exact withdrawal, and repeatable archive patching. [3712181 port prerequisites](FRONTIER_BUILD_3712181_PORT_PLAN.md#reproducing-the-first-milestone) · [Optional client tests](../tools/frontier-client/test/test_3712181_optional_production.py)

```powershell
npm run build:server
npm run build:tests
$focused = '^(3712181 assembly jobs|a fitted Stillness processor|optional Industry|missing or stale optional|fitted Emergency Printer previews|a Hull Repairer made|Cutting Laser modifiers)'
node scripts/Tests/run-isolated-tests.js --test-concurrency=1 "--test-name-pattern=$focused" `
  server/tests/frontierDigitalChemistry3712181Plan.test.js `
  server/tests/frontierDigitalChemistry3712181Jobs.test.js `
  server/tests/frontierDigitalChemistry3712181Creation.test.js `
  server/tests/frontierIndustryProduction.test.js `
  server/tests/frontierCreationIndustryAbilities.test.js `
  server/tests/frontierCreationActiveModules.test.js

$python312 = '.\_local\frontier-contract-python312\Scripts\python.exe'
& $python312 -B -m unittest discover -s tools/frontier-client/test -p 'test_3712181_*.py'
& $python312 -B -m unittest discover -s tools/frontier-client/test -p 'test_frontier_patch_plan.py'
```

For broader coverage in a separate PowerShell session, run the Chemistry and Industry suites with the generated 3712181 data. The isolated runner copies the configured baseline into a disposable store. To check all 205 assigned standard Chemistry recipes against the retail planner, also generate and set `EVEJS_CHEMISTRY_REFERENCE_PLANS` using the port plan. [Reference-plan commands](FRONTIER_BUILD_3712181_PORT_PLAN.md#digital-chemistry)

```powershell
$env:EVEJS_CLIENT_BUILD = '3712181'
$env:EVEJS_CLIENT_COMPATIBILITY_PROFILE = 'frontier'
$env:EVEJS_STATIC_JSONL_ROOT = (Resolve-Path '_local/frontier-sde/3712181').Path
$env:EVEJS_TEST_STORE_BASELINE_ROOT = (Resolve-Path '_local/frontier-runtime/3712181/gameStore').Path
$env:EVEJS_TEST_FRONTIER_FIXTURES = '1'
npm run test:frontier-chemistry-3712181
npm run test:frontier-industry
node scripts/Tests/run-isolated-tests.js --test-concurrency=1 `
  '--test-name-pattern=^optional Cutting Laser properties' server/tests/frontierSkillShotUtilityRuntime.test.js
```

The Hull Repairer implementation run passed the TypeScript checks, six focused server cases, and 76 build-specific client tests. Independent verification of that patch set on a disposable retail archive found 19 expected changed members and 12,330 matching members. Broader runs reported failures in Field Storage inventory validation, the Transfuser lifecycle, and a fitted Chemistry fixture whose ship was beyond the current cargo interaction range. Live Windows acceptance is pending for both products.

The Cutting Laser implementation passed eight focused server cases, the mining stat and throughput checks with generated 3712181 data, and 25 focused client and stage-plan cases. Both optional-production archive members matched their pinned hashes, and an archive with the earlier Hull Repairer patch upgraded successfully. The broader client run passed 87 of 89 cases. The two failures cover Smart Assembly fitting preview cleanup and the fitting-window archive digest.

## Windows Acceptance

### Prepare a Disposable Stage

Use the 3712181 retail client, a synchronized localnet for Sui-backed facilities, and the workspace CA trusted by the Windows user. Create a fresh client stage and write the verification receipt outside both the retail tree and the stage. Use the actual stage path reported by the staging script if the default build subdirectory differs. Launch the server in a separate PowerShell terminal. [Windows client staging](FRONTIER_BUILD_3712181_PORT_PLAN.md#client-side-patch-port) · [Sui world setup](FRONTIER_BUILD_3712181_PORT_PLAN.md#sui-world-compatibility)

For an existing stopped stage, run `./PatchFrontierClientTrust.ps1 -Build 3712181 -StagedRoot <stage-root>`. The upgrade recognizes the earlier optional-production patch. [Windows stage upgrade](../PatchFrontierClientTrust.ps1)

```powershell
$python312 = '.\_local\frontier-contract-python312\Scripts\python.exe'
$retail = 'clientbuilds/EF-3712181/EVE Frontier/stillness'
$stageBase = '_local/frontier-client-port/optional-production'
$stage = Join-Path $stageBase '3712181'
./StageFrontierClient.ps1 -Build 3712181 -StagingBase $stageBase
& $python312 -I -B tools/frontier-client/verify_3693609_stage.py --build 3712181 `
  --client-root $retail --stage $stage `
  --report '_local/frontier-evidence/3712181/optional-production-stage.json'
```

```powershell
# Server terminal
./StartFrontierServer.ps1 -Build 3712181

# Client terminal
./PlayFrontier.ps1 -Build 3712181 `
  -StagedRoot '_local/frontier-client-port/optional-production/3712181' `
  -SettingsProfile EveJSFrontier3712181OptionalProduction
```

### Digital Chemistry

1. Open recipe `80` on a compatible deployed printer such as the Mini Printer (`87119`), then repeat on a fitted Emergency Printer (`95302`). Use a hull that already has the fitted module. Assign the required materials and start a one-run job with **Standard production** selected and no optional stock present. Withdraw the standard repairer.
2. Put six Silica Grains in the cargo inventory used by the facility. Assign enough required materials for three runs and choose that stack under **Optional inputs**. Confirm the preview shows `300 → 312` and a total cost of six. Confirm the job shows three runs at the standard duration per run. Repeat the preview with four Nickel-Iron Veins for one run and expect `300 → 324`.
3. After a preview, move the selected stack or reduce it below the quoted cost before Start. Confirm the client prompts for a refreshed selection or shows an unavailable selection. Check that a rejected Start leaves the input stock and job state intact. Use **Refresh optional inputs** to recalculate the preview after a setup change, or choose **Standard production** and start with the required materials.
4. Start the three-run Silica Grains job and discontinue during its first run. Reopen the window or reconnect while the job is pending. After it settles, withdraw one enhanced repairer and four returned Silica Grains. Try a full destination first and confirm the job stays available for withdrawal into a destination with space. Confirm the completed withdrawal happens once.

### Smart Industry

1. Open an owned online Mini Printer (`87119`) and load the Hull Repairer blueprint. Deposit exactly the required stock for one run in the chosen lane. Start using **Standard production** and confirm one standard repairer becomes available after the 75-second run.
2. Stock the lane for two runs. Use **Find extra materials**, select a cargo stack, and use **Deposit selected material** to add two Silica Grains. Select that stack under **Optional inputs** and confirm `300 → 312`, the extra cost of two, and the first-run scope. Start and confirm the first unit is enhanced and the second is standard. Verify a different lane's stock and outputs retain their own quantities.
3. Use **Find modified outputs**, select the enhanced unit and the active ship's cargo, then use **Withdraw selected output**. Confirm that the exact enhanced unit arrives and the standard unit remains in the lane. Reopen the window or reconnect and check the two inventories again.
4. Repeat the enhanced path with four Nickel-Iron Veins on a fitted Emergency Printer (`95302`) or an available Field Printer (`87162`). These facilities hold one standard run, so stock the required materials first and use the extra material deposit control to add the optional charge. After previewing, withdraw the surplus while leaving the required totals in the lane. Verify that the old selection cannot start a paid run and that **Standard production** can still start.

### Verify the Finished Module

During one Chemistry and one Industry case, restart the test server while the enhanced job is pending. Reopen the same facility and lane and verify that the persisted job completes with the quoted stats and delivers its output once.

Fit the standard, Silica Grains, and Nickel-Iron Veins repairers one at a time with the same pilot on a compatible hull. Use a setup without hull repair bonuses and enough missing hull HP for a full cycle. Compare the item details and the hull HP restored on each cycle. Expect 300, 312, and 324 respectively. Reconnect and repeat on an enhanced module to confirm that the saved amount survives. Record the build, facility or module, lane, optional stack and quantity, preview, and actual HP change for each result. [Repair cycle regression](../server/tests/frontierCreationActiveModules.test.ts)

Repeat the standard and enhanced jobs for Cutting Laser recipe `82` and blueprint `1512`. Confirm the lens stays standard, and use **Find modified outputs** in Industry to check that the laser shows its mining amount. Fit the lasers in turn with the same lens and pilot. Compare the base amounts of 13, 14.3, and 15.6 m³. Use the same mineable target type and beam ramp when comparing delivered yield, which also reflects efficiency and quantity rounding. [Mining regression](../server/tests/frontierSkillShotUtilityRuntime.test.ts)
