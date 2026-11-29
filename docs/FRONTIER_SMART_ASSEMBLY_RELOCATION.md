# Smart Assembly Relocation in Frontier 3712181

The relocation flow now admits completed local assemblies from the authored catalog, including Field Storage (`87566`) and Refuge (`87160`). The owner can unanchor the unit, move it within the same grid, and anchor it again. The unit keeps its game item ID, owner, fittings, contents, and damage. Unanchoring suspends the assembly's services. Construction consumes materials to create an assembly, and dismantling recovers materials and contents. Relocation updates the existing assembly's pose.

The rollout target is same-grid relocation for all 39 authored deployable assembly types in 3712181. Eligibility follows the completed inventory item and its authored placement and service rules. The rollout preserves existing publication and construction availability. [3712181 port plan](FRONTIER_BUILD_3712181_PORT_PLAN.md) · [Deployment definitions](../server/src/services/frontier/deploymentRuntime.ts)

## Implemented Player Flow

1. From your active ship, right-click an eligible deployed assembly and select **Relocate Assembly**. Select **Unanchor**. If the assembly is still activating, hosts an occupied berth, or has a competing operation, resolve the reported blocker first. Existing Industry and Digital Chemistry jobs can move with the assembly.
2. Enter an XYZ displacement in metres along the world axes. Blank fields count as zero. Select **Preview Move** to validate the destination and display a hologram when the scene can render one. Select **Move Assembly** to apply the preview. The native controls preserve the current orientation.
3. Select **Anchor** at the new position, or anchor at the current position without moving. Local anchoring commits immediately. For an enabled Sui assembly, wait for confirmation at release and anchor. The server requests onlining after anchor confirmation if the assembly kept its power reservation. Publish the location again through the normal publication action where the type supports it.

For **Preview Move** and **Move Assembly**, the ship, starting pose, and destination must share a grid and interaction scope. Each manual move is limited to 2,500 m. Ship reach is 2,500 m from each pose, measured from the surface of the bounding envelope for large hulls. The server checks a conservative hull sweep against scene collision bounds and checks deployed assembly clearance at the destination. A refused move or anchor leaves the current movement state intact. [Native controls](../tools/frontier-client/smart_assembly_relocation_3712181_adapter.py) · [Geometry checks](../server/src/space/smartAssemblyRelocationGeometry.ts)

### Physical movement and the Field Storage pilot

An unanchored hull can take collision impulses without a mobility fit. To use powered movement, fit a Field Storage offline with one Power Generator, Engine R10, and Fuel Bay, then attach at least one External Thruster to an R10 **Booster** socket. You can keep the existing Emergency Printer fit. The positions below are one verified layout in the fitting editor's X/Y/Z axes. [Mesh mapping](../server/src/services/frontier/data/fieldStorageMobility3712181.json)

| Module | Position | Rotation in degrees |
| --- | --- | --- |
| Power Generator (`95318`) | `0, -1, -4` | `0, 0, 0` |
| Propulsion Engine R10 (`95320`) | `1, -3, 5` | `0, 90, 0` |
| Fuel Bay (`95324`) | `1, 0, 4` | `0, 0, 0` |
| External Thruster (`95326`) | An R10 Booster socket | The socket's authored rotation |

Power the Power Generator and Engine through **Fit Modules**. In **Relocate Assembly**, use **Load Fuel** to fill the Fuel Bay with compatible fuel from the active ship. The Fuel Bay stays fitted while it contains fuel. Unanchor, enter a world heading and throttle, and choose **Apply Thrust**. **Stop Thrust** cuts power and allows the hull to coast to a stop. Fuel exhaustion also cuts thrust. Wait for the hull to settle before anchoring at its current position. Movement orders for a fitted and online Command Module are a follow-on. [Propulsion runtime](../server/src/services/frontier/smartAssemblyPropulsionRuntime.ts) · [Native controls](../tools/frontier-client/smart_assembly_relocation_3712181_adapter.py)

## Implemented Server Contract

`smartAssemblyService` exposes relocation protocol version 1. XYZ input uses absolute world coordinates in metres. The optional yaw, pitch, and roll input uses radians. Returned rotation uses degrees. Successful state responses contain `itemID`, `phase`, `revision`, `position`, `rotation`, and `powerRetained`. An accepted replay also returns `replayed: true`. [Macho handlers](../server/src/services/frontier/smartAssemblyService.ts)

