# Build 3693609 Reiver flight, inventory and fitting validation

Recorded 2026-11-12 against the isolated 3551616-for-3693609 runtime and staged
3693609 Windows client. This follows the accepted native Reiver construction,
restoration and boarding in the [native validation record](FRONTIER_3693609_NATIVE_VALIDATION.md).

Result: the user confirmed ordinary native acceleration/stopping, the 216 m³
cargo-capacity display and Weapon Receiver OFF→ON. Strafing remains disabled.
Warp, full structural INSTALL and native partial-stack moves retain the
separate acceptance boundaries below.

## Starting state

Test Pilot 140000001 is aboard Reiver 9988400000616 in system 30000004. Reivers
9988400000648 and 9988400000744 remain owned and unboarded. Each hull retains
23 authored module items. The abandoned capsule 9988400000001 and its cargo
remain separate inventory.

The live SQLite store was backed up through a read-only connection before this
milestone to runtime `evidence/pre-flight-inventory-fitting-3693609.sqlite`,
SHA-256 `49bc8f99962b4cf59b4af6c85872f69af229bab5a2a9c2875b03d45f53ea769b`.
The backup passes SQLite integrity check. It is evidence and a recovery point;
it is not a replacement for the running store.

A fresh read-only stage check passes with `strafeInputDisabled: true`, XMPP
port 28605, archive SHA-256
`32ba1c7df0130260695a16d8a7af512a545a2bbcfe89d5d80b6c46de819bc325` and manifest
SHA-256 `83df7da6fd3922aa8c8648f1ab086a92b962a0d6f3ce6c2dbd1cc9e5ae165dc7`.
The archive and manifest are unchanged from the accepted boarding stage.
Strafing remains disabled at the staged local-input and server command paths.

## Initial native checks and blockers

The user opened cargo and the fitting/ship-configuration window on the boarded
Reiver and confirmed: "Both open and look correct." Native fitting opens
Creation management (POWER_FUEL/INSTALL), so ordinary slot-fitting acceptance
cannot be inferred from this window alone.

Basic flight/stop, reversible cargo operations and fitting mutations were
checked separately. Opening the windows did not establish those paths.
No hull, module, cargo or capacity replacement is used to bypass a failed check.

The user's initial flight attempt is blocked: throttle input reaches the server
but the native HUD remains at zero velocity. The supplied configuration frame
shows maximum velocity zero, ship fuel impulse zero and capacitor zero despite
roughly 992 units of loaded fuel, with the engine and six external thrusters
listed as an online propulsion engine with six exterior connections. That
frame does not display each external thruster's own online flag. Source
inspection identifies newer ship fuel attributes 6493–6496;
fuel items still use attributes 5607/6123/6124/6311. The exported D1 Fuel 88335
row contains impulse 17, thermal inefficiency 4, containment burden 3 and
volatility 0.6. The raw fuel catalog is present; the ship projection and new
propulsion formulas require target-specific handling.

The frame's fuel-source warning refers to an unselected refueling source; it
does not prove the already loaded tank is empty. No extra fuel is granted.
Unmodified user frames are saved locally as
`_local/frontier-evidence/3693609-native/attempt-8-reiver-throttle-zero-speed.png`
(SHA-256 `4b4bd78b7b8d974b7dff65ec79c293acb6b19ae57365cda6b403898377d6a941`)
and `attempt-8-reiver-zero-propulsion-stats.png`
(SHA-256 `b57272d07c0d19786845282e278263b42043c9ad460815bd7a6f9ac1750fc13c`).

Isolated inventory checks also reproduce a zero generic cargo-capacity response
while the existing Creation capacity calculation derives 216 cubic meters from
the six authored cargo containers. Reversible inventory operations await that
capacity integration. Native fitting edits additionally require the new
three-dimensional occupancy schema and `type_id` part references; window
opening alone does not establish a valid edit/commit path.

