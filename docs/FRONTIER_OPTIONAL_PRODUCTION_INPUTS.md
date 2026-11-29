# Optional Production Inputs in Frontier 3712181

Digital Chemistry lets players add materials to change the stats of a finished product. **Standard production** starts with the required materials alone. The Hull Repairer and Cutting Laser pilot used fixed material choices and quantities. The fitted upgrade uses each selected material's properties and quantity to preview its effect. Already-paid legacy Industry runs retain their saved material bonuses. [Optional input rules](../server/src/services/frontier/optionalProductionInputs.ts) · [Client controls](../tools/frontier-client/optional_production_3712181_adapter.py)

## Hull Repairer Pilot

Both Chemistry recipes make Hull Repairer item type `95316`. Each run produces one unit. The repair amount below is the module's base hull HP per cycle, before any applicable fitting or skill modifiers. [Chemistry catalog](../server/src/services/frontier/data/chemistry3712181.json) · [Historical recipe source](../server/src/services/frontier/industryStaticData.json) · [Live repair cycle](../server/src/space/modules/localCycleRuntime.ts)

| Optional selection | Extra material per enhanced run | Hull HP per cycle |
| --- | --- | --- |
| Standard production | None | 300 |
| Silica Grains (`89259`) | 2 | 312 (+4%) |
| Nickel-Iron Veins (`77801`) | 4 | 324 (+8%) |

| Workflow | Required materials per run | Duration per run | Scope of the modifier |
| --- | --- | --- | --- |
| Digital Chemistry recipe `80` | 1 Fusion Head, 8 Heat Frame, 1 Arc Shroud, 1,709 Structural Plate | 320 seconds | Every run in the selected batch |
| Converted Digital Chemistry recipe `1515` | 1 Brace Weld, 1 Nickel-Iron Veins, 2 Silica Grains, 1 Water Ice | 75 seconds | Every run in the selected batch |

The optional cost is additional to the required materials. For example, a Silica Grains selection on converted recipe `1515` uses four units per run, including the two required units. The legacy Industry version preserves the quoted bonus on the already-paid run. [Chemistry planner](../server/src/services/frontier/digitalChemistry3712181Plan.ts) · [Industry paid-run settlement](../server/src/services/frontier/industryProduction.ts)

## Cutting Laser Pilot

Each run produces one Cutting Laser (`95317`) and one standard Recycled Mining Lens (`83463`). The modifier applies to the laser's live base mining amount before lens effects and beam ramp. Standard Chemistry outputs carry the recipe's ordinary property values. Chemistry applies the selected modifier to the entire batch. A paid Industry run retains its saved modifier. [Chemistry catalog](../server/src/services/frontier/data/chemistry3712181.json) · [Historical recipe source](../server/src/services/frontier/industryStaticData.json) · [Mining stat calculation](../server/src/services/mining/miningDogma.ts)

| Optional selection | Extra material per enhanced run | Base mining amount |
| --- | --- | --- |
| Standard production | None | 13 m³ |
| Silicon Dust (`77803`) | 2 | 14.3 m³ (+10%) |
| Cinderwrack (`95345`) | 1 | 15.6 m³ (+20%) |

| Workflow | Required materials per run | Duration per run |
| --- | --- | --- |
| Digital Chemistry recipe `82` | 1 Beam Head (Laser grade), 83 Structural Plate, 1 Lens Blank (Recycled grade), 17 Cinderwrack | 60 seconds |
| Converted Digital Chemistry recipe `1512` | 1 Cinderwrack, 2 Silicon Dust | 15 seconds |

Select a separate cargo stack when using Cinderwrack as the optional input. [Chemistry planner](../server/src/services/frontier/digitalChemistry3712181Plan.ts)

## Production Plan