| RPC | Behavior |
| --- | --- |
| `get_assembly_relocation_protocol()` | Reports the protocol version, eligible types, movement limits, coordinate frame, and rotation units. |
| `get_assembly_relocation(itemID)` | Returns the owned assembly's current pose, phase, and revision. |
| `unanchor_assembly(itemID, expectedRevision)` | Suspends assembly functions, revokes location publication, and increments the revision. A valid Network Node connection can keep an online assembly powered. |
| `preview_assembly_move(itemID, position, rotation?)` | Checks the pose while unanchored and returns the current revision. The server rechecks clearance when the move is committed. |
| `move_assembly(itemID, expectedRevision, position, rotation?)` | Revalidates ownership, phase, geometry, and occupancy, then commits the pose. The unit stays unanchored. |
| `drive_assembly(itemID, expectedRevision, heading, throttle)` | Sets owner-controlled heading and thrust on the released mobility pilot. The server validates its fitted and fueled propulsion system. |
| `stop_assembly(itemID, expectedRevision)` | Cuts commanded thrust. The hull continues to settle under normal movement and collisions. |
| `load_assembly_fuel(itemID, expectedRevision, stackID, quantity)` | Loads whole compatible fuel units from the active ship into the fitted Fuel Bay while the assembly is anchored and offline. |
| `anchor_assembly(itemID, expectedRevision)` | Revalidates the current settled pose and retained travel route, then persists that pose. A local unit can resume its prior online state if it has retained power or can operate at the destination without it. A Sui unit restores service after anchor and any required onlining confirmation. |

Existing deployed items start anchored at revision `0`. `evejsFrontierAssemblyRelocation` stores the phase, revision, previous operating status while released, and the last normalized operation on the existing item row. Each accepted mutation saves that row durably before refreshing the scene. Exact retries of the latest operation return its saved result and can repair an interrupted scene update. Clients with older revisions must refresh. Fittings and inventory remain attached by their original item IDs, including nested contents and their owners. [Relocation runtime](../server/src/services/frontier/smartAssemblyRelocationRuntime.ts) · [Item store](../server/src/services/inventory/itemStore.ts) · [Scene projection](../server/src/space/runtime.ts)

**Interact and stock assembly services require the assembly to be anchored.** The rule applies throughout unanchoring, movement, and re-anchoring, including inventory, production controls, fitting, berthing, travel, and Network Node services. Once anchored, each function still enforces its own power, access, and range requirements. The released ball stays visible in space, and the owner can use relocation controls. Its warp target and published coordinates are suspended. Relocation revisions protect manual fitting drafts, preset previews, and queued assembly requests. On restart the scene loads the last durable pose and phase, and one ball represents the original item ID. [Interaction runtime](../server/src/services/frontier/deploymentRuntime.ts) · [Request runtime](../server/src/services/frontier/smartAssemblyRequestRuntime.ts) · [Location publication](../server/src/services/frontier/structurePublicationRuntime.ts)

An online assembly can retain power from an eligible Network Node while moving within its range. The server accounts for the retained draw until power is lost or normal anchored onlining resumes. Sui keeps its released service state during the move and uses a separate server-side reservation for retained power. [Power accounting](../server/src/services/frontier/networkNodeEnergyRuntime.ts) · [Relocation runtime](../server/src/services/frontier/smartAssemblyRelocationRuntime.ts)

Paid Industry and Digital Chemistry jobs keep their IDs, progress, inputs, and pending outputs. Existing work can advance while the assembly retains power. If power drops, the saved work clock pauses and resumes when the anchored assembly is online again. Starting jobs, transferring materials, and withdrawing output require an anchored assembly. [Industry production](../server/src/services/frontier/industryProduction.ts) · [Digital Chemistry jobs](../server/src/services/frontier/digitalChemistry3712181Runtime.ts)

Gate links and catapult destinations remain configured during a move. Travel in either direction stays unavailable while a required endpoint is released. Re-anchoring rechecks the route and the distance limits before it becomes usable again. Native catapults target a solar system, so their route check uses the catapult's anchor and its configured target system. [Travel runtime](../server/src/services/frontier/deploymentRuntime.ts)

Chain operations record `unanchoring` or `anchoring` on the same item row while the transaction worker reconciles the operation. `EVEJS_ASSEMBLY_RELOCATION_DISABLED_TYPES` can disable new unanchor requests by comma-separated type ID. Saved relocations retain their recovery path. [Relocation runtime](../server/src/services/frontier/smartAssemblyRelocationRuntime.ts) · [Sui worker](../server/src/services/frontier/suiAssemblySync.ts)

Sui relocation defaults to disabled. On an upgraded 3712181 deployment, `EVEJS_SUI_ASSEMBLY_RELOCATION_PACKAGE_ID` selects the call package and `EVEJS_SUI_ASSEMBLY_RELOCATION_TYPE_ORIGIN` identifies the package that introduced `location::RelocationKey`. `EVEJS_SUI_ASSEMBLY_RELOCATION_TYPES` opts in individual type IDs. Assembly and registry identity continue to use the original synchronized world. [Sui worker configuration](../server/src/services/frontier/suiAssemblySync.ts)

### 3712181 Localnet rollout

