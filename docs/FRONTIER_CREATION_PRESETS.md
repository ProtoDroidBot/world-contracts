# Frontier Creation Presets

## Goal

Allow a character to save the validated spatial composition of the active
Creation ship and later preview and atomically apply that composition to an
active Creation of the same hull type.

The Creation hull `typeID` remains the SDE template identity. A preset stores
the component type IDs and their spatial relationships, and receives a
separate canonical composition hash. Physical inventory item IDs are never
part of the durable preset.

## SDE authority

Build 3502403 supplies four authoritative tables:

- `creationTemplates`: hull parts, authored starting layouts, and type and
  capability restrictions.
- `creationParts`: valid cells and model hardpoint locators for each graphic
  part.
- `creationModules`: component occupancy shapes, capabilities, and hardpoint
  compatibility.
- `creationHardpointTypes`: mapping from logical hardpoint types to model
  locator sets.

The repo-local snapshot at `_local/frontier-sde/3502403` and its imported
game store at `_local/frontier-gameStore/3502403` are the build-3502403
authority. The snapshot validator reports three templates, 39 modules, 15
parts, and three hardpoint types.

Interior occupancy follows the native client convention: transform each local
cell, then add the placement position. EveJS uses the otherwise-unused
`rotation.x` and `rotation.y` fields as backwards-compatible planar reflection
flags: `180` mirrors that local coordinate within the authored occupancy
bounding box and `0` leaves it unchanged. Reflections happen before the native
`rotation.z` quarter-turn. The quarter-turn transforms are:

- 90 degrees: `(-y, x)`
- 180 degrees: `(-x, -y)`
- 270 degrees: `(y, -x)`

The `must_be_in_root` field is not enforced yet. The authored template 95968
places command module 95323, which has `must_be_in_root=1`, on part graphic
34871 whose variant is `part`. The native client validator also does not
enforce this field. It must remain advisory until its intended semantics are
resolved without invalidating an authored layout.

## Preset schema

Create a character-owned `creationPresets` runtime table. Each record contains:

- preset ID, owner ID, name, description, timestamps, and revision;
- target Creation hull type ID;
- schema version and SDE build/fingerprint;
- canonical composition hash;
- interior module logical node ID, type ID, part ID, grid position, local-X and
  local-Y reflection flags, and quarter-turn rotation;
- hardpoint provider node ID and provider index, target part ID, locator set
  and locator index, plus an optional attached exterior module type ID.

Do not store cargo, fuel, capacitor charge, ammunition, health, active
effects, industry jobs, escrow, or physical item IDs.

## Validation boundary

The server validates every complete final layout. Saving a previously valid
preset does not make it trusted forever. Loading revalidates it against the
current SDE immediately before the atomic commit.

Validation includes:

- known hull, logical parts, part graphics, and module types;
- discrete supported reflection/rotation transforms and integer cell placement;
- transformed occupancy entirely within the selected part;
- no cell collisions;
- final type and capability minimum/maximum restrictions;
- all declared provider hardpoints placed on a matching SDE locator;
- unique physical locator claims and provider slots;
- exterior compatibility and exactly one attachment per exterior module.

## Save flow

1. Require the requested ship to be the session's active, character-owned
   Creation.
2. Read the authoritative server state rather than accepting a layout from
   the client.
3. Validate the complete state.
4. Replace physical item IDs with deterministic logical node IDs.
5. Resolve hardpoint transforms to stable SDE locator identities.
6. Canonically sort the composition, calculate its hash, and persist it.

## Preview and apply flow

Preview requires the same active-ship check and a matching hull type. It
revalidates the preset, reuses already fitted same-type items first, and then
resolves missing components from active-ship cargo. It returns additions,
removals, missing components, cargo-capacity failures, industry/escrow
blockers, and resulting capacity changes.

The preview token is bound to the preset revision and current ship-state
hash. Apply rechecks both, rebuilds the plan, revalidates inventory and the
complete final layout, and commits all inventory moves and the Creation state
in one `moveItemsToLocationsAndUpdateItem` operation. It then sends one
`OnCreationChanged` notification and performs one derived-state refresh.

## Service and UI

Add Creation service operations for listing, saving, previewing, applying,
renaming, and deleting presets. Extend the existing Creation client service
adapter and management window with a Presets panel. The panel shows hull and
SDE compatibility, module and cell counts, a load diff, missing or blocked
items, and enables Apply only after a successful server preview.

## Implementation phases

1. **Complete.** Verify/restore the build-3502403 Creation SDE snapshot and
   imported tables.
2. **Complete.** Add the authoritative server layout validator and golden-test all authored
   templates.
3. **Complete.** Add `creationPresets` persistence, ownership, deletion, and player-transfer
   handling.
4. **Complete.** Implement save/list/rename/delete service operations.
5. **Complete.** Implement preview, item resolution, optimistic concurrency, and atomic
   apply.
6. **Complete.** Add the client service adapter and Presets management UI.
7. **Complete.** Add restart, owner-isolation, missing-item, blocked-removal, stale-SDE,
   concurrency, and client functional coverage.

