# Unify Creation and Smart Assembly power generation

Start with a shared power calculation for ship Creations, unanchored assembly propulsion, and fitted generators on anchored Smart Assemblies. Qualify Stillness 3767371 against the 3712181 pilot before enabling generation sharing on the target build. The first release keeps legacy World energy reservations under `world::energy` and uses the shared calculation for fitted power in MW. [Smart Network resource sharing pilot](FRONTIER_SMART_NETWORK_CREATION_RESOURCES_PLAN.md)

## Power generation unification plan

### Current power paths

| Host | Generation and settlement today |
| --- | --- |
| Ship Creation | The ship runtime resolves effective fitted equipment and sums its MW output and draw. The scene settles consumer work and capacitor recharge against the ship's persisted FIFO fuel queue. Regular-engine hulls use their own fuel profile. [Creation runtime](../server/src/services/frontier/creationRuntime.ts) · [Fuel and capacitor calculation](../server/src/services/frontier/fuelTankRuntime.ts) |
| Unanchored Smart Assembly | A validated mobility fit supplies local power to the engine and attached thrusters. Propulsion already uses the Creation FIFO calculation and commits fuel and the accepted pose together after collision resolution. [Assembly propulsion](../server/src/services/frontier/smartAssemblyPropulsionRuntime.ts) |
| Anchored Smart Assembly | The 3712181 opt-in pilot lets a fueled, operating Network Node export fitted MW and tf to a same-owner Mini Printer. The stock fuel reserve gates generator availability. Supplemental generation incurs zero additional fuel debit today. The recipient commits MW and tf together for its Optional Input Module. [Pilot predicate](../server/src/services/frontier/smartAssemblyResourcePilot3712181.ts) · [Resource preview](../server/src/services/frontier/smartAssemblyResourcePreview.ts) · [Sharing runtime](../server/src/services/frontier/smartAssemblyResourceSharing.ts) |

The three paths already call `getCreationModulePowerGrid`. Generation effect `3782` reads effective Dogma attribute `11`. Online effects `16` and `12326` read load attribute `30`. Power Generator `95318` has a rated output of **15 MW** in the 3712181 definition and the decoded 3767371 Dogma row. The Exotronic Processor (`190000004`) supplies **20 tf** through its passive effect in the pilot. Ordinary qualified optional-input assemblies have a provisional **3 MW / 15 tf** allowance for local fitting. [Module power calculation](../server/src/services/frontier/creationRuntime.ts) · [Generator definition](../server/src/services/frontier/data/remoteRepair3712181.json) · [Processor definition](../server/src/services/frontier/data/exotronicProcessor3712181.json) · [Assembly fitting runtime](../server/src/services/frontier/smartAssemblyFittingRuntime.ts)

### Implementation sequence