The staged client and runtime were stopped through their owned shutdown paths
before applying changes. A second backup, taken after the shutdown flush,
is `evidence/pre-flight-fix-flushed-3693609.sqlite`, SHA-256
`30515b796b90b5a14870ce04234a3e536ea1d090e3f1f5328eb53230ef3faf52`.
Unlike the earlier database snapshot, this captures the user's recent fuel
loads and online toggles: D1 fuel charge 1964.6981081126144, two capacitors
online, and no remaining loose cargo fuel after the second load. Six exterior
thrusters are still individually marked offline; their native relationship to
the online propulsion engine is being verified before interpreting their
effective thrust. The earlier snapshot is retained as historical evidence and
is not used to overwrite this newer state.

The [native flight oracle](client-builds/E6C7mc-Stillness-3693609/creation-fuel-flight-oracle.json)
executes three pinned pure functions from the unmodified target with recording
stubs. It establishes the new velocity-cap operations and the distinct fuel
item/ship attributes without importing the client or native engine. Six
online authored thrusters plus the online R10 produce 1.8 billion effective
thrust and a 360 m/s cap before other modifiers. This is an all-online fixture,
not proof that the saved offline exterior modules already contribute thrust.

The [inventory drag contract](client-builds/E6C7mc-Stillness-3693609/inventory-partial-move-source-evidence.json)
records the full cargo-window Shift-drag quantity path through native
`Add(itemID, sourceLocationID, qty=..., flag=...)`. The explicit `SplitStack`
menu is a separate station-only operation. Dropping onto the Frontier HUD
inventory background can jettison cargo, so those surfaces are not treated as
equivalent manual test targets. No native partial-stack mutation has yet been
accepted in this milestone.

## Inventory and fitting implementation checks

The inventory capacity path now derives the active owned Creation's capacity
from genuine owned module items in that hull's Creation fitting flag. Stale
references to modules elsewhere do not contribute capacity. Exact369 private
inventory access also rejects another selected character's active Creation
before a read, move or merge can mutate it. Existing unpiloted-loot behavior
and historical profiles retain their previous paths.

Four actual-catalog checks pass with no skips, covering the authored 216 m³
capacity, same-hold partial `Add` and `StackAll`, overflow/foreign-owner
rejection without mutation, and a real Weapon Receiver offline/online ability
round trip. A deliberately overfull disposable fuel stack remains intact;
capacity is neither enlarged nor cargo truncated. All four target templates
pass the new `type_id`/XYZ occupancy validator with their full 23/25/28/28
module sets. Out-of-bounds placements, overlap, missing parts and unsupported
rotations reject; historical planar validation remains separate.

The [native inventory/fitting contract](client-builds/E6C7mc-Stillness-3693609/creation-inventory-fitting-evidence.json)
confirms the receiver toggle uses `creation.activate_ability` independently of
whole-layout commits. Full structural INSTALL edits still require separate
native temporary-item-ID/source-item-ID mapping work and are not accepted by
this check.

## Propulsion and dependent exterior modules

The [exterior online contract](client-builds/E6C7mc-Stillness-3693609/creation-exterior-online-evidence.json)
proves attached exteriors cannot be independently toggled in management, the
native QA attachment path skips an exterior online RPC, and effective online
state requires both child and provider. Our seed left every thruster offline.
A narrowly scoped dependent-exterior repair is implemented for genuine
owned attached children with valid providers, retaining the provider's chosen
online state. This repair policy is inferred from the packaged client
contract; the retail server's internal persistence/cascade policy is absent
from the supplied client. It does not justify enabling every module.

The actual-catalog flight check repairs the six inaccessible attachments and
verifies engine OFF→ON→OFF→ON produces caps 0→360→0→360 m/s. Invalid roles,
foreign items, duplicate provider slots and ambiguous placements are excluded.
Direct exterior toggles reject explicitly. Global power-off removes effective
thrust while preserving the provider's stored choice.