**Pre-phase-6 patch complete.** Validated module mirror/flip transforms are
persisted in schema version 2, and the exact build-3502403 client adapter is
installed.

## Creation module mirror/flip extension

Build 3502403 already serializes all three `Rotation` fields but the retail
management editor only emits `rotation.x=0` and `rotation.y=0`. The EveJS client
adapter adds two non-conflicting held-module controls:

- `Shift + mouse wheel` toggles the local-X mirror;
- `Ctrl + mouse wheel` toggles the local-Y flip;
- an unmodified mouse wheel retains the retail 90-degree rotation behavior.

The server accepts only `0` or `180` on the reflection axes and still validates
the fully transformed SDE occupancy for part bounds and collisions. Preset
schema version 2 persists both axes; version-1 records remain loadable and
default missing reflection values to zero.

## Phase 1 verification

On 2026-09-20, `npm run frontier:validate -- --snapshot
_local/frontier-sde/3502403` completed successfully. The imported database
validation reports three Creation templates, 39 modules, 15 parts, and three
hardpoint types. No regeneration or replacement of the existing attested
snapshot was required.

## Phases 3-5 implementation

The `creationPresets` runtime table is SQLite-backed and grouped by character
owner. It participates in player export/import remapping and is purged with
private character state on character deletion. New database builds include the
table, while existing databases bootstrap it on first use.

The Creation service now exposes `list_presets`/`get_presets`, `save_preset`,
`rename_preset`, `delete_preset`, `preview_preset`, and `apply_preset`. Save,
preview, and apply require the requested Creation to be the session's active,
owned ship. Presets are owner-isolated and metadata changes increment their
revision.

Save canonicalizes the authoritative validated state into logical nodes and
SDE locator identities. Preview revalidates the composition hash and SDE
fingerprint, resolves fitted items before active-ship cargo, reports additions,
removals, missing types, industry/escrow blockers, and cargo/fuel/capacitor
capacity changes. Repeated component requirements may be fulfilled from one
cargo stack; the atomic inventory transaction assigns the resulting singleton
item IDs into the committed layout. Its short-lived token binds the owner, ship, preset revision,
complete Creation state, relevant cargo/fitting inventory, and deterministic
resolution plan.

Apply rebuilds that plan, rejects changed revisions or ship/inventory state,
revalidates the complete physical layout, and commits final module moves and
the serialized hull layout through one atomic item-table transaction. A
successful service apply emits one `OnCreationChanged` notification and one
derived-state refresh.

## Phases 6-7 implementation

The build-3502403 Creation client service now exposes typed convenience
methods for all preset RPCs and emits a local change signal after successful
save, rename, delete, or apply mutations. The native Creation management view
has a Presets tab with save, rename, confirmed delete, refresh, preview, and
apply controls. It displays hull and current-SDE compatibility, interior and
exterior module totals, authored occupancy-cell counts, cargo/load changes,
missing components, and server blockers. Apply remains disabled until a
successful preview supplies a short-lived token; all preset mutations consume
or invalidate the visible preview state.

The exact bytecode adapters remain fail-closed to build 3502403 and support a
verified transactional upgrade from the earlier mirror/flip-only wrapper.
The staged client is checked after patching and its manifest hashes are
refreshed without changing the signed retail source.

Coverage now proves SQLite persistence across a backend close/reopen,
owner-isolated RPC access, complete missing-component reporting, active
industry-job removal blocking, stale-SDE rejection, revision races, one-shot
preview tokens, client service forwarding and signals, presenter state, and
exact archive upgrade/idempotence. The restart test also caught and fixed a
cache-aliasing bug in the preset store: records are now cloned before mutation
so the game-store equality guard cannot suppress their durable write.

## Build 3712181

Open **Presets** in the 3D Creation fitting window to save the committed
fitting, rename or delete a preset, preview the components and placement, and
apply the preview. Finish or discard a pending fitting draft before saving,
previewing, or applying. Applying a preset refreshes the native 3D scene via
`OnCreationChanged`.

The preview lists individual module changes. **Added** is green, **Removed**
is red, and **Modified** is yellow. Modified rows show what changed in the
module's position, rotation, or mount. The summary lists missing components
separately.

The 3D fitting scene uses the same colors for holographic borders during a
preview. Red outlines the current location of a removed module. Green and
yellow outline proposed locations. Choose **Show Interior** to see borders
inside the hull.