On an existing 3712181 Localnet, run the in-place upgrade from the repository that owns the running `sui-playground` container. The action uses the existing package upgrade capabilities and records the guarded call packages and relocation type origins in synchronized metadata. It preserves the original world package ID, Object Registry, Admin ACL, Catapult type origin, and Catapult registry. Rerun `upgrade-travel` if the operation is interrupted. [World launcher](../FrontierWorld.ps1) · [Package and registry identities](../world-contracts/docs/package-topology.md)

```powershell
.\FrontierWorld.ps1 upgrade-travel -Build 3712181
```

The same action registers the package addresses after a fresh deployment that already includes the guarded code. It reuses those publications when the guarded APIs and Catapult dependency are already in place.

Package rollout leaves relocation disabled unless an operator enables individual types. Add the desired IDs to `EVEJS_SUI_ASSEMBLY_RELOCATION_TYPES` in the 3712181 server environment. The travel IDs are `84955` and `88086` for Gates and `95627` and `95677` for Catapults. The worker reads the call packages and type origins from synchronized metadata. Manual package and origin overrides remain available for deployments without that metadata. Keep the deployed type origins available to recover pending moves and operate assemblies that have already moved. [Sui worker configuration](../server/src/services/frontier/suiAssemblySync.ts)

To opt in only on one Localnet, put `travel-relocation.<chainId>.json` beside its synchronized `world.private.json`. Set `worldPackageId` and `objectRegistryId` to that world's original IDs and list the selected Gate and Catapult IDs in `typeIDs`. The 3712181 server reads this file when it initializes the Sui worker for that chain. [Sui worker configuration](../server/src/services/frontier/suiAssemblySync.ts)

Storage units with an installed chain extension remain ineligible until the custody path can reject proofs prepared at an earlier location. If combat destroys an already released chain-backed assembly, reconciliation quarantines the surviving chain object for relocation-aware retirement. [Storage contract](../world-contracts/contracts/world/sources/assemblies/storage_unit.move) · [Sui reconciliation](../server/src/services/frontier/suiAssemblySync.ts)

## Verification and Native Acceptance

The initial Field Storage and Refuge implementation run passed 102 targeted server tests, including eight relocation tests, and 23 Python client and staging tests. Its 3712181 patch set passed independent archive verification on a disposable copy. Five separate construction-presentation cases also failed with the pre-relocation runtime. The broader catalog rollout and the two-pilot Windows session remain open for verification. [Relocation tests](../server/tests/frontierSmartAssemblyRelocation.test.ts) · [Client tests](../tools/frontier-client/test/test_3712181_smart_assembly_relocation.py) · [Independent stage verifier](../tools/frontier-client/verify_3693609_stage.py)