1. **Author rules per recipe or blueprint.** Keep optional definitions separate from required slots and the native blueprint hash. The pilot defines eligible material types, fixed quantities, and bounded stat changes. The planned upgrade uses the selected items' properties and quantities to calculate effects. A recipe with an empty optional selection uses the standard calculation for materials, yield, duration, and run limits. [Pilot rules](../server/src/services/frontier/optionalProductionInputs.ts) · [Blueprint hashing](../server/src/services/frontier/industryBlueprints.ts)
2. **Preview inventory stacks.** Choose a stack and enter a total batch quantity in each occupied slot. The preview shows the before-and-after stats or **No stat change**. Changing the recipe, lane, or batch inputs requires a current preview. If a selected stack is unavailable, refresh the picker or clear the selection. [Client controls](../tools/frontier-client/optional_production_3712181_adapter.py)
3. **Validate and pay at Start.** Recheck the recipe, facility, fitting, inventory access, item type, stock, and selected stacks. Commit the debit and frozen outcome together. Chemistry lists valid stacks and variants in authorized ship cargo or the facility's onboard cargo when applicable. A stale selection fails before the debit, and the player can clear it and start standard production. [Chemistry job runtime](../server/src/services/frontier/digitalChemistry3712181Runtime.ts)
4. **Deliver the saved outcome.** Chemistry finishes the in-progress run on discontinuation and returns unused optional material at withdrawal. An upgraded Industry facility completes the paid enhanced run and leaves remaining escrow for recovery. Enhanced outputs retain their stat and item identity through withdrawal and fitting. The live repair and mining calculations read the saved value for the affected module. [Item store](../server/src/services/inventory/itemStore.ts) · [Item stat resolution](../server/src/services/fitting/liveFittingState.ts)
5. **Expand after native acceptance.** For each additional recipe or blueprint, verify the live stat consumer and the supported delivery destinations, author the effect rules and bounds, and repeat the standard-start, stale-selection, and item-persistence checks. If Industry adds a modifier budget for multiple runs, preview the paid run count and the behavior when that budget runs out.

## Installed Upgrade