While holding an interior module, use **Ctrl + wheel** to rotate around X,
**Alt + wheel** for Y, and **Shift + wheel** for Z. These are the native
placement controls. The server reads the editor's nested XYZ position and
rotation, resolves hardpoints from the target part catalog, and stores the
orientation with the preset. Use the existing Windows stage patch command to
upgrade a stopped 3712181 client. [Windows staging](FRONTIER_BUILD_3712181_PORT_PLAN.md#verification-and-rollout)

### Mini Printer fittings

Open your Mini Printer's Smart Assembly panel within interaction range and choose
**Fit Modules**. With the completed assembly offline, pick an Emergency Printer
from your ship cargo, set its local position and rotation, and apply the draft.
Move or remove a fitted module through the same draft. A **Refresh** reloads the
committed fitting if another session has saved a newer revision.

Use **3D preview** to see the fitting bay inside the stock Mini Printer model.
Use the fitting grid to place and rotate modules. Existing fits and presets
retain their saved positions and rotations.

Save a committed assembly fitting under **Presets**. A preview shows the changes
and checks that the required modules are available. Apply the preview while the
assembly is offline. A Mini Printer preset can be used on another Mini Printer
you own.

A powered Emergency Printer enables **Open fitted recipes** and runs its own
Digital Chemistry jobs while the assembly is online. It also enables one
additional job lane on the Mini Printer, up to the existing lane limit.
Fitted recipes use the assembly's own cargo bay when it has one. The stock Mini
Printer uses authorized ship cargo and other nearby inventories within transfer
range of the assembly.
Reopen the assembly window if the lane selector was opened before the power
change. A paid job must finish and its output must be collected before removing
the module that provides its lane.

### Printer, Refinery, Field Storage, and Relay fittings

Use **Fit Modules** and **3D preview** on the Printer, Heavy Printer, Refinery,
Heavy Refinery, Field Storage, or Relay. Each production bay accepts one module.
A Heavy Printer assembly takes a Printer or a Heavy Printer module. A Heavy
Refinery takes a Refinery or a Heavy Processor. Field Storage and Relay accept
one Emergency Printer. The Relay editor starts with a quarter-turn to fit its
bay. Presets apply to another owned assembly of the same exact type.

On a 3712181 development server, `/giveitem 190000002` and `/giveitem 190000003`
issue a Heavy Printer and Heavy Processor to the station hangar while docked.
Use `/createitem` with the same IDs to issue them to active ship cargo while in
space. Fit them through the normal Creation editor. Each draws 0.5 MW while
online on a ship. The Heavy Printer offers 21 historical printing recipes and
the Heavy Processor offers 23 historical refining recipes, each with the
batch limits of its deployed counterpart.

For Field Storage, open **Fit Modules** from the in-space context menu and use
**Take assembly offline** before editing the fit. Use **Bring assembly online**
to restore the hold service and use a powered fitted module. Fitted recipes
consume and deliver materials through the same Field Storage hold. Relay
recipes use eligible cargo within 2,500 m of the Relay. The Relay's transaction
hold remains available to its existing services.

When the assembly and fitted module are online, use **Open fitted recipes** for
that module's own jobs. A paid job must settle before its module can be removed.

### Smart Storage, Refuge, Nest, and Network Node fittings

Mini Storage, Storage, Heavy Storage, Refuge, Nest, and Network Node each
accept one Emergency Printer. Use **Fit Modules** and **3D preview** to inspect
each bay. Fit or apply a preset with the anchored assembly offline, then bring
the assembly and module online to open the fitted recipes.

Open Refuge's **Fit Modules** from its in-space context menu. This opens the
assembly's fitting editor alongside the existing service for fitting your
ship. Use **Take assembly offline** and **Bring assembly online** in the
assembly editor. The offline action checks for ships using the Refuge berth.

On Mini Storage, Storage, and Heavy Storage, the fitted recipe uses your
existing owner partition for ingredients and output, even when empty.
Refuge, Nest, and Network Node use eligible cargo within 2,500 m of the
assembly. [Wave 3 layouts](FRONTIER_SMART_ASSEMBLY_FITTING_PLAN.md#wave-3-storage-hangar-and-network-node-assemblies)

### Gate, Catapult, and Turret fittings

Mini Gate, Heavy Gate, Mini Catapult, Heavy Catapult, Mini Turret, Turret, and
Heavy Turret each accept one Structural Brace. Open the assembly panel and
choose **Fit Modules**. Use **3D preview** to inspect the bay in the stock
model. With the assembly anchored and offline, fit, move, or remove the brace,
or apply a preset from the same exact assembly type.

The brace adds 375 hull HP as soon as the fit is applied and has no separate
power control. Bring the assembly online using its normal controls to resume
stock operation. Gate links, Catapult destinations, and Turret ammunition and
targeting use their existing controls and rules.
[Wave 4 layouts](FRONTIER_SMART_ASSEMBLY_FITTING_PLAN.md#wave-4-gate-catapult-and-turret-assemblies)

### Monolith, Wall, SEER, HARBINGER, and RAINMAKER fittings

After your assembly finishes activating, open **Fit Modules** from its
in-space context menu. The editor is available for both variants of each
of the five assembly families. Use **3D preview** to inspect the bay in
its stock model.

Choose **Take assembly offline** to fit, move, or remove one Structural
Brace while the assembly is anchored. The brace adds 375 hull HP as soon
as the fit is applied. Presets can be applied to another owned assembly
of the same exact type. Use **Bring assembly online** to restore its
operational state. [Wave 5 layouts](FRONTIER_SMART_ASSEMBLY_FITTING_PLAN.md#wave-5-monolith-wall-seer-harbinger-and-rainmaker-assemblies)