Run the focused checks from the repository root with the generated 3712181 seed and CPython 3.12. The archive tests use the retail archive as input and patch a temporary copy. [Seed and staging commands](FRONTIER_BUILD_3712181_PORT_PLAN.md#generated-database-and-windows-stage)

```powershell
npm run build:server
npm run build:tests
$env:EVEJS_TEST_STORE_BASELINE_ROOT = '_local/frontier-gameStore/3712181'
node scripts/Tests/run-isolated-tests.js --test-concurrency=1 server/tests/frontierSmartAssemblyRelocation.test.js
& .\_local\frontier-contract-python312\Scripts\python.exe -B -m unittest discover -s tools/frontier-client/test -p 'test_3712181_smart_assembly_relocation*.py'
```

For the native check, use a disposable stage and two pilots. Put inventory into Field Storage and fit a Refuge. Observe unanchor, a rejected preview, a valid move, and anchor. Check that both pilots acquire one ball with the original ID at the new pose, that a pending hologram clears on edit, close, or session change, and that the owner retains the same fitting and item rows after reconnect and restart. Exercise normal construction and dismantling as controls. [Windows native procedure](FRONTIER_BUILD_3712181_PORT_PLAN.md#client-side-patch-port)

## Finished Assembly Roster

Use `npm run frontier:catalogs-3712181` to regenerate the target catalogs. Join `spaceComponentsByType.jsonl` to `types.jsonl` by `_key` and select the `smartDeployable` rows with construction costs. There are 14 local and 25 Sui-backed types. Treat an instance as finished once its inventory type matches the completed definition, it is deployed in space, and its activation has cleared. Construction sites, authored scenery, and completed ships have their own lifecycles. A scenery prop that shares a Berth graphic follows the scenery rules. [Catalog exporter](../tools/frontier-static/export_frontier_catalogs_3693609.py) · [Deployment runtime](../server/src/services/frontier/deploymentRuntime.ts) · [Berth and prop IDs](FRONTIER_UNPUBLISHED_SHIPS_AND_BERTHS_PLAN.md#berths-and-shipyards-in-the-catalog)

| Assembly family | Finished types | Requirement to enable relocation |
| --- | --- | --- |
| Local storage and fitting | Refuge `87160`, Field Storage `87566` | Implemented. Complete the two-pilot native check. |
| Local production | Field Refinery `87161`, Field Printer `87162` | Retain paid jobs and escrow on the hull and fitted modules. Restore recipe and inventory access at the new pose. |
| Local walls and monoliths | Monolith 1 `88098`, Monolith 2 `88099`, Wall 1 `88100`, Wall 2 `88101` | Verify footprint, rotation, placement zones, and collision through the full path. |
| Local monuments | SEER I `89775`, SEER II `89776`, HARBINGER I `89777`, HARBINGER II `89778`, RAINMAKER II `89779`, RAINMAKER I `89780` | Verify the existing surface-based interaction reach and swept hull bounds on the 3,000 m radius models. |
| Sui storage | Heavy Storage `77917`, Mini Storage `88082`, Storage `88083` | Preserve the original Sui object, owner and guest partitions, singleton contents, access grants, and extension configuration. Settle or block outstanding custody and logistics work. |
| Sui turrets | Mini Turret `92279`, Turret `92401`, Heavy Turret `92404` | End targeting and firing while released. Preserve ammunition, priority and extensions, then recreate sensor and effect registrations at the new pose. |
| Sui production | Mini Printer `87119`, Heavy Printer `87120`, Refinery `88063`, Heavy Refinery `88064`, Printer `88067`, Assembler `88068`, Nursery `91978` | Preserve paid work, escrow, and output, including work on fitted children. Suspend chain sidecar updates during transit and reconcile at the new anchor. |
| Sui shipyards | Mini Berth `88069`, Berth `88070`, Heavy Berth `88071` | Preserve production and output custody. Check ship delivery and withdrawal at the new pose. |
| Sui fitting and hangars | Shelter `88093`, Heavy Shelter `88094`, Nest `91871` | Require empty active and persisted berths. Suspend fitting, Shell access and spawn selection as applicable, and reopen them after anchoring and authorization. |
| Sui economy | Relay `90184` | Preserve inventory. Bind prepared payment and trade actions to the relocation revision and recheck access and range at the new pose. |
| Sui travel | Heavy Gate `84955`, Mini Gate `88086`, Mini Catapult `95627`, Heavy Catapult `95677` | Quiesce travel and links, invalidate permits and location proofs, and revalidate placement, link, and destination rules. |
| Sui power | Network Node `88092` | Preserve fuel and owner state. Settle power holds, scans, and pending transactions. Validate destination anchor rules and each affected dependency before moving a node with attached assemblies. |

Field Refinery, Field Printer, Assembler, Mini Berth, Berth, Heavy Berth, Shelter, Heavy Shelter, and Nursery are authored unpublished. Preserve those flags and qualify relocation against completed instances created through the supported paths for each profile. [Berth deployment and publication](FRONTIER_UNPUBLISHED_SHIPS_AND_BERTHS_PLAN.md) · [Relay economy runtime](../server/src/services/frontier/frontierEconomyRuntime.ts) · [Shell progression](../server/src/services/frontier/progressionRuntime.ts)

## Rollout Sequence

### 1. Extend Local Relocation

Qualify the server’s existing type eligibility, placement limits, and per-family service checks. The native menu reads the eligible types and movement limits from the server. Exercise Field Refinery and Field Printer under their existing access rules, then walls, monoliths, and large monuments. Use the authored collision shape or a verified enclosing bound and validate both interaction reach and destination footprint. Retain the saved-pose recovery path even if admission of new unanchor requests for a type is disabled. [Current policy and geometry](../server/src/services/frontier/smartAssemblyRelocationRuntime.ts) · [Client staging](../tools/frontier-client/frontier_windows_client.py)

Qualify the player-owner path first. Exercise NPC and faction relocation separately through the existing assembly control authority, with the same occupancy, geometry, and revision checks and a live actor in the scene. [NPC assembly control](../server/src/services/frontier/deploymentRuntime.ts)

### 2. Preserve Sui Identity

The legacy Move `unanchor` consumes the object UID. Use the existing sponsor-authorized relocation transitions on the original object. Keep the derived UID, OwnerCap, tenant and registry stable. The release transaction records the relocation phase, assigns a transit commitment, and removes the public coordinates. The anchor transaction validates the expected revision and updates the location commitment and registry together. The revision-bound commitment invalidates old proofs even if the assembly returns to its old coordinates. Preserve compatibility with legacy commitments at revision zero. [Move assembly lifecycle](../world-contracts/contracts/world/sources/assemblies/assembly.move) · [Location primitives](../world-contracts/contracts/world/sources/primitives/location.move) · [Sui chain bridge](../server/src/services/frontier/suiAssemblyChain.ts)

The Sui worker serializes relocation and journals the operation and transaction outcome. The game item stays in the snapshot's identity set, and pending phases suspend normal status, contents, link, and publication reconciliation. Movement follows release confirmation, and anchoring follows anchor confirmation. Verify the pending anchor footprint and journal recovery on a populated Localnet before enabling a type. Check historical functions and feature sidecars against the original type origin and registry with the upgraded call package. [Assembly synchronization](FRONTIER_ASSEMBLY_SYNC.md) · [Sui reconciliation](../server/src/services/frontier/suiAssemblySync.ts) · [Package upgrade invariants](../world-contracts/docs/package-topology.md#upgrade-invariants-and-current-limitation)

A finished chain-eligible item may still be waiting for its first Sui anchor. Resolve any uncertain submission first. When the worker can prove the derived UID has never been claimed, suppress auto-anchor during relocation and let the first anchor use the final pose. An already-deleted derived UID is a reconciliation error. [Sui snapshot and binding](../server/src/services/frontier/suiAssemblySnapshot.ts) · [Derived identity checks](../server/src/services/frontier/suiAssemblyChain.ts)

### 3. Qualify Sui Services

Start with an offline Mini Storage and re-anchor it within 80 km of its existing Network Node. Exercise owner and guest contents, singleton custody, extensions, access grants, and a lost transaction response. Extend the same-node flow to Storage and Heavy Storage, then enable turrets, production, shipyards, hangars, and the Relay after their roster checks pass. Cover offline and retained-power moves. For production, cover paid work on the root and fitted children, power loss during transit, and output collection after anchoring. [Storage and custody](FRONTIER_ASSEMBLY_ACCESS.md#cross-owner-custody) · [Industry job lanes](FRONTIER_SMART_INDUSTRY_JOB_LANES.md)

### 4. Qualify Travel and Power Infrastructure

The first guarded release keeps the historical Gate status disabled permanently and stores the current status separately for upgraded calls. Historical Gate and Catapult jumps therefore fail for that endpoint even if they were signed before the move or have an authorized legacy sponsor. The existing sponsor ACL and object IDs carry forward. The managed signer rejects historical travel selectors and pins their revision-aware replacements to the configured packages. [Gate contract](../world-contracts/contracts/world/sources/assemblies/gate.move) · [Catapult contract](../world-contracts/contracts/world_catapult/sources/catapult.move) · [Managed transaction signing](../server/src/services/frontier/suiAssemblyTransactions.ts)

The upgraded Gate path rechecks distance against both current location commitments and revisions. A permit for an earlier revision fails even if both gates return to their previous coordinates. Catapult distance is rechecked for the current source anchor and configured target system. Native travel waits for the chain worker to confirm the current route. An installed Gate extension must issue permits through the upgraded Gate package to travel through a relocated endpoint. [Smart Gate behavior](FRONTIER_SMART_GATES.md) · [Chain route synchronization](../server/src/services/frontier/suiAssemblyContents.ts)

Move nodes offline after settling scans and energy holds. The worker can retain existing offline dependents when the destination keeps every attachment within 80 km and the Move transaction confirms the same membership. Moving a dependent to a different node still needs an explicit rebind that validates owner, tenant, system, range, and capacity and updates the child and both nodes in one transaction. Restore fuel burn, energy accounting, scan and spawn eligibility through their normal activation paths. [Network Node energy](frontier-network-node-energy.md) · [Network Node contract](../world-contracts/contracts/world/sources/network_node/network_node.move) · [Remote scan energy holds](REMOTE_SOLAR_SYSTEM_SCANNING_PLAN.md)

## Release Checks for Each Family

- Exercise each type ID with a real deployed item. Verify owner and proximity checks, published and unpublished policy, collisions, operation conflicts, and service restoration. Include existing inventory and fully fitted instances where authored.
- Interrupt release, movement, and re-anchor before and after the game-store write or chain confirmation. Verify one instance at the last durable pose, no duplicated contents or debits, and idempotent mutation retries. Check that service workers and dApps reject stale revisions and prepared actions.
- Verify the owner and an observer receive the same pose in a two-pilot native session. Exercise a refused anchor and recovery at the last valid pose, then repeat after relog and server restart. Verify construction and dismantling through their regular entry points.
- Audit all 39 roster entries before enabling the full catalog. Keep the same-grid release boundary through that rollout. Longer-distance transport needs a separate custody, placement, and Network Node binding design.

## Follow-on plan for relocating fitted assemblies

Keep the existing **Relocate Assembly → Unanchor → Preview Move → Move Assembly → Anchor** workflow. Give an unanchored assembly two additional ways to change its pose. Collisions can bump the released hull, and the owner can propel it with a suitable fitted Power Generator, Propulsion Engine with connected Thrusters, and a Fuel Tank supplying the generator. All three movement paths converge on anchoring at the current validated pose. Keep the existing movement limits on **Preview Move** and **Move Assembly** and qualify physical movement on one grid first. The published fitting roster has 30 types. The nine unpublished Wave 6 layouts are for isolated fixtures. Continue to evaluate relocation eligibility, deployment claims, and player fitting availability under their respective policies. [Fitting rollout and publication](FRONTIER_SMART_ASSEMBLY_FITTING_PLAN.md#wave-6-unpublished-assemblies) · [Relocation capability and geometry](../server/src/services/frontier/smartAssemblyRelocationRuntime.ts)

### 1. Bind fitting drafts to the current anchor

The assembly snapshot and native draft commit carry both the fitting revision and the relocation revision. The server checks both before staging the fit and compares them again on the root row before committing changes to cargo or fitted singletons. The assembly must be anchored and offline, and the owner must meet the normal access rules. The fitting revision tracks fitted composition, and a round trip to the original pose invalidates drafts from the earlier anchor. An omitted relocation revision is accepted at revision zero. After the first relocation transition, a draft commit requires a revision-aware client. Ship Creation fitting uses its existing request format. [Creation RPC and snapshot](../server/src/services/frontier/creationService.ts) · [Atomic fitting commit](../server/src/services/frontier/smartAssemblyFittingRuntime.ts)

Preset preview plans carry the relocation revision through to the same atomic fit commit. Saved presets keep their assembly-type scope and fit fingerprint. The remaining work for this phase is to bind other state changes from a stale panel, including module power and the fitted recipe session, to the current anchor. Exercise requests in both orders when fit or power changes race unanchor. [Preset plan and apply](../server/src/services/frontier/smartAssemblyPresetRuntime.ts) · [Shared assembly state](../server/src/services/frontier/suiAssemblyState.ts)

### 2. Refresh the scene and editor from the durable state

The server projects the saved pose through the existing scene update and sends the owner the saved phase and revision after each durable relocation write, including chain confirmation. Exact retries can deliver the current state again. The owner’s menu can also read current state from the relocation RPC. The existing scene record carries position and stock activation state. [Relocation publication](../server/src/services/frontier/smartAssemblyRelocationRuntime.ts) · [Scene refresh](../server/src/space/runtime.ts)

At release, the native fitting panel clears unsaved drafts and preset preview tokens and closes its fitted recipe window. It discards replies from the previous anchor. Relocation controls remain available during release and pending confirmation. At re-anchor, the panel reads a fresh fitting snapshot. It rebuilds a valid prior preset preview with a fresh token when the assembly is offline and restores an open recipe window once the same fitted module and assembly are online. [Native fitting adapter](../tools/frontier-client/smart_assembly_fitting_3712181_adapter.py) · [Native relocation adapter](../tools/frontier-client/smart_assembly_relocation_3712181_adapter.py)

### 3. Simulate unanchored movement

The same-grid implementation is available for released hulls, with Field Storage as the [powered movement pilot](#physical-movement-and-the-field-storage-pilot). Further hull qualification and the live 3712181 two-pilot check remain open.

When release completes locally or is confirmed on Sui, make the existing deployable ball movable in the space simulation. Update collision push eligibility, static-body handling, and the client’s rigid and free ball representation at the phase boundary. Apply collision impulses to unanchored hulls, including hulls with no propulsion fit or fuel. Verify each type’s effective mass and inertia against its collision shape before rollout. Integrate position and velocity through the normal simulation and send movement updates for the same item ID. Retain the existing collision and damage rules for anchored hulls. [Collision simulation](../server/src/space/destiny/simulation/collisions.ts) · [Movement and persistence](../server/src/space/runtime.ts) · [Ball encoding](../server/src/space/destiny/stream/ballEncoding.ts)

Persist simulated pose and motion through the inventory-backed scene path, with durable checkpoints for phase changes, anchoring, and scene unload. Reconnects and restarts must restore one hull at the last committed pose. Keep motion samples separate from fitting and relocation revisions, and preserve the live pose and velocity through status-only refreshes. The manual preview range applies to that command. Collision and thrust movement use simulation, and manual previews revalidate from the live pose if motion invalidates them. [Manual relocation geometry](../server/src/space/smartAssemblyRelocationGeometry.ts)

Authorize propulsion against the released assembly and its owner in the existing relocation controls. Fit the mobility modules while anchored and offline, and load compatible fuel before release. Provide owner controls to steer, apply thrust, and stop. Qualify a complete mobility fit on one hull first. Add legal generator, engine, and fuel volume and verified exterior Thruster locators while preserving saved placements and preset compatibility. Start with the Creation Power Generator `95318`, Propulsion Engine R10 `95320`, External Thruster `95326`, and Fuel Bay `95324`. The External Thruster is unpublished in the 3712181 source. Test existing Chemistry recipe `155` through collection and fitting to qualify player sourcing under the existing publication rules. [Stock component contracts](FRONTIER_LEGACY_SHIP_CREATION_CONVERSION_PLAN.md#author-the-hulls-and-fittings) · [Chemistry catalog](../server/src/services/frontier/data/chemistry3712181.json)

Extend the assembly editor, atomic fit commit, and presets to support the engine’s typed exterior attachments. Reuse Creation attachment validation and verify the custody of each fitted Thruster through attach, detach, and preset application. Presets describe layout and attachments. The loaded fuel balance and queue belong to the assembly instance. [Assembly fitting commit](../server/src/services/frontier/smartAssemblyFittingRuntime.ts) · [Assembly presets](../server/src/services/frontier/smartAssemblyPresetRuntime.ts)

Reuse Creation resource checks, thrust and steering calculations, and persisted fuel accounting. Resolve them against the assembly’s fitted items. The Fuel Tank feeds the Power Generator, which supplies the engine and its connected Thrusters. Insufficient fuel, generator output, or a required module cuts thrust and leaves the hull to coast and respond to collisions. Associate applied thrust and fuel debits with the same persisted work so retries and restarts can recover them together. Check the live pose against its existing Network Node binding, reconcile retained power when coverage changes, and pause paid work if the reservation is lost. Keep the owner’s active ship and the assembly’s stock services under their respective authorities. [Creation flight authority](../server/src/services/frontier/creationControlAuthority.ts) · [Fuel Tank runtime](../server/src/services/frontier/fuelTankRuntime.ts) · [Network Node energy](../server/src/services/frontier/networkNodeEnergyRuntime.ts)

Replace the current `STOP`-only geometry assumption for released hulls with checks against their live pose. Anchor once the hull has settled, and recheck reach, footprint, clearance, and applicable Network Node and route rules at that pose. Save the accepted pose and zero velocity with the anchor or chain intent, and hold the hull there while confirmation is pending. Failed validation leaves the hull available for unanchored movement. A definitive chain rejection returns control at the saved pose. Verify collision behavior at a grid edge and recovery if the pilot loses range before considering movement across grids. [Relocation and anchor authority](../server/src/services/frontier/smartAssemblyRelocationRuntime.ts)

### 4. Prove fitting and service continuity on real saved instances

The 3712181 restart regression installs an Emergency Printer on both Field Storage and Refuge through the same Creation RPCs as the editor. Field Storage also gets the generator, engine, connected thruster, and Fuel Bay. The test gives each hull a new anchor pose, shuts down the server cleanly, and boots a new server process from the same disposable game store. It checks the assembly and module IDs, ownership and fitting flag, module power, placements and hardpoints, and a single scene ball at each new pose. A fresh preview and application of each saved preset leaves the matching fit intact. [Restart regression](../server/tests/frontierSmartAssemblyRelocationRestart.test.ts)

Field Storage's stock cargo and fitted recipe job suspend during relocation. The test verifies that the same stacks, fuel balance, and paid job survive re-anchoring and restart, then collects one scanner into Field Storage's own cargo. Refuge blocks unanchoring with an occupied berth, suspends its visiting-ship fitting, berthing, and clone eligibility while released, and restores access at the new anchor. Its fitted printer retains access to the recipe list. [Field Storage checks](../server/tests/helpers/smartAssemblyRestartFieldStorage.ts) · [Refuge checks](../server/tests/helpers/smartAssemblyRestartRefuge.ts)

Run the restart regression with the generated 3712181 data from PowerShell.

```powershell
npm run build:tests
$env:EVEJS_TEST_STORE_BASELINE_ROOT = '_local/frontier-gameStore/3712181'
$env:EVEJS_STATIC_JSONL_ROOT = '_local/frontier-sde/3712181'
npm run test:isolated -- --test-concurrency=1 server/tests/frontierSmartAssemblyRelocationRestart.test.js
```

Use the same restart checks when qualifying the other hulls and the Sui operation journal. For hulls with nested inventories, verify that stored rows stay with their original fitted item IDs and owners. Compare stock mesh and collision behavior, passive hull modifiers such as the Structural Brace, and damage fraction before release, during transit, and after anchor. Rebind proximity and cargo queries to the new pose, and republish through the normal action where supported. Measure external recipe cargo range from the current anchor on assemblies that use external storage. [Existing relocation fixture](../server/tests/frontierSmartAssemblyRelocation.test.ts) · [Fitted item validation](../server/src/services/frontier/smartAssemblyFittingRuntime.ts) · [Recipe cargo authority](../server/src/services/frontier/digitalChemistry3712181Access.ts)

| Order | Qualification | Evidence required before expanding |
| --- | --- | --- |
| 1 | Fit an Emergency Printer through the normal Creation RPC on Field Storage and Refuge. Move both with real persisted inventory. Qualify unpowered bumps and one complete mobility fit before adding a Wall and a large monument with a Structural Brace. | Field Storage still uses its own hold. Refuge still offers visiting-ship fitting and refuses release with an occupied berth. The mobility pilot stops producing thrust when its fuel runs out and can settle and anchor at the new pose. The monument keeps its collision and effective hull. Reopen the editor at the new pose and apply a freshly previewed preset. |
| 2 | Enable a qualified Sui-backed Mini Storage on the existing guarded deployment. Add the other storage tiers, then a Mini Printer with stock and fitted paid work. | The same Sui object, OwnerCap, binding, and owner and guest partitions survive a same-node move. Respect extension and custody blockers. The Mini Printer preserves its paid jobs, output escrow, and existing extra lane. Test a retained-power move and a power loss, including a fitted-child job through restart. |
| 3 | Qualify the remaining production and utility families, turrets, travel assemblies, and Network Nodes by exact type. Exercise the nine Wave 6 layouts in fixtures. | Test the applicable stock services in the [finished roster](#finished-assembly-roster). Include Relay trade authorization, turret ammunition and lock renewal, revision-aware gate permits and catapult routes, and Node fuel and dependents. In Wave 6 fixtures, exercise portable production, Berth output and delivery, Shelter occupancy, and Nursery Shell production under their existing gates. |

### 5. Verify recovery and stage the compatible client

The 3712181 local recovery tests inject a failed durable write at unanchor, move, and anchor. A separate test interrupts each operation after its SQLite commit and before scene projection or the service response, then forcibly terminates the server. A fresh process loads each committed phase and pose. Exact retries return the saved result without advancing the revision, replacing the assembly, duplicating the fitted module, or changing the cargo. Separate checks exercise retries that repair interrupted scene projection. An obstruction added after a move preview must be cleared before commit. An obstructed anchor stays released and can be retried after clearance. [Failure tests](../server/tests/frontierSmartAssemblyRelocation.test.ts) · [Hard-restart test](../server/tests/frontierSmartAssemblyRelocationCrash.test.ts)

The Mini Storage recovery tests use the production Sui worker and transaction journal with simulated chain responses. They cover a lost release reply, a failed local save after chain confirmation, replay of the same signed bytes, and definitive rejection. Before signing a new anchor, the worker rechecks persisted assembly footprints and checks live collisions when the assembly is loaded in a scene. If the position is blocked, the assembly returns to the released phase at its saved pose and the relocation window explains how to clear the obstruction or move. A confirmed anchor status is recovered from the chain before new clearance checks can reject it. [Sui recovery tests](../server/tests/frontierSuiAssemblyRelocationRecovery.test.ts)

A Sui assembly that has already been released can finish relocation if its type is later disabled for new releases, as long as the existing deployment identity is available. Keep the relocation call package and type origin stable until pending and released assemblies are recovered. A signed transaction is replayed from its saved bytes. A saved intent that has yet to be signed still takes its call package from the active deployment. [Local recovery admission](../server/tests/frontierSmartAssemblyRelocation.test.ts) · [Sui worker](../server/src/services/frontier/suiAssemblySync.ts)

The Sui worker quarantines a tracked released assembly if combat removes its local root, retaining its tracked identity and protecting dependent chain objects across retries. A relocation-aware chain retirement operation remains a rollout prerequisite for those assemblies. [Quarantine regression](../server/tests/frontierSuiAssemblyReconcile.test.ts)

Run the recovery checks with the same 3712181 environment as step 4, after building the server and tests.

```powershell
npm run test:isolated -- --test-concurrency=1 server/tests/frontierSmartAssemblyRelocationCrash.test.js server/tests/frontierSmartAssemblyRelocation.test.js server/tests/frontierSuiAssemblyRelocationRecovery.test.js server/tests/frontierSuiAssemblyReconcile.test.js
```

#### Manual 3712181 client checks

The fitting and relocation members in the staged Windows client matched their pinned hashes. The staged archive and manifest matched the stage marker. The automated checks leave the walkthrough below for manual testing.

- Exercise unanchor, valid and obstructed moves, failed anchor and recovery, and anchoring back at the original coordinates. Keep the native XYZ flow and verify the optional server rotation against the stock collision envelope and preserved local fit. Deny an old manual draft or preset token after anchoring and accept a fresh one. During transit, confirm the existing blocks on fitting, new jobs, transfers, withdrawals, and service use. Existing paid jobs advance on retained power or resume after the persisted pause. Check single collection and unchanged job and item IDs.
- Have a second pilot bump a released assembly without a mobility fit, then move a fully equipped hull under owner control. Verify ship and assembly collision response, spectator pose and velocity, steering and stopping, fuel consumption, and coasting after fuel or power loss. Deny propulsion commands from the observer. Exercise missing or disabled mobility modules, restart while drifting, and anchor attempts while moving or after the destination becomes obstructed. Verify that a settled hull can anchor with an empty tank and that the final pose, fitted modules, and fuel balance survive anchoring and restart.
- Use a disposable 3712181 stage and two pilots. Verify both fitting entry points, distinct old and new panel state, hologram cleanup, and one scene ball for both pilots after move, relog, and restart. Check that fitting and relocation failures leave the other stock menu entries usable. Pin and independently verify the changed archive members before a stage upgrade. Keep the owner and same-grid release boundary through the rollout. [Fitting adapter tests](../tools/frontier-client/test/test_3712181_smart_assembly_fitting.py) · [Relocation adapter tests](../tools/frontier-client/test/test_3712181_smart_assembly_relocation.py)