1. **Share MW aggregation.** Extend the existing module evaluator with a pure aggregation function that takes resolved equipment and reports rated output, effective output, requested draw, and shortfall. Pass effective Dogma and fitted hardpoint data through the existing calculation so the Overclocker's authored 5 MW draw counts once. Let each host resolve singleton custody, layout legality, module condition, host state and requested versus effective switches before aggregation. Preserve legacy ship items whose default online effect applies with an absent switch, and let attached assembly thrusters inherit the validated engine state. Present prospective ratings in the editor and effective output in live status. Keep CPU in tf and limit provisional allowances to the host's existing admission rules. [Creation module evaluation](../server/src/services/frontier/creationRuntime.ts) · [Assembly fitting and custody](../server/src/services/frontier/smartAssemblyFittingRuntime.ts)
2. **Reuse Creation fuel settlement.** Keep `calculateFueledCapacitorRecharge` as the pure work and FIFO calculation for ships and unanchored assemblies. It supplies consumer work first, then uses spare output for capacitor recharge within the host's recharge rate and headroom. One MW sustained for one second delivers one GJ. Pass each caller's existing containment modifier and fuel profile explicitly. Keep the Blackstart Cell's solar recharge and reserve under capacitor accounting. Commit fuel and the resulting work, charge or accepted movement under the existing host write boundary, with current item and fit revisions. Preserve legacy single-type fuel state through the existing FIFO normalization. [Fuel calculation](../server/src/services/frontier/fuelTankRuntime.ts) · [Assembly movement commit](../server/src/services/frontier/smartAssemblyPropulsionRuntime.ts) · [Blackstart Cell](CREATION_SPECIALIZED_MODULES.md)
3. **Port and qualify the existing sharing pilot.** Use the shared MW calculation for anchored output and fitted load. Start with Network Node `88092` and a same-owner Mini Printer `87119` on their existing binding. Preserve the pilot's stock-fuel eligibility rule during parity. Recheck the confirmed reciprocal binding, deployment, operating and fuel state, fitting revision, and current supply inside the existing admission flow. Continue quantizing at the current claim boundary and committing both resources with the module switch in one write. Subtract the Node's own fitted load before offering export. Restore claims from fitted items on restart and suspend them when eligibility or supply is lost. Require fresh admission when the binding changes. Charge new production only after its power check and preserve the settlement rules for jobs already paid. [Pilot admission and recovery](FRONTIER_SMART_NETWORK_CREATION_RESOURCES_PLAN.md#3712181-node-to-recipient-pilot) · [Claim implementation](../server/src/services/frontier/smartAssemblyResourceSharing.ts)
4. **Qualify a fitted fuel source for anchored generation.** Author a legal fuel-bay placement and generator profile for the pilot Node, then validate a fitted FIFO source through the same work calculator. This follow-on keeps the stock virtual bay as the legacy Node's fuel authority and gives the fitted generator its own reserve. Settle the old fitted-power interval before changing a fit, switch, grant, or fuel balance. Persist a settlement timestamp or revision with the debit, settle elapsed work independently of scene loading, and debit delivered fitted work once. Require explicit fuel loading for an existing Node that opts into the new profile. Exercise depleted fuel and recovery before making grants depend on this profile. Apply the existing resource-sharing plan for member exports and any whole-grid trip or reset feature. [Existing fueled mobility fit](../server/src/services/frontier/smartAssemblyPropulsionRuntime.ts) · [Whole-grid trip design](FRONTIER_SMART_NETWORK_CREATION_RESOURCES_PLAN.md#overclocking-and-whole-grid-trips)

The three balances can be checked independently in a pilot fixture. With one operating 1,000-unit Node, one online Mini Printer reserving 50 stock units, and a 15 MW / 20 tf fit with no other demand, the Node has **950 stock units available**. The printer's enabled Optional Input Module leaves **14 MW and 15 tf** of supplemental headroom. Stock energy, fitted MW, delivered GJ, and CPU tf each retain their own units. [Pilot configuration](FRONTIER_SMART_NETWORK_CREATION_RESOURCES_PLAN.md#3712181-node-to-recipient-pilot)

### Rollout and recovery

- Compare old and shared calculations on existing fits before switching their callers. Exercise empty, disabled, damaged and missing equipment, passive CPU, inherited thruster state, exact-capacity loads, overclocked loads, mixed FIFO fuel, the last fuel batch, capacitor headroom, power-off and Blackstart recovery. Include the cheaper standard and heavier 0.5 MW production modules, and match both 3712181 and 3767371 fixtures. [Ship fuel coverage](../server/tests/frontierLoadFuel.test.ts) · [Hardpoint coverage](../server/tests/frontierDigitalChemistry3712181Hardpoints.test.ts) · [Relocation coverage](../server/tests/frontierSmartAssemblyRelocation.test.ts)
- Qualify 3767371 with the actual target seed, native fitting editor, and topology monitor before enabling the pilot for that build. Check rated versus live output, contention for the last MW or tf, concurrent Node changes and refits, startup with saved claims, interrupted fuel settlement, relocation, relink, and stale chain observations. Compare native, web and production readouts against the same committed state. Roll back through the pilot flag after settling any fitted-fuel interval and suspending supplemental grants, with stock lifecycle and fitted items still available. [Sharing coverage](../server/tests/frontierSmartNetworkResourceSharing.test.ts) · [Preview coverage](../server/tests/frontierSmartNetworkResourcePreview.test.ts) · [3767371 qualification](FRONTIER_BUILD_3767371_PORT_PLAN.md)

## On-chain Sui constants for Smart Assemblies

### Legacy World energy costs

The parent repository pins `world-contracts` at `ff2e743bb5e7ce9e440d9ffed410de824820eeff`. Its schema 1 energy manifest was authored for build 3502403 and lists 3712181 and 3767371 as compatible. All 25 manifest entries match the decoded 3767371 `createOnChain` roster and the costs in the saved 3767371 synchronization snapshot. Treat these values as the intended balance for that deployment and confirm them against the active World before relying on them at runtime. [Pinned energy manifest](../world-contracts/config/assembly-energy.json) · [Server validation](../server/src/services/frontier/networkNodeEnergyConfig.ts)

`EnergyConfig.assembly_energy` is a mutable shared `Table<u64, u64>` of type ID to stock energy cost. The deployment configurator writes 18 positive rows and represents the seven explicit zero costs by absent rows, which `energy::assembly_energy` reads as zero. A reservation through `reserve_energy` requires an operating source, including at zero cost. [Move energy primitive](../world-contracts/contracts/world/sources/primitives/energy.move) · [World configurator](../world-contracts/ts-scripts/network-node/configure-fuel-energy.ts)

| Type ID | Smart Assembly | Stock energy |
| ---: | --- | ---: |
| 77917 | Heavy Storage | 500 |
| 84955 | Heavy Gate | 950 |
| 87119 | Mini Printer | 50 |
| 87120 | Heavy Printer | 250 |
| 88063 | Refinery | 100 |
| 88064 | Heavy Refinery | 200 |
| 88067 | Printer | 100 |
| 88068 | Assembler | 200 |
| 88069 | Mini Berth | 100 |
| 88070 | Berth | 200 |
| 88071 | Heavy Berth | 300 |
| 88082 | Mini Storage | 50 |
| 88083 | Storage | 100 |
| 88086 | Mini Gate | 0 |
| 88092 | Network Node | 0 |
| 88093 | Shelter | 0 |
| 88094 | Heavy Shelter | 0 |
| 90184 | Relay | 1 |
| 91871 | Nest | 0 |
| 91978 | Nursery | 100 |
| 92279 | Mini Turret | 10 |
| 92401 | Turret | 20 |
| 92404 | Heavy Turret | 40 |
| 95627 | Mini Catapult | 0 |
| 95677 | Heavy Catapult | 0 |

### Network Node configuration

| Value | Authority and behavior |
| --- | --- |
| **1,000** stock energy max, **1,000 m³** fuel volume, **3,000 s** base fuel interval | Build 3767371 Network Node `88092` `smartAnchor` values passed to Move at creation. The server encodes volume at `10⁶` integer subunits per m³ and the interval in milliseconds. Read existing nodes' confirmed values. [Node snapshot](../server/src/services/frontier/suiAssemblySnapshot.ts) · [Node Move implementation](../world-contracts/contracts/world/sources/network_node/network_node.move) |
| **60,000 ms** minimum base interval, **10–100** inclusive fuel efficiency, **100** divisor | Legacy Move limits. `FuelConfig` stores efficiency by fuel type. An operating Node burns one unit per `floor(base_interval_ms × efficiency / 100)`, governed by the Sui Clock (`0x6`) and independent of stock demand. At the authored base interval, D1 (`88335`) at 10% burns every 300 s, and D2 (`88319`) at 15% burns every 450 s. The local emulator's Unstable Fuel (`77818`) is 8%, while the Sui bridge seeds an absent entry at 10% and preserves an existing chain value. Read the selected deployment's fuel rows for actual rates. [Move fuel primitive](../world-contracts/contracts/world/sources/primitives/fuel.move) · [Sui bridge](../server/src/services/frontier/suiAssemblyChain.ts) · [Local fuel policy](../server/src/services/frontier/networkNodeFuelRuntime.ts) |
| **80,000 m**, inclusive | Server topology radius for eligible same-system bindings. Initial automatic selection uses the nearest same-owner Node. Existing binding and owner-approval rules govern later changes. [Grid topology](frontier-network-node-energy.md) |

`EnergySource` starts with zero production and reservations, sets production to its authored maximum when started, and clears both current production and reservations when stopped. Available energy is `max(0, current production − total reserved)`. Before admitting an online request, the server also accounts for committed requests awaiting confirmation and applicable temporary holds. Release looks up the current configured cost, while an edit to `EnergyConfig` does not reprice existing aggregate reservations. Any future rebalance needs a controlled offline and re-admit sequence or an explicit migration. [Move energy primitive](../world-contracts/contracts/world/sources/primitives/energy.move) · [Online admission](../server/src/services/frontier/networkNodeEnergyRuntime.ts)

For deployment acceptance, resolve `EnergyConfig` and `FuelConfig` from the synchronized legacy World identity. Record the chain ID, World package and registry, config object IDs and versions, and read every energy table page. Require the 18 expected positive rows, absence of the seven explicit zeros, and no extra rows. Compare a live Node's max/current/reserved production and fuel values before and after a confirmed online/offline cycle on an isolated World. The saved 3767371 snapshot covers manifest parity. Live RPC read-back remains pending. [Chain reader](../server/src/services/frontier/suiAssemblyChain.ts) · [Synchronization](../server/src/services/frontier/suiAssemblySync.ts) · [World setup](FRONTIER_WORLD_SYNC.md)

### Modular Sui PowerGrid

Localnet publishes the modular `power` package alongside the legacy World under separate package, registry and type identities. `power::power_grid` v1 uses integer MW. Its fuel quantity, properties and burn math use a scale of **10,000** and **1,000 ms/s**. One grid permits up to **100** connected loads, **100** generators, and **100** fitted or stashed fuel bays in total. Each bay has a maximum capacity of **18,446,744,073,709** whole fuel units. The grid pools online bays by fuel type, scales generator output by fuel volatility, and settles granted load against Sui time. Firm overload trips the grid and requires a reset. These rules describe the modular contract. The Smart Assembly stock costs above belong to the legacy World. [Package topology](../world-contracts/docs/package-topology.md) · [PowerGrid](../world-contracts/contracts/power/sources/power_grid.move) · [Fuel math](../world-contracts/contracts/power/sources/fuel_math.move)

Treat adoption as a separate deployment milestone. Qualify the mapping from game entities and fitted items to modular objects, and choose a precision that preserves fractional loads such as 0.1 MW. Specify how existing FIFO fuel, desired switches, pending work, and legacy reservations migrate before assigning power authority to the modular package. Exercise all native, dApp and historical Move call paths that could bypass the new grants on an isolated deployment. Switch only after reconciliation can fence stale projections and recover from a partially completed cutover. [Move load and trip tests](../world-contracts/contracts/power/tests/grid_load_tests.move) · [Deployment upgrade constraints](../world-contracts/docs/package-topology.md#upgrade-invariants-and-current-limitation)
