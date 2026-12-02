# Creation fitting for all buildable Smart Assemblies in 3712181

Give every buildable Smart Assembly its own Creation layout and **Fit Modules** editor. Each layout belongs to the exact completed assembly type. It describes the structure's parts, fitting cells, module limits, and any supported exterior mounts. A fitted module uses the same behavior as on a ship Creation, with the assembly as its host. Existing assemblies keep their type, item identity, ownership, world position, stock services, and Sui identity. The Mini Printer is the reference implementation. [Mini Printer fitting workflow](FRONTIER_CREATION_PRESETS.md#mini-printer-fittings)

## In-game deployment catalog

The 3712181 Build Menu offers 49 Smart Assemblies. Refuge, Field Refinery, Field Printer, Field Storage, and Network Node place a construction-site hologram when the selected point is within 80 km of a completed, anchored Network Node you own. Outside that zone, they place directly from the ship's 2,500 m build range, take the materials at placement, and start the activation timer. The first Network Node uses this direct path. [Deployment runtime](../server/src/services/frontier/deploymentRuntime.ts) · [Deployment service](../server/src/services/frontier/deploymentMgrService.ts)

The other 44 assemblies use construction sites at every valid placement location. The site's **Deposit** window shows the bill of materials. A fully funded site becomes the completed assembly and starts its activation timer. The four Field Assemblies use their authored site types. Network Node and the ten test assemblies share depot type `91713`, with the intended assembly and exact materials saved on each site. The 39 stock costs carry over. Each test assembly below requires **1 Defiled Crude Matter** (`89794`). [Build catalog](../server/src/services/frontier/smartAssemblyBuildCatalog3712181.ts) · [Windows client adapter](../tools/frontier-client/assembly_construction_3712181_adapter.py)

| Assembly | Exact type ID | Activation |
| --- | ---: | ---: |
| Hedgehog | `87033` | 5 s |
| Refuge, alternate hull | `87097` | 10 s |
| Sepulchre | `87568` | 5 s |
| Large Storage Unit | `88084` | 1,800 s |
| Small Crude Silo | `88095` | 240 s |
| Crude Silo | `88096` | 1,800 s |
| Large Crude Silo | `88097` | 3,600 s |
| Small Crude Lift | `88102` | 5 s |
| Crude Lift | `88103` | 5 s |
| Large Crude Lift | `88104` | 5 s |

Refresh the Windows stage with `PatchFrontierClientTrust.ps1 -Build 3712181 -StagedRoot <stage-root>` to pick up the hologram and Deposit-window adapter. The Build Menu reads the server's costs and building pack eligibility. Berth deployment is available with either setting of the ship-production opt-in. The exact-store integration covers direct placement and deposits for the radius-based assemblies and verifies that test assemblies still use sites. The test provisions Defiled Crude Matter. Its ordinary fresh-world source remains unverified. [Deployment integration](../server/tests/frontier3712181SmartAssemblyDeploymentCatalog.test.ts) · [Windows staging](../PatchFrontierClientTrust.ps1) · [Shipyard production](FRONTIER_3712181_SHIPYARD_PRODUCTION_PLAN.md#digital-chemistry-implementation)

## Buildable assembly roster

