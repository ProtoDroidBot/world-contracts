# Smart Assembly Relocation in Frontier 3712181

The relocation flow now admits completed local assemblies from the authored catalog, including Field Storage (`87566`) and Refuge (`87160`). The owner can unanchor the unit, move it within the same grid, and anchor it again. The unit keeps its game item ID, owner, fittings, contents, and damage. Unanchoring suspends the assembly's services. Construction consumes materials to create an assembly, and dismantling recovers materials and contents. Relocation updates the existing assembly's pose.

The rollout target is same-grid relocation for all 39 authored deployable assembly types in 3712181. Eligibility follows the completed inventory item and its authored placement and service rules. The rollout preserves existing publication and construction availability. [3712181 port plan](FRONTIER_BUILD_3712181_PORT_PLAN.md) · [Deployment definitions](../server/src/services/frontier/deploymentRuntime.ts)

## Implemented Player Flow

1. From your active ship, right-click an eligible deployed assembly and select **Relocate Assembly**. Select **Unanchor**. If the assembly is still activating, hosts an occupied berth, or has a competing operation, resolve the reported blocker first. Existing Industry and Digital Chemistry jobs can move with the assembly.
2. Enter an XYZ displacement in metres along the world axes. Blank fields count as zero. Select **Preview Move** to validate the destination and display a hologram when the scene can render one. Select **Move Assembly** to apply the preview. The native controls preserve the current orientation.
3. Select **Anchor** at the new position, or anchor at the current position without moving. Local anchoring commits immediately. For an enabled Sui assembly, wait for confirmation at release and anchor. The server requests onlining after anchor confirmation if the assembly kept its power reservation. Publish the location again through the normal publication action where the type supports it.

The ship, starting pose, and destination must share a grid and interaction scope. Each move is limited to 2,500 m. Ship reach is 2,500 m from each pose, measured from the surface of the bounding envelope for large hulls. The server checks a conservative hull sweep against scene collision bounds and checks deployed assembly clearance at the destination. A rejected move or anchor leaves the assembly at its saved pose. [Native controls](../tools/frontier-client/smart_assembly_relocation_3712181_adapter.py) · [Geometry checks](../server/src/space/smartAssemblyRelocationGeometry.ts)

## Implemented Server Contract

`smartAssemblyService` exposes relocation protocol version 1. XYZ input uses absolute world coordinates in metres. The optional yaw, pitch, and roll input uses radians. Returned rotation uses degrees. Successful state responses contain `itemID`, `phase`, `revision`, `position`, `rotation`, and `powerRetained`. An accepted replay also returns `replayed: true`. [Macho handlers](../server/src/services/frontier/smartAssemblyService.ts)

| RPC | Behavior |
| --- | --- |
| `get_assembly_relocation_protocol()` | Reports the protocol version, eligible types, movement limits, coordinate frame, and rotation units. |
| `get_assembly_relocation(itemID)` | Returns the owned assembly's current pose, phase, and revision. |
| `unanchor_assembly(itemID, expectedRevision)` | Suspends assembly functions, revokes location publication, and increments the revision. A valid Network Node connection can keep an online assembly powered. |
| `preview_assembly_move(itemID, position, rotation?)` | Checks the pose while unanchored and returns the current revision. The server rechecks clearance when the move is committed. |
| `move_assembly(itemID, expectedRevision, position, rotation?)` | Revalidates ownership, phase, geometry, and occupancy, then commits the pose. The unit stays unanchored. |
| `anchor_assembly(itemID, expectedRevision)` | Revalidates the saved pose and any retained travel route. A local unit can resume its prior online state if it has retained power or can operate at the destination without it. A Sui unit restores service after anchor and any required onlining confirmation. |