Native child effect hydration remains effective rather than merely enabled:
the target dogma model enumerates effect-16 items without its own parent graph.
Provider/global power changes now send each affected child's online attribute
and effect-16 transition in the same existing `OnMultiEvent`. A regression
hydrates the actual ship inventory once, then replays only emitted events
through engine and global toggles. Passive cargo containers and fuel bays
receive no fabricated online-effect events.

The real service/scene test consumes 100 units of disposable D1 cargo into the
tank, publishes ship fuel properties, and recharges 24 GJ over ten simulated
seconds while consuming fuel. Adding capacitor capacity preserves absolute
energy instead of minting charge. Actual normal movement RPCs accelerate at
half throttle above 100 and no more than 180 m/s, change position, then stop
below 0.01 m/s; strafe remains zero. These are isolated server checks, pending
native flight acceptance.

Reconstruction from the newer flushed backup uses the user's existing fuel
queue unchanged and produces 360 m/s, capacitor capacity 200 GJ and recharge
2.4 GJ/s. No hypothetical fuel grant is needed for that reconstruction.

## Final checks and native retry

Repository build and all four type-check projects pass. The final combined
suite passes 28 tests with no failures or skips, including flight, inventory,
layout validation, strafing disable, login bootstrap, boarding, handoff and
unboarded-hull restoration. The
[combined validation receipt](client-builds/E6C7mc-Stillness-3693609/flight-inventory-fitting-validation.json)
pins source hashes, the test-log fingerprint, stage identities and test scope.
The [inventory report](client-builds/E6C7mc-Stillness-3693609/inventory-fitting-isolated-validation.json),
[layout report](client-builds/E6C7mc-Stillness-3693609/layout-3d-isolated-validation.json)
and [saved-state reconstruction](client-builds/E6C7mc-Stillness-3693609/flight-saved-state-reconstruction.json)
carry the detailed isolated outcomes.

The isolated runtime and staged Windows client are reopened for attempt 9.
Launch verification still reports the same archive/manifest identities,
`strafeInputDisabled: true`, and valid existing stage checks. On 2026-11-12 the
user confirmed both manual checks: "Accelerates and stops normally" and
"Receiver toggle works; cargo is 216 m³." This accepts ordinary native flight
and stopping, Weapon Receiver OFF→ON and the authored cargo-capacity display.
The earlier successful cargo/configuration window opening is retained as its
own acceptance. The isolated receipt retains its original pending-native
status because it predates the user's later report.

The [native observation](client-builds/E6C7mc-Stillness-3693609/native-flight-inventory-fitting-observation.json)
records the runtime's 360 m/s ego envelope, throttle/Stop requests and accepted
Receiver offline/online RPCs. Its captured native prefix has no matching
parser, strafe-arity, ego-camera, TLS or zero-capacity exceptions. The 216 m³
display is attributed to the user's confirmation and isolated capacity test;
the captured log does not contain a numeric `GetCapacity` response.
Read-only inventory inspection retains all three hulls with their original
23 module IDs and owners, plus the capsule's four exact cargo rows. Live fuel
and online-state persistence may lag the active cache until a flush, so that
read is not presented as a fresh in-memory actor snapshot. The running client
and runtime remain available for the user.

## Remaining acceptance boundaries

Live warp is deferred. Its fuel/capacitor gates and planet-radius arrival
clearance exist, but the runtime still falls back to a generic 3 AU/s speed
when movement metadata is absent. Exact369 warp attribute projection requires
its own mapping and native check. Ordinary flight acceptance must not be
reported as warp, gate or station-transition acceptance.

Native partial-stack moves remain distinct from the isolated inventory
mutation tests. The current Reiver's loose cargo is empty after the user's
two fuel loads. No materials are granted or moved out of the capsule simply
to populate a test window. Full structural INSTALL remains open as described
above.