The Stillness 3712181 export and composed server data each contain 39 completed types with a nonempty, positive `smartDeployable.constructionCost`. All 39 are in Deployable category 22. The stock export marks 30 as published and nine as unpublished. It supplies authored site types for 38 of these assemblies. The 11 stock `creationTemplates` belong to ship types. Waves 1 through 5 enable fitting and mesh previews for the 30 published types. Wave 6 authors the remaining nine layouts for isolated fixtures. Reproduce the roster with `npm run frontier:catalogs-3712181`. Join `spaceComponentsByType._key` to `types._key`, retain the rows the deployment runtime uses to build its definition map, then read the exact graphic, publication flag, and site ID. Compare the result against the composed server seed. The audited export manifest SHA-256 is `e87df188c2127ce7a4668afb072ade1796c8625de5aaf5456920602e24e23de6`. [Deployment definitions](../server/src/services/frontier/deploymentRuntime.ts) · [3712181 static seed workflow](FRONTIER_BUILD_3712181_PORT_PLAN.md#implementation-sequence) · [Authored and player fitting layouts](../server/src/services/frontier/smartAssemblyLayouts.ts)

The last column specifies what to author or protect for each exact layout. Fit candidates and mount positions require geometry and behavior tests before release.

| Wave | Assembly | Completed type | Graphic | Placement | Layout work and first assembly-specific check |
| --- | --- | ---: | ---: | --- | --- |
| 1 | Mini Printer | 87119 | 28050 | Site 91700 | Map the indexed printer mesh and compare it with root part 0 and the 54 existing cells. Preserve existing Emergency Printer fits, its own recipes, and the separate extra host lane. |
| 2 | Printer | 88067 | 28049 | Site 91701 | Author a production bay for a qualified printer module and run both base and fitted jobs. |
| 2 | Heavy Printer | 87120 | 28048 | Site 91702 | Author its own production bay and reserve clear factory geometry. Test concurrent base and fitted work. |
| 2 | Refinery | 88063 | 28052 | Site 91703 | Author a processor bay and test the fitted refining path from inputs to collected output. |
| 2 | Heavy Refinery | 88064 | 28051 | Site 91704 | Author the bay on the heavy frame. Test refining and preserve the stock hull's damage and repair behavior. |
| 2 | Field Storage | 87566 | 27959 | Site 91756 in zone | Place a utility bay outside the hold's interaction area. Verify the existing portable hold and its inventory routing. |
| 2 | Relay | 90184 | 28941 | Site 91717 | Reserve a separate utility bay. Keep the hidden transaction hold within the existing Relay authority. |
| 3 | Mini Storage | 88082 | 27959 | Site 91713 | Author a utility bay separately from Field Storage despite the shared graphic. Preserve Smart Storage access and inventory. |
| 3 | Storage | 88083 | 28063 | Site 91714 | Fit within its own silo geometry. Check owner and delegated storage access with a fitted module. |
| 3 | Heavy Storage | 77917 | 26307 | Site 91715 | Fit on the heavy silo model. Verify existing storage capacity and authorized large transfers. |
| 3 | Refuge | 87160 | 28046 | Site 91751 in zone | Keep fitting cells clear of berthing and the existing service for fitting visiting ships. Verify both fitting workflows target the correct item. |
| 3 | Nest | 91871 | 29353 | Site 92166 | Author a service bay outside the Shell berthing envelope and verify Shell entry and exit. |
| 3 | Network Node | 88092 | 28034 | Site 91713 in zone | Place modules around the central structure while preserving the construction radius, fuel, energy and respawn behavior. |
| 4 | Mini Gate | 88086 | 28064 | Site 91711 | Keep mounts clear of the gate aperture. Verify link, jump, and operation after fitting. |
| 4 | Heavy Gate | 84955 | 26510 | Site 91712 | Map the heavy gate's aperture and clearances. Verify fitting restrictions while a gate link exists. |
| 4 | Mini Catapult | 95627 | 28064 | Site 95628 | Author a separate layout from Mini Gate and keep the launch corridor clear. Verify destination selection and launch. |
| 4 | Heavy Catapult | 95677 | 26510 | Site 95717 | Map the heavy launch corridor. Verify the heavy type's own destination and jump behavior. |
| 4 | Mini Turret | 92279 | 28243 | Site 92280 | Keep stock weapon sweep and sensor geometry clear. Start with a qualified passive module and verify stock ammunition and targeting. |
| 4 | Turret | 92401 | 28244 | Site 92406 | Author its own base and clearance. Verify stock tracking and firing while a fitted module is present. |
| 4 | Heavy Turret | 92404 | 28245 | Site 92407 | Reserve clearance around the heavy mount. Verify ammunition, stock damage, and any later exterior locator independently. |
| 5 | Monolith 1 | 88098 | 28058 | Site 91718 | Author a base or spine fitting volume on the actual model. Qualify a structural module and verify collision. |
| 5 | Monolith 2 | 88099 | 28059 | Site 91719 | Author its own spine and verify local orientation and collision against Monolith 1 as a control. |
| 5 | Wall 1 | 88100 | 28060 | Site 91720 | Author a narrow fitting volume inside the segment and verify adjacent placement and visual clearance. |
| 5 | Wall 2 | 88101 | 28061 | Site 91721 | Derive the volume from its own wall geometry. Verify the fit stays inside the segment at each legal rotation. |
| 5 | SEER I | 89775 | 28394 | Site 91726 | Author a model-specific utility volume. Verify a passive fit before evaluating any sensor locator. |
| 5 | SEER II | 89776 | 28395 | Site 91727 | Author the second model's own utility volume. Verify type-specific movement constraints and preset isolation. |
| 5 | HARBINGER I | 89777 | 28396 | Site 91724 | Author a utility volume with clear exterior geometry and qualify a passive fit. |
| 5 | HARBINGER II | 89778 | 28397 | Site 91725 | Author a separate utility volume and verify its legal orientations and bounds. |
| 5 | RAINMAKER I | 89780 | 28399 | Site 91722 | Author a utility volume from the first model and verify a passive module's effect on the assembly. |
| 5 | RAINMAKER II | 89779 | 28398 | Site 91723 | Verify the second model's own fitting volume, passive effect, and native entry point. |
| 6 | Field Refinery | 87161 | 28053 | Site 91752 in zone | Author a compact processor bay and validate the processing workflow after construction. |
| 6 | Field Printer | 87162 | 28050 | Site 91753 in zone | Author a separate portable frame from the Mini Printer. Audit the stock fitting service and verify no inherited Mini Printer lane bonus. |
| 6 | Assembler | 88068 | 28033 | Site 91708 | Author a utility volume and qualify a real fitted module independently of any future native production recipes. |
| 6 | Mini Berth | 88069 | 28056 | Site 91705 | Author a bay outside the small ship launch envelope. Verify the first supported launch workflow when available. |
| 6 | Berth | 88070 | 28055 | Site 91706 | Author independent clearance for its ship size tier and exercise the same fitted production boundary. |
| 6 | Heavy Berth | 88071 | 28054 | Site 91707 | Map the largest launch envelope and verify that the fit leaves it clear. |
| 6 | Shelter | 88093 | 28045 | Site 91709 | Keep its fitting volume clear of Smart Hangar and ship fitting interactions. |
| 6 | Heavy Shelter | 88094 | 28044 | Site 91710 | Author the heavy model's bay with its own hangar clearance and verify occupant restrictions. |
| 6 | Nursery | 91978 | 29354 | Site 92165 | Author a module volume on the Nursery frame and verify the native actions the build exposes. |

Wave 6 fitting is qualified in isolated fixtures. Its source publication flags and existing deployment build claims apply independently of fitting. Construction sites, packed items, ship construction recipes, non-buildable art props, and Launch Bay payloads such as Field Sentry (`96099`) are outside the roster. Use component and runtime evidence to identify the actual services of SEER, HARBINGER, and RAINMAKER. [Unpublished Berths and ship production](FRONTIER_UNPUBLISHED_SHIPS_AND_BERTHS_PLAN.md#berths-and-shipyards-in-the-catalog) · [Deployment build claims](../server/src/services/frontier/deploymentMgrService.ts) · [Assembly deployment and site realization](../server/src/services/frontier/deploymentRuntime.ts)

## Map the stock mesh to the Creation layout

Reuse the Reflex conversion's mesh extraction and grid derivation technique. The assembly fitting catalog binds the result to the exact completed assembly type and supplies it to the Creation-style editor. The assembly keeps its existing deployable class and world model. [Reflex mesh pilot](FRONTIER_LEGACY_SHIP_CREATION_CONVERSION_PLAN.md#reflex-pilot-status)

### Wave 1 Mini Printer

The indexed LOD0 mesh yields 28,047 interior cells using the original grid origin. Only two of the original 54 fitting cells fall inside that mesh at the old origin. The mapped fitting bay uses origin `[0, 18, 8]` in X, fore/aft, up order. The grid generator verifies every fitting cell and its full two-metre clearance against the mesh. This preserves root part 0, all 54 integer cell coordinates, valid rotations, and the existing preset fingerprint. The fitting editor uses the model mapping when available and loads the original grid if the mapping is unavailable. [Mapped grid](../server/src/services/frontier/data/miniPrinterMesh3712181.json) · [Assembly layout lookup](../server/src/services/frontier/smartAssemblyLayouts.ts)

Reproduce the mapping with the indexed Stillness installation and 64-bit Windows Python.

```powershell
npm run build:tools
python tools/frontier-static/extract-mini-printer-render-mesh-3712181.py 'clientbuilds/EF-3712181/EVE Frontier' |
  node tools/frontier-static/derive-mini-printer-creation-layout.mjs -
```

### Wave 2 production and utility assemblies

The same two-metre grid sampler verifies six fitting bays against the indexed stock LOD0 meshes. The sampler checks compact regions against the full render mesh, which keeps generation bounded for the heavy structures. The layouts remain scoped to the exact completed type and permit one fitted module each. [Wave 2 mesh mapping](../server/src/services/frontier/data/wave2AssemblyMeshes3712181.json)

| Assembly | Fitting cells | Compatible module |
| --- | ---: | --- |
| Printer | 392 | Printer (`97517`) |
| Heavy Printer | 392 | Printer (`97517`) or Heavy Printer (`190000002`) |
| Refinery | 252 | Refinery (`97518`) |
| Heavy Refinery | 252 | Refinery (`97518`) or Heavy Processor (`190000003`) |
| Field Storage | 64 | Emergency Printer (`95302`) |
| Relay | 18 | Emergency Printer (`95302`), initially rotated 90° about Z |

Each fitted facility runs the corresponding ship module's recipes with its own job state. Printer and Refinery base facilities keep their regular lanes. Field Storage uses its existing owner hold at flag `0` for fitted recipes, with a local power action for offline fitting. The Relay's hidden transaction hold stays reserved for its stock services. Its fitted recipes use eligible nearby cargo measured from the Relay.

The Heavy Printer and Heavy Processor are local Creation module types for 3712181. They use their standard counterparts' fitting footprints and each draws 0.5 MW while online on a ship, compared with 0.1 MW for the standard module. Their Digital Chemistry lists contain the 21 historical Heavy Printer and 23 historical Heavy Refinery recipes, respectively. [Module definitions](../server/src/services/frontier/data/heavyCreationModules3712181.json) · [Fitting workflow](FRONTIER_CREATION_PRESETS.md#printer-refinery-field-storage-and-relay-fittings)

```powershell
npm run build:tools
$meshFile = '_local/wave2-assembly-render-meshes-3712181.json'
python tools/frontier-static/extract-wave2-assembly-render-meshes-3712181.py 'clientbuilds/EF-3712181/EVE Frontier' > $meshFile
node tools/frontier-static/derive-wave2-assembly-layouts.mjs $meshFile
```

### Wave 3 storage, hangar, and Network Node assemblies

The same stock-mesh sampler verifies each two-metre cell in six fitting bays. All six accept one Emergency Printer. The Mini Storage shares a mesh with Field Storage and has its own bay origin and preset compatibility. Refuge's bay sits in the lateral hull clear of the central berthing approach. Nest and Network Node use off-center bays inside their respective hulls. [Wave 3 mesh mapping](../server/src/services/frontier/data/wave3AssemblyMeshes3712181.json)

| Assembly | Fitting cells |
| --- | ---: |
| Mini Storage | 64 |
| Storage | 150 |
| Heavy Storage | 150 |
| Refuge | 80 |
| Nest | 80 |
| Network Node | 150 |

Each Smart Storage Unit uses its owner's existing storage partition for fitted recipes, even when that partition is empty. Ingredient and output transfers use the stock storage capacity, access checks, and synchronization. Refuge, Nest, and Network Node use eligible external cargo measured from the assembly. Their berthing, visiting-ship fitting, fuel and build services keep their own controls. Refuge uses local owner power controls for fitting, with an occupancy check before taking the assembly offline.

```powershell
npm run build:tools
$meshFile = '_local/wave3-assembly-render-meshes-3712181.json'
python tools/frontier-static/extract-wave3-assembly-render-meshes-3712181.py 'clientbuilds/EF-3712181/EVE Frontier' > $meshFile
node tools/frontier-static/derive-wave3-assembly-layouts.mjs $meshFile
```

### Wave 4 Gate, Catapult, and Turret assemblies

The two-metre grid sampler checks seven fitting bays against the stock LOD0 render meshes. Gate and Catapult tiers share stock models, with bays on opposite sides of the lateral structures and clear of the jump and launch axes. The turret tiers place their bays inside the fixed structure, clear of the stock turret mount locators. Each exact assembly type has its own layout and preset compatibility. [Wave 4 mesh mapping](../server/src/services/frontier/data/wave4AssemblyMeshes3712181.json)

| Assembly | Fitting cells |
| --- | ---: |
| Mini Gate | 200 |
| Heavy Gate | 200 |
| Mini Catapult | 200 |
| Heavy Catapult | 200 |
| Mini Turret | 54 |
| Turret | 112 |
| Heavy Turret | 112 |

Each bay accepts one Structural Brace (`95759`). It applies the stock Creation module's passive hull modifier, which adds 375 hull HP with the 3712181 data. The bonus follows the committed fit, and the assembly keeps its existing damage fraction. Fitting and preset application require the assembly to be offline and anchored. The existing Gate link and jump controls, Catapult destination and launch controls, and Turret ammunition and targeting rules continue to govern stock operation. [Assembly fitting runtime](../server/src/services/frontier/smartAssemblyFittingRuntime.ts) · [Creation hull modifiers](../server/src/services/frontier/creationRuntime.ts)

```powershell
npm run build:tools
$meshFile = '_local/wave4-assembly-render-meshes-3712181.json'
python tools/frontier-static/extract-wave4-assembly-render-meshes-3712181.py 'clientbuilds/EF-3712181/EVE Frontier' > $meshFile
node tools/frontier-static/derive-wave4-assembly-layouts.mjs $meshFile
```

### Wave 5 Monolith, Wall, SEER, HARBINGER, and RAINMAKER assemblies

All ten assemblies have individual two-metre fitting bays derived from their own stock LOD0 meshes. Each layout fits one passive Structural Brace (`95759`) and has its own preset compatibility. The brace adds 375 hull HP using the stock Creation modifier and preserves the assembly's damage fraction. Stock collision and deployment clearance use the original assembly models and footprints. [Wave 5 mesh mapping](../server/src/services/frontier/data/wave5AssemblyMeshes3712181.json)

| Assembly | Fitting cells |
| --- | ---: |
| Monolith 1 | 175 |
| Monolith 2 | 175 |
| Wall 1 | 84 |
| Wall 2 | 84 |
| SEER I | 175 |
| SEER II | 175 |
| HARBINGER I | 112 |
| HARBINGER II | 175 |
| RAINMAKER I | 175 |
| RAINMAKER II | 54 |

The Monolith bays sit in the bases, and the Wall bays sit inside their center sections. SEER I uses an off-axis support so its central aperture stays clear. Each bay has room to move the brace within the stock structure.

All ten are published Miscellaneous assemblies. Their stock component records provide activation, base signature, and the deployment and recovery lifecycle. Monoliths and Walls use a 48-minute activation timer. SEER, HARBINGER, and RAINMAKER use a 192-minute activation timer. The owner opens the fitting editor from the in-space menu after activation. The editor uses the existing local power actions to take the anchored assembly offline for editing and restore it online. Construction, activation, and local fitting proceed through the existing server lifecycle for assemblies configured with `createOnChain: 0`. [Fitting controls](FRONTIER_CREATION_PRESETS.md#monolith-wall-seer-harbinger-and-rainmaker-fittings) · [Deployment runtime](../server/src/services/frontier/deploymentRuntime.ts)

```powershell
npm run build:tools
$meshFile = '_local/wave5-assembly-render-meshes-3712181.json'
python tools/frontier-static/extract-wave5-assembly-render-meshes-3712181.py 'clientbuilds/EF-3712181/EVE Frontier' > $meshFile
node tools/frontier-static/derive-wave5-assembly-layouts.mjs $meshFile
```

### Wave 6 unpublished assemblies

The shared two-metre grid sampler maps all nine layouts to their indexed 3712181 LOD0 meshes. Field Refinery fits an Emergency Processor (`95486`), and Field Printer fits an Emergency Printer (`95302`). Field Printer uses a separate bay and preset fingerprint from Mini Printer. Its fitted printer runs its own module recipes. The extra host lane belongs to the Mini Printer. Assembler, Mini Berth, Berth, Heavy Berth, Shelter, Heavy Shelter, and Nursery each fit one passive Structural Brace (`95759`) in the fixture. [Wave 6 mesh mapping](../server/src/services/frontier/data/wave6AssemblyMeshes3712181.json)

| Assembly | Fitting cells |
| --- | ---: |
| Field Refinery | 125 |
| Field Printer | 80 |
| Assembler | 54 |
| Mini Berth | 54 |
| Berth | 112 |
| Heavy Berth | 54 |
| Shelter | 54 |
| Heavy Shelter | 112 |
| Nursery | 175 |

The Berth bays use side structures away from their launch approaches. The Shelter bays use solid sections outside the berthing approaches. Existing shipyard production uses its own opt-in. The Field facilities retain their built-in recipes, Assembler keeps its production catalog, Shelters retain visiting-ship fitting and cargo access, and Nursery retains its Shell recipes. [Local production audit](FRONTIER_3712181_SMART_ASSEMBLY_PRODUCTION_AUDIT.md) · [Unpublished Berth policy](FRONTIER_UNPUBLISHED_SHIPS_AND_BERTHS_PLAN.md#berths-and-shipyards-in-the-catalog)

The authored catalog supplies these layouts to isolated tests. The player fitting lookup and Windows fitting entry points continue to expose the 30 published layouts. The 49-entry deployment catalog and its existing claims rules apply independently. [Server fitting lookup](../server/src/services/frontier/smartAssemblyLayouts.ts) · [Wave 6 integration fixture](../server/tests/frontierSmartAssemblyFittingWave6.test.ts)

```powershell
npm run build:tools
$meshFile = '_local/wave6-assembly-render-meshes-3712181.json'
python tools/frontier-static/extract-wave6-assembly-render-meshes-3712181.py 'clientbuilds/EF-3712181/EVE Frontier' > $meshFile
node tools/frontier-static/derive-wave6-assembly-layouts.mjs $meshFile
```

### Mapping process for each assembly type

1. **Resolve the completed type to its indexed assets.** Follow `assemblyTypeID → types.graphicID → graphics` and resolve the stock render model through its Space Object Factory fields or direct resource reference. Pin each input to the 3712181 resource index and record the logical resource path, hash, model transforms, and the separate collision ID. For the Mini Printer pilot, type `87119` resolves to graphic `28050` and the indexed `dep_printer_s_01v01.cmf` model. Generalize the Reflex extractor to verify each asset's geometry streams and decoder version before reading model-space triangles. Use the highest-detail stock mesh and apply any component transforms. Run extraction offline and emit only the fitting data needed by the runtime and Windows stage. [Reflex extractor](../tools/frontier-static/extract-reflex-render-mesh-3712181.py) · [Target catalog exporter](../tools/frontier-static/export_frontier_catalogs_3693609.py)
2. **Derive the two-metre fitting cells.** Feed the decoded triangles and an explicit origin into the shared Creation grid generator. It requires inside votes from at least two axes and excludes cells intersected by a mesh triangle. In the native X, fore/aft, up grid, cell `(x, y, z)` at origin `(ox, oy, oz)` has model-space lower corner `(ox + 2x, oz + 2z, oy + 2y)`. Check scale, axes, and origin against the native preview. Inspect open, thin or multipart models individually. Where the mesh yields no reliable enclosed volume, author a bounded fitting volume tied to the stock geometry and review it in the editor. [Creation grid generator](../tools/frontier-static/derive-creation-interior.mts)
3. **Reserve space for the assembly's existing uses.** Exclude stock interaction and movement clearances from the candidate cells and mount locations. Check hangar approaches, gate apertures, catapult launch corridors, turret sweep, and animated components on the types that have them. Bind exterior mounts to reviewed model-local locators with the correct position, rotation and hardpoint type. Treat those locators as fitting metadata. The stock collision mesh, placement footprint, interaction anchors, and animation and effect locators remain authoritative. [Layout validator](../server/src/services/frontier/creationLayoutValidation.ts) · [Deployment and footprint authority](../server/src/services/frontier/deploymentRuntime.ts) · [Assembly publication](../server/src/services/frontier/structurePublicationRuntime.ts)
4. **Publish one binding per completed type.** Record stable part IDs, model references, local transforms, cell origins, allowed cells, excluded volumes, module limits and locators in a versioned assembly layout. Share verified source geometry across identical graphic variants when appropriate. The catalog's 39 completed types resolve to 35 graphics, including shared meshes for Mini Printer and Field Printer, Field Storage and Mini Storage, and each Gate and Catapult size pair. Each type retains its own layout, clearances and preset compatibility. Feed the same layout revision and asset receipt to the server validator and the fitting client's layout snapshot. If the 3D loader needs a wrapper, scope it to the preview. [Assembly layout lookup](../server/src/services/frontier/smartAssemblyLayouts.ts) · [Native assembly editor](../tools/frontier-client/smart_assembly_fitting_3712181_adapter.py)
5. **Qualify the Mini Printer mapping before authoring the rest.** Overlay the generated cells with the current draft and review the existing Emergency Printer placements. Keep their part IDs and coordinates when the mapping agrees. If the new cells invalidate a saved fit or preset, retain compatible read and recovery paths and hold the new revision until the intended migration is validated. Separate visual asset receipts from fitting compatibility so a visual-only update can preserve existing fits and presets. [Current Mini Printer layout](../server/src/services/frontier/data/smartAssemblyLayouts3712181.json) · [Assembly presets](../server/src/services/frontier/smartAssemblyPresetRuntime.ts)

## Layouts and module compatibility

1. **Start with one useful fit per type.** Keep existing frames empty on arrival. Prove Emergency Printer (`95302`) on the Mini Printer, then qualify stock Printer (`97517`), Refinery (`97518`), and Emergency Processor (`95486`) on appropriate industry types against the 3712181 ship handlers. For utility and barrier frames, try the existing Structural Brace variants (`95759`, `95764`, `95765`) against real cells and the shared hull effects. Confirm acquisition, effect, power requirements, and removal for every selected module. Check all allowed orientations against the mapped layout and record an example legal placement per module family. If a type has no compatible existing module, settle its layout or module design before enabling the editor. Add exterior locators, extra production capacity, more than one physical module, or new host capabilities only after their own tests pass. [Creation module registry](../server/src/services/frontier/creationAbilityRuntime.ts) · [Ability handlers](../server/src/services/frontier/creationDigitalChemistryAbilities.ts)
2. **Share the behavior and adapt the host.** Resolve the assembly and fitted singleton explicitly for activation, power, effect publication, and persistence. Use the same module IDs, formulas, recipe catalogs and result handling as ship Creations. Keep stock service power, native inventories, base jobs, and defensive policies under their existing authorities. Verify the host has the attributes and runtime needed for each effect before advertising it. The Mini Printer bonus lane is a host-specific rule with a paid-job dependency on the lending module. Adding a printer to another type requires an explicit decision about any bonus to the base facility. [Assembly fitting runtime](../server/src/services/frontier/smartAssemblyFittingRuntime.ts) · [Digital Chemistry runtime](../server/src/services/frontier/digitalChemistry3712181Runtime.ts)

The retail 3712181 built-in Digital Chemistry facilities are Mini Printer, Printer, Heavy Printer, Refinery, and Heavy Refinery. Retail fitted Chemistry uses four module recipe catalogs. The local catalog also supports Heavy Printer and Heavy Processor fittings. The local Field Printer and Field Refinery expose their historical and Emergency module recipes as built-in production, separate from the assembly fitting layout. [Retail recipe catalog](../server/src/services/frontier/data/chemistry3712181.json) · [Local production audit](FRONTIER_3712181_SMART_ASSEMBLY_PRODUCTION_AUDIT.md)

## Runtime, inventory, and presets

The [fitted relocation follow-on](FRONTIER_SMART_ASSEMBLY_RELOCATION.md#follow-on-plan-for-relocating-fitted-assemblies) covers moving a fitted assembly to a new anchor, including collision movement, fitted propulsion, stale drafts, shared custody, and service restoration.

The [Smart Network resource-sharing plan](FRONTIER_SMART_NETWORK_CREATION_RESOURCES_PLAN.md) covers fitting Power Grid and CPU providers on the Network Node, previewing resource imports in **Fit Modules**, and accounting for onboard equipment across bound assemblies.

The proposed **Link to Network** action on a fitted module opens the same owner-approved binding workflow as **Network topology**. [Network Node linking plan](FRONTIER_SMART_ASSEMBLY_NETWORK_NODE_LINKING_PLAN.md#linking-through-creation-modules)

- Extend the Mini Printer's assembly-targeted Creation RPCs and atomic fit, move, remove and module power operations. Resolve the exact enabled layout and an owned completed assembly in the correct scene and interaction range. Edits and preset application require an offline, anchored, transition-free host. Validate the draft revision, applicable anchoring revision, real fitted children, cargo ownership, and capacity again under the assembly state queue. Commit transforms and physical fitted singletons together with flag `183`. Validate occupancy, mount type, and post-commit state before writing. Multiple copies from one stack must reserve the full quantity and create one singleton per placement in the same transaction. [Assembly fitting runtime](../server/src/services/frontier/smartAssemblyFittingRuntime.ts) · [Creation service](../server/src/services/frontier/creationService.ts)
- Use the assembly's authorized onboard cargo for fitted recipes when it has a cargo hold or owner storage partition, even when empty. With no onboard cargo, use eligible ship cargo, storage, or containers within 2,500 m of the assembly. Field Storage uses the portable inventory runtime and flag `0`, and Smart Storage Units use their owner partition at flag `66`. Relay's hidden hold, Smart Hangar, fuel, and ammunition retain their dedicated uses. Check take and add permissions, hidden status, capacity, and range at both discovery and execution. If multiple assemblies participate in a transfer, refresh them together and commit through the authorized inventory path. [Assembly chemistry inventory access](../server/src/services/frontier/digitalChemistry3712181Access.ts) · [Field Storage inventory](../server/src/services/frontier/fieldStorageInventoryRuntime.ts) · [Smart Storage Unit runtime](../server/src/services/frontier/smartStorageUnitRuntime.ts)
- Give each layout an independent compatibility fingerprint derived from its part, module and locator contracts. Carry forward existing Mini Printer fits and presets by recognizing the shipped whole-catalog fingerprint and revalidating their composition under the unchanged layout. Existing completed assemblies with no fitting state or reserved fitted children start empty at revision zero. Surface malformed or incompatible saved fits for repair while preserving inventory and stock service. Keep player presets owner- and exact-type-scoped. Save only composition, allow preview on another owned instance of the same type, and use the same transaction for application. Extend canonical composition and validation for typed hardpoints before enabling them. Preview tokens bind target, owner, fitting and anchoring revisions, layout, available cargo and preset revision. [Assembly presets](../server/src/services/frontier/smartAssemblyPresetRuntime.ts) · [Creation preset store](../server/src/services/frontier/creationPresetStore.ts)
- Keep fitting data on the realized assembly. Test construction completion, offline and online transitions, restart, destruction and dismantling, including fitted-module cargo and active or uncollected jobs. Retain existing Sui synchronization and chain authority for the 25 chain-backed definitions, and local lifecycle authority for the other 14. Preserve the fitting and its local transforms through the separately implemented relocation lifecycle and reject fitting edits while unanchored. Construction templates continue to govern placement. A future base loadout with fitted composition should apply after realization through the fitting authority and acquire real modules. [Deployment lifecycle](../server/src/services/frontier/deploymentRuntime.ts) · [Sui synchronization](../server/src/services/frontier/suiAssemblySync.ts) · [Relocation state](../server/src/services/frontier/smartAssemblyRelocationState.ts) · [Construction templates](FRONTIER_SMART_ASSEMBLY_CONSTRUCTION_TEMPLATES.md)

## Native editor and rollout

1. Replace the Mini Printer type check and fixed root grid with a server-advertised fitting capability and layout snapshot. Open **Fit Modules** from the stock assembly header where available and from a separately authorized owner context action for assemblies without that panel entry. Verify the latter with a portable storage, a hangar other than Nest, and a miscellaneous assembly. Keep one editor with draft, apply, discard and scoped presets. Show the actual part, occupied cells, allowed rotations, module state and fit diagnostics. Add the Creation-style 3D view and exterior locator interactions for layouts whose assets and hardpoint contracts are verified. Keep the cell view usable while a model is unavailable. [Native assembly fitting adapter](../tools/frontier-client/smart_assembly_fitting_3712181_adapter.py) · [3712181 archive patcher](../tools/frontier-client/patch_3712181_smart_assembly_fitting.py)
2. Bind each editor, notification, inventory query, and module page to the selected assembly and, where relevant, its fitted module. Test switching between two assemblies, reopening the window, reconnecting, and opening the ship Creation editor during assembly work. Preserve the active ship and existing assembly pages for industry, storage, gates, turrets, berthing and dApp access. If the context action uses `MenuSvc.CelestialMenu`, compose it with the relocation wrapper in the existing archive member and test both actions in the same menu. Patch the build-pinned archive, test upgrade and idempotence, and verify the exact changed members. [Relocation patcher](../tools/frontier-client/patch_3712181_smart_assembly_relocation.py) · [Windows patch dispatch](../tools/frontier-client/frontier_windows_client.py) · [Archive verifier](../tools/frontier-client/verify_3693609_stage.py)
3. Add the shared catalog and native entry points using Wave 1 as the compatibility baseline. Enable subsequent types under the 3712181 profile only after their layout, at least one working fit, and stock service checks pass. Keep authored, fixture-tested, and player-enabled status distinct. Wave 6 can be authored and verified in fixtures while its player availability remains separate. Lower waves establish the shared paths, and individual types can stay disabled if their model or runtime remains unverified.

## Preserve existing assembly functions

Resolve and load the mapping through the assembly fitting capability. The stock assembly window and context menu open independently and supply their normal actions and permissions. Load the 3D preview inside the fitting editor. If the render asset fails to load, keep the editor's cell view usable with a valid layout. If the layout is missing, invalid, or incompatible with the client, suspend new fitting edits and preset application for that type. Keep the last compatible server layout available for installed module behavior, paid job settlement and output collection, and fitted-item recovery. Per-type fitting availability is independent of deployment, operation, and Sui synchronization. [Assembly layout lookup](../server/src/services/frontier/smartAssemblyLayouts.ts) · [Assembly fitting runtime](../server/src/services/frontier/smartAssemblyFittingRuntime.ts) · [Native assembly editor](../tools/frontier-client/smart_assembly_fitting_3712181_adapter.py)

Compare the stock model, animation and effects, targeting and access, collision and placement, and every native service for the type with the mapping absent, enabled, rejected, and disabled after fitting. Test the maximum legal fit at representative assembly rotations. Exercise construction and power transitions, existing production and withdrawals, storage and cargo, visiting-ship fitting and berthing, gate and catapult operation, turret targeting, and Network Node energy and build services where each applies. Include a live stock operation during preview failure, such as an in-progress production job or an occupied hangar. Any regression holds the fitting rollout for that type. [Deployment lifecycle](../server/src/services/frontier/deploymentRuntime.ts) · [Assembly access](../server/src/services/frontier/assemblyAccessRuntime.ts)

## Release checks

| Check | Required evidence |
| --- | --- |
| Roster and layout | One independently fingerprinted layout for each completed type. Verify reproducible extraction from the pinned asset, the native model to grid transform, cell and locator visualization, reserved clearances, legal rotations, and rejected boundary positions. Include a pair sharing a graphic with distinct layout identities. |
| Fitting and presets | Native fit, move, remove and power actions, matching server state, same-type preset transfer, cross-type refusal, draft conflicts, stacked items, full cargo, failed atomic edits, and surviving Mini Printer presets after adding other types. |
| Module and cargo parity | Compare the first module on each type with the same module on a ship Creation. Verify base service and fitted effects with power on and off. Test an empty onboard bay, a full bay, fallback when no bay exists, and both sides of the assembly-centered distance boundary. |
| Lifecycle and permissions | Owner and other pilot, wrong scene, out of range, incomplete, offline, online, pending, broken, unanchored, restart and dismantle. Exercise direct deployment and site completion. Include a chain-backed and local assembly, stale Sui state, and simultaneous inventory and lifecycle operations. |
| Stock behavior and rollback | Native gameplay smoke per enabled type, including a menu-only target. Verify exact archive receipts. Simulate a preview asset failure, a missing or mismatched mapping, and a disabled fitting rollout. Confirm stock actions and in-flight work continue and that existing fits retain their recovery path. |

Use the isolated server runner against the 3712181 seed, extending the current assembly layout, fitting, preset, dismantle, and fitted chemistry suites. Run native adapter and archive tests before a live Windows smoke with the same catalog version. Record proof per type next to its layout and enable flag. [Layout tests](../server/tests/frontierSmartAssemblyLayouts3712181.test.ts) · [Fitting tests](../server/tests/frontierSmartAssemblyFitting.test.ts) · [Preset tests](../server/tests/frontierSmartAssemblyPresets.test.ts) · [Fitted chemistry tests](../server/tests/frontierDigitalChemistry3712181AssemblyFitting.test.ts) · [Native tests](../tools/frontier-client/test/test_3712181_smart_assembly_fitting.py)