Existing deployed items start anchored at revision `0`. `evejsFrontierAssemblyRelocation` stores the phase, revision, previous operating status while released, and the last normalized operation on the existing item row. Each accepted mutation saves that row durably before refreshing the scene. Exact retries of the latest operation return its saved result and can repair an interrupted scene update. Clients with older revisions must refresh. Fittings and inventory remain attached by their original item IDs, including nested contents and their owners. [Relocation runtime](../server/src/services/frontier/smartAssemblyRelocationRuntime.ts) · [Item store](../server/src/services/inventory/itemStore.ts) · [Scene projection](../server/src/space/runtime.ts)

**Interact and every player-facing assembly function require the assembly to be anchored.** The rule applies throughout unanchoring, movement, and re-anchoring, including inventory, production controls, fitting, berthing, travel, and Network Node services. Once anchored, each function still enforces its own power, access, and range requirements. The released ball stays visible in space, and the owner can still use relocation controls. Its warp target and published coordinates are suspended. A relocation revision invalidates old GUI sessions, fitting previews, and queued requests. On restart the scene loads the last durable pose and phase, and one ball represents the original item ID. [Interaction runtime](../server/src/services/frontier/deploymentRuntime.ts) · [Request runtime](../server/src/services/frontier/smartAssemblyRequestRuntime.ts) · [Location publication](../server/src/services/frontier/structurePublicationRuntime.ts)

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
| Local monuments | SEER I `89775`, SEER II `89776`, HARBINGER I `89777`, HARBINGER II `89778`, RAINMAKER II `89779`, RAINMAKER I `89780` | Add surface-based interaction reach and geometry checked against the full hull. Their authored 3,000 m radii exceed the current 2,500 m centre-range limit. |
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

Move type eligibility, placement constraints, and service checks into server policy derived from the authored definition plus explicit per-family rules. Expose supported types and movement limits to the native client so its menu follows the same authority. Qualify Field Refinery and Field Printer first, then walls and monoliths, then the large monuments. Use the authored collision shape or a verified enclosing bound and validate both interaction reach and destination footprint. Retain the saved-pose recovery path even if admission of new unanchor requests for a type is disabled. [Current policy and geometry](../server/src/services/frontier/smartAssemblyRelocationRuntime.ts) · [Client staging](../tools/frontier-client/frontier_windows_client.py)

Qualify the player-owner path first. Add NPC and faction relocation through their existing assembly control authority, with the same occupancy, geometry, and revision checks and a live actor in the scene. [NPC assembly control](../server/src/services/frontier/deploymentRuntime.ts)

### 2. Preserve Sui Identity

The current Move `unanchor` path consumes the object UID, and the Sui bridge rejects a changed location hash on an existing object. Add compatible, sponsor-authorized relocation transitions on the existing object. Keep the derived UID, OwnerCap, tenant and registry stable. The release transaction records the relocation phase, assigns a transit commitment, and removes the public coordinates. The anchor transaction validates the expected revision and updates the location commitment and registry together. Use a revision-bound commitment so an old proof becomes invalid even if the assembly returns to its old coordinates. Retain compatibility with legacy commitments at revision zero. [Move assembly lifecycle](../world-contracts/contracts/world/sources/assemblies/assembly.move) · [Location primitives](../world-contracts/contracts/world/sources/primitives/location.move) · [Sui chain bridge](../server/src/services/frontier/suiAssemblyChain.ts)

Serialize relocation with the existing Sui worker. Journal the operation ID, expected revision, source and destination commitments, and transaction outcome. Keep the game item present in the snapshot's identity set and expose its relocation as an explicit state. Suspend normal status, contents, link, and publication reconciliation during pending transitions. Allow movement after release is confirmed and restore the anchored state after anchor confirmation. Reserve the anchor footprint until the pending outcome is known. Recover from the journal and the observed chain state so retries converge on one move. Separate the upgraded call package from the original type origin and registry. Verify still-callable historical functions and feature sidecars on a populated Localnet before enabling a type. [Assembly synchronization](FRONTIER_ASSEMBLY_SYNC.md) · [Sui reconciliation](../server/src/services/frontier/suiAssemblySync.ts) · [Package upgrade invariants](../world-contracts/docs/package-topology.md#upgrade-invariants-and-current-limitation)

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