Each installed and enabled upgrade module provides one **Optional inputs** slot. For a deployed production facility, install the modules on the Smart Assembly running the job. When a fitted printer runs the job, install them on the Creation or Smart Assembly that carries the printer. Players may leave any or all slots empty. Standard jobs start with the required materials alone. New production on 3712181 uses Digital Chemistry, including converted Industry recipes. [Production cutover](FRONTIER_3712181_SMART_ASSEMBLY_PRODUCTION_AUDIT.md#new-legacy-industry-job-admission) · [Assembly fitting plan](FRONTIER_SMART_ASSEMBLY_FITTING_PLAN.md)

The prototype **Optional Input Module** (`190000005`) draws 5 tf of CPU and 1 MW of Power Grid per enabled slot. Stock Creation hulls in this build need a CPU source such as an Exotronic Processor and spare generator capacity. Compatible Smart Assemblies without authored CPU or Power Grid budgets use provisional limits of 15 tf and 3 MW. [Module definition](../server/src/services/frontier/data/optionalInputUpgrade3712181.json) · [Assembly fitting limits](../server/src/services/frontier/smartAssemblyFittingRuntime.ts)

### Manufacture the First Module

Open **Optional Input Module** in Digital Chemistry on a Mini Printer, Field Printer, or Printer. A standard run takes 60 seconds and consumes 2 Control Boards, 4 Signal Wiring, and 125 Structural Plates to make one module. Each of those printers supports up to five runs per batch. The recipe is available with zero Optional Input Modules installed. [Recipe definition](../server/src/services/frontier/data/optionalInputUpgradeRecipe3712181.json)

### Materials and Effects

1. Fill each slot with any valid Digital Chemistry item from an authorized inventory and choose any available positive quantity in that item's supported units. Use whole units for discrete items and the native quantity increments for continuous materials. A job can use a different item in each slot. The server checks the total draw from each inventory stack across required and optional slots. [Chemistry material facts and quantity handling](../server/src/services/frontier/digitalChemistry3712181Plan.ts)
2. Calculate the effect using the item's saved variant properties, or its catalog defaults for an ordinary stack, and the selected quantity. Recipe rules determine which output stats respond to those properties, how effects from multiple slots combine, and the bounds of each change. Two stacks of the same type can yield different results. Show the combined stat changes and total material cost for the selected batch. If an item has no applicable effect, show **No stat change** in the preview. [Chemistry property calculations](../server/src/services/frontier/digitalChemistry3712181Plan.ts)

The first authored effects use material density for Hull Repairer repair amount and free silica fraction for Cutting Laser mining amount. Both scale with the material used per run up to the recipe's stat limit. Valid materials with no matching property and recipes without an authored effect can still use a slot and contribute no stat change. [Effect rules](../server/src/services/frontier/optionalProductionInputs.ts)

### Fitting and Job Lifecycle

1. Add each enabled upgrade's CPU and Power Grid draw to the host's fitting load, even when its slot is empty. The server evaluates the projected loads and requires room in both budgets before enabling a module and unlocking its slot. The Creation fitting interface reports live resources. A projected Power Grid display and separate assembly resource meters are pending. [Fitting resource calculations](../server/src/services/fitting/liveFittingState.ts) · [Creation fitting runtime](../server/src/services/frontier/creationRuntime.ts)
2. Resolve each slot to a distinct fitted module on the production host. Check the fit and enabled state when listing slots, previewing effects, and committing a job. If a module backing a selected slot becomes unavailable after preview, reject the enhanced Start before debiting materials. The player can clear the affected slot or choose **Standard production**. [Assembly fitting runtime](../server/src/services/frontier/smartAssemblyFittingRuntime.ts) · [Creation fitting runtime](../server/src/services/frontier/creationRuntime.ts) · [Chemistry access](../server/src/services/frontier/digitalChemistry3712181Access.ts)
3. Save the slot assignments, material debits, and combined output stats with the paid job. Later fitting changes affect future starts. Completion, refunds, and the running or completed job display use the saved plan. [Chemistry job runtime](../server/src/services/frontier/digitalChemistry3712181Runtime.ts) · [Client controls](../tools/frontier-client/optional_production_3712181_adapter.py)

On a deployed printer and a fitted Creation printer, verify that zero, one, and two enabled modules expose the corresponding number of slots. Check that the second module adds its full CPU and Power Grid load. Test CPU and Power Grid shortfalls separately and verify that each prevents the extra slot from unlocking. Start a standard job with no modules, then use two slots with different items and quantities and verify the combined preview against the delivered item. Compare two variants of the same type, try a continuous quantity, and check that a valid item with no applicable effect can be selected. Disable a module before Start to check that the stale selection causes no debit. Disable it after payment to check that the saved outcome survives through withdrawal.

## Automated Validation

Run from the repository root with Node.js 24 and Windows CPython 3.12. The focused server cases cover deployed and fitted flows, standard and stale selections, Industry lane isolation and exact withdrawal, the live repair cycle, and both Cutting Laser outputs. The client suite includes picker state, preview invalidation, standard Start, extra material deposit, exact withdrawal, and repeatable archive patching. [3712181 port prerequisites](FRONTIER_BUILD_3712181_PORT_PLAN.md#reproducing-the-first-milestone) · [Optional client tests](../tools/frontier-client/test/test_3712181_optional_production.py)

```powershell
npm run build:server
npm run build:tests
$focused = '^(3712181 assembly jobs|a fitted Stillness processor|optional Industry|missing or stale optional|fitted Emergency Printer settles|a Hull Repairer made|Cutting Laser modifiers)'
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

The Hull Repairer implementation run passed the TypeScript checks, six focused server cases, and 76 build-specific client tests. Independent verification of that patch set on a disposable retail archive found 19 expected changed members and 12,330 matching members. Broader runs reported failures in Field Storage inventory validation, the Transfuser lifecycle, and a fitted Chemistry fixture whose ship was beyond the current cargo interaction range.

The Cutting Laser implementation passed eight focused server cases, the mining stat and throughput checks with generated 3712181 data, and 25 focused client and stage-plan cases. Both optional-production archive members matched their pinned hashes, and an archive with the earlier Hull Repairer patch upgraded successfully. The broader client run passed 87 of 89 cases. The two failures cover Smart Assembly fitting preview cleanup and the fitting-window archive digest.

### Installed Upgrade Validation

Windows server checks passed for CPU and Power Grid admission, standard Start with zero upgrades, two-slot debits and refunds, and saved Hull Repairer and Cutting Laser stats. The 181 build-specific client tests and 16 stage-plan tests passed. Independent verification of a disposable retail archive found 25 expected changes and 12,324 matching entries. This covers the staged patch, with live gameplay acceptance still pending. [Fitting tests](../server/tests/frontierOptionalInputUpgradeFitting.test.ts) · [Job tests](../server/tests/frontierDigitalChemistry3712181Jobs.test.ts)

The manufacturing cases passed standard Chemistry Start and withdrawal with zero upgrades on all three supported printers. The updated client catalog passed native planner and archive upgrade tests. Run the server cases with the generated 3712181 data configured above. [Published printer tests](../server/tests/frontierDigitalChemistry3712181PublishedFacilities.test.ts) · [Field Printer tests](../server/tests/frontierDigitalChemistry3712181FieldFacilities.test.ts) · [Client catalog tests](../tools/frontier-client/test/test_3712181_legacy_chemistry.py)

```powershell
node scripts/Tests/run-isolated-tests.js --test-concurrency=1 `
  server/tests/frontierDigitalChemistry3712181PublishedFacilities.test.js `
  server/tests/frontierDigitalChemistry3712181FieldFacilities.test.js
```

## Windows Acceptance

### Client Result

During the pilot, the player completed Digital Chemistry Hull Repairer recipe `80` with four Nickel-Iron Veins. The finished item's **Attributes** tab showed **324 HP** for **Hull Repair**. The running screen showed **Standard production** when the picker reset after Start. The installed-module client patch now reads the saved selection from the paid job. The live client checklist below remains open for the new patch. [Client start and picker state](../tools/frontier-client/optional_production_3712181_adapter.py) · [Pilot results](#hull-repairer-pilot)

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

Before fitting any Optional Input Modules, start the **Optional Input Module** recipe on a supported printer with its required materials. Withdraw the finished module and use it for the fitting tests below.

1. Open recipe `80` on a compatible deployed Mini Printer (`87119`). Repeat on a fitted Emergency Printer (`95302`) carried by a compatible host. With zero Optional Input Modules installed, assign the required materials and start a one-run job. Withdraw the standard repairer.
2. Install and enable one test Optional Input Module on the production host. Put ordinary Nickel-Iron Veins in the cargo used by the printer. With four veins selected for one run, expect `300 → 324`. Install and enable a second module and add two ordinary Silica Grains through the second slot for the same run. Expect `300 → 328.575`.
3. After a preview, move a selected stack, reduce it below the selected quantity, or disable its upgrade before Start. Check that a rejected Start leaves the input stock and job state intact. Use **Refresh optional inputs** to fetch the current slots and inventory, then preview again. Use **Clear optional inputs** to start with the required materials alone.
4. Start a three-run job with a total of 12 ordinary Nickel-Iron Veins in one slot. Discontinue during the first run and disable the upgrade. Reopen the window or reconnect while the job is pending. Check that the running view shows the saved selection. After the job settles, verify that a full destination preserves the pending withdrawal. Withdraw one repairer with 324 HP per cycle and eight returned veins into a destination with space. Confirm withdrawal happens once.
5. Repeat on converted Hull Repairer recipe `1515` or Cutting Laser recipe `1512` on an online Mini Printer (`87119`), Field Printer (`87162`), or fitted Emergency Printer (`95302`). Assign the historical ingredients and check that combined required and optional quantities fit available stock. Verify the facility's run cap, the preview, and the finished output. [Emergency module conversion](FRONTIER_3712181_SMART_ASSEMBLY_PRODUCTION_AUDIT.md#emergency-module-and-nursery-cutover)

### Paid Industry recovery

1. Use a saved test fixture with an enhanced Hull Repairer `1515` or Cutting Laser `1512` job paid before the upgrade. Open Industry recovery for the fitted Emergency Printer (`95302`) and let the paid run settle.
2. Use **Find modified outputs** and **Withdraw selected output** to collect the enhanced unit. Verify its saved stat and item identity. Withdraw any unused inputs and the Cutting Laser's standard lens from Industry escrow.
3. Confirm the saved blueprint is available for recovery and the Industry server rejects new runs under 3712181. Start a new job through Digital Chemistry to verify the migrated recipe and optional material.

### Verify the Finished Module

During one Chemistry and one Industry case, restart the test server while the enhanced job is pending. Reopen the same facility and lane and verify that the persisted job completes with the quoted stats and delivers its output once.

Fit the standard and enhanced repairers one at a time with the same pilot on a compatible hull. Use a setup without hull repair bonuses and enough missing hull HP for a full cycle. Compare the item details and actual hull HP restored with the preview. Expect 300 HP for the standard repairer and 324 HP for the one made with four ordinary Nickel-Iron Veins per run. Reconnect and repeat on an enhanced module. Record the build, facility or module, lane, optional stack and quantity, preview, and actual HP change for each case. [Repair cycle regression](../server/tests/frontierCreationActiveModules.test.ts)

Repeat the standard and enhanced jobs for Cutting Laser Chemistry recipes `82` and `1512`. Confirm the lens stays standard. Fit the lasers in turn with the same lens and pilot. Expect 13 m³ base for the standard laser and about 14.499334 m³ for a single run with two ordinary Silicon Dust. Use the same mineable target type and beam ramp when comparing delivered yield, which also reflects efficiency and quantity rounding. For a recovered Industry laser, compare its mining amount with the saved pilot modifier. [Mining regression](../server/tests/frontierSkillShotUtilityRuntime.test.ts)
