# Build 3693609 native Windows validation

Recorded 2026-11-12. The candidate combines the staged 3693609 executable and
catalogs with the explicitly named `3551616-fsd-for-3693609-v1` geography. See
the [catalog/world record](FRONTIER_3693609_WORLD.md) for immutable input hashes
and the [Windows staging record](FRONTIER_3693609_STAGING.md) for source isolation.

## Login and first rendered scene

Native attempt 3 reached character selection after a human entered the local
test credentials. Selecting Test Pilot entered system 30000004, UR7-5FN. The
client rendered the ship, HUD and starfield; an earlier live frame also showed
the nearby planetary sphere. The saved frame has the planet outside the camera
view. Its identification as imported planet 42000001, UR7-5FN P1, is a correlation
of the prepared actor pose, native `_PlanetWrapper` telemetry and donor object
inventory; the GUI planet name was not confirmed in this attempt.

The [native render receipt](client-builds/E6C7mc-Stillness-3693609/native-render-validation-receipt.json)
pins the source/native/world/seed identities, observed session and captured log
prefixes. The [saved ship/HUD frame](../_local/frontier-evidence/3693609-native/rendered-ship-hud.png)
is local evidence. No native Destiny stream parsing errors occurred in this
attempt. This is acceptance of that scene, not of all world objects or gameplay.

Attempt 5 subsequently exposed a login bootstrap race. Native
`Michelle.AddBallpark` calls `GetFormations` during initialization before it
assigns its native ballpark. The server's immediate GetFormations path sent
initial Destiny updates inside that call; the native client discards updates
while the ballpark is absent. No stream-parser exception is emitted, but the
ego ball never appears. Its later build-camera `None.id` exception is secondary.
The safe target readiness signal is the scalar current-system ballpark moniker
bind with no nested call, issued after the native ballpark assignment. This
ordering is separate from ship construction and strafe input handling.
The exact369 server now treats pre-bind GetFormations as configuration only,
defers the login snapshot and refuses to manufacture readiness from an early
state request or nested configuration bind. The matching scalar/no-call bind
marks the ballpark ready for one AddBalls2 followed by SetState. Native SetState
waits for its own `bpReady` flag. Historical profiles and structure observer
behavior retain their previous path.

The [client source proof](client-builds/E6C7mc-Stillness-3693609/ballpark-bootstrap-source-evidence.json)
and [observed ordering](client-builds/E6C7mc-Stillness-3693609/ballpark-bootstrap-order-evidence.json)
pin that contract. The regression uses the real scene bootstrap and marshal
round trip, including the capsule and existing Network Node: ego and both
object IDs survive, and repeated configuration/bind requests do not duplicate
the bootstrap. Twenty-four related tests, repository build and type checking
pass. A fresh attempt 6 uses this ordering fix for manual native confirmation.
The user confirmed attempt 6 loaded the space scene. It subsequently completed
Reiver 97520 under item 9988400000616, and the user's screenshots show that
ship's native model beside the imported planet. The later reported inventory
popup and false pilot menu are separate completion/occupancy issues below.

The initial blank scene was caused by the target's different Destiny wire
layout. The exact 3693609 Frontier profile now emits a 141-byte physics header
and 248-byte free STOP body, with the target banking, strafing, collision and
braking fields. Historical profiles retain their previous bytes. The
[native wire evidence](client-builds/E6C7mc-Stillness-3693609/destiny-native-evidence.json)
records target disassembly and field/default evidence; the live scene is the
native receiver check. Unsupported collision-mesh/static layouts reject rather
than emitting an incomplete stream.

The exact target shared gateway contracts now permit authenticated exploration
and notices. The client consumed 188 known-system pages, fetched the current
system detail and instantiated the planet. Economy, voxel mining and progression
capabilities remain disabled. Unsupported notice targets and unauthorized
system detail requests continue to reject.

## Runtime state and reproduction

The owned mutable runtime is:

```text
_local/frontier-worlds/3551616-for-3693609/runtimes/a255638a8765646e-761473cb9af59430
```

The frozen seed remains unchanged. A reversible, runtime-only repair aligned
the isolated account's test credential and repaired Test Pilot's dangling ship
reference to its existing owned capsule. The render helper placed that capsule
near P1 in space. Backups are recorded in the runtime `evidence` directory.
These repairs do not establish station-interior or modular Creation support.

The runtime uses loopback ports 28600 through 28605. Its runtime-local TLS files
were aligned with the already approved development CA; no additional Windows
trust-store changes were made. Compile before launching the runtime:

```powershell
npm run build
npm run frontier:runtime-3693609 -- --mode serve --log-level 2
```

In a second shell, launch the owned client stage with a fresh log directory:

```powershell
./PlayFrontier.ps1 -Build 3693609 -ServerPort 28600 -GatewayPort 28603 -SettingsProfile EveJSFrontier369Live -LogRoot ABSOLUTE_NEW_LOG_DIRECTORY -Background
```

The canonical client ownership marker remains in the normal Windows log root,
including when logs are redirected. Login is performed by the human operator;
password validation and account ownership checks remain enabled.

## Strafing and chat compatibility

Manual validation subsequently found that the custom strafing motion jumps the
ship. The successful argument parsing below is not physical movement acceptance.
Custom strafing is therefore disabled for the exact 3693609 Frontier profile:
the server refuses strafe commands, ignores stale simulated thrust and supplies
zero thrust in bootstrap streams. Position, velocity and other control axes are
preserved. A matching staged input adapter suppresses local strafe prediction;
its application and verification are recorded separately from the wire fix.
On a stopped owned stage, apply that adapter with CPython 3.12:

```powershell
& '_local/frontier-contract-python312/Scripts/python.exe' -B tools/frontier-client/frontier_windows_client.py strafe-input --staged-root _local/frontier-client-stage/3693609 --disabled
```

It changes only member bytes 32860 and 32861 in
`frontier/navigation/client/integration.pyc`: the first operation after
`RESUME` returns `None` before local prediction or RPC emission. The original
body and all other controls remain present. `--no-disabled` restores the exact
source member through the same backed-up transaction; it does not enable the
currently disabled server strafing policy. Normal stage check and Play verify
the selected handler bytes and backup receipt, while retaining chat port 28605.
The [independent disable receipt](client-builds/E6C7mc-Stillness-3693609/strafing-disable-stage-receipt.json)
checks the five changed archive members, sixteen pinned source receipts,
current file hashes, twelve backups and manifest digest spans/trailer.

The exact Frontier 3693609 notification encoder translates canonical
`SetStrafingThrust(ID, x, y, z)` to the native `(ID, (x, y, z))` form immediately
before inner marshalling. Canonical authority, identity extraction, batching
and spatial contexts keep the existing four-argument action. Nested packaged
actions are translated in a copy; malformed IDs, non-finite axes and excessive
nesting reject before encoding. Historical profiles keep their prior wire.
Five focused tests include the actual session encoder boundary. The
[native API probe](client-builds/E6C7mc-Stillness-3693609/strafing-native-evidence.json)
independently verifies accepted/rejected argument shapes against the exact
target module; that offline probe does not establish movement of a live ball.

The target XMPP constructor fixes port 5222. Its opt-in staged adapter changes
only the four int32 constant payload bytes at member offsets 2279 through 2282
in `xmpp/xmppConnection.pyc`, preserving all other bytecode/member bytes. The
stage transaction backs up archive, manifest and marker, refreshes digest
receipts and verifies the result. The independent stage verifier derives the
same allowed byte change from the pinned source and checks every other archive
occurrence. Failed preparation preserves concurrent edits; failed committed
updates roll back. Default staging and other builds retain port 5222.

To select the isolated runtime's port on a stopped owned stage:

```powershell
./PatchFrontierClientTrust.ps1 -StagedRoot _local/frontier-client-stage/3693609 -Build 3693609 -XmppPort 28605
# Verify the recorded port; normal Play/check also validates the adapter.
./PatchFrontierClientTrust.ps1 -StagedRoot _local/frontier-client-stage/3693609 -Build 3693609 -XmppPort 28605 -Check
```

The port branch changes no certificates or Windows trust entries. Selecting
`-XmppPort 5222` restores the native member through the same transaction.
The exact369 `XmppChatMgr.Hostname` response now supplies the logical
`3693609.frontier.localhost` domain for user/conference JIDs. Transport remains
`127.0.0.1`; the deprecated address fallback and historical builds are unchanged.
The existing local chat stub's SASL behavior is unchanged. Native validation
must distinguish TLS/session establishment and authorized room joins from
credential validation and from message delivery to another client.

Attempt 4 established TLS, SASL/session setup and matching self-presence
acknowledgements for both Local and Corp under the corrected domain. A
bootstrap GetChannel warning preceded connection and did not recur after the
joins. Nonzero strafe and release commands reached the server without native
argument errors; the user's subsequent report of jumping rejects physical
strafe acceptance. The [chat stage delta receipt](client-builds/E6C7mc-Stillness-3693609/chat-stage-delta-receipt.json)
independently checks the changed archive, manifest, marker and backups. The
earlier full cache receipt remains historical evidence; the redundant full
cache re-read was stopped to reduce disk contention during manual validation.

## Modular ship construction

The user encountered `ASSEMBLY_TYPE_NOT_SUPPORTED` when building Reiver 97520,
LAI 95276 and EREV 98269. Those published target types have authored Creation
templates. The previous deployment definition map contained assemblies only.
The same session successfully placed Network Node 88092, item 9988400000496;
that runtime item is preserved.

The [target ship-build evidence](client-builds/E6C7mc-Stillness-3693609/creation-ship-build-evidence.json)
recovers four native ship recipes, construction-site IDs and material constants
without executing client modules. Native construction places an empty depot,
then accepts the required materials. These definitions are separate from
assembly space components and their chain state. Server acceptance still
requires ownership, local placement, material accounting and a real Creation
template; the missing definitions are not replaced by a free bare hull.

The exact369 resolver supplies Reiver, LAI, EREV and Utility ship recipes while
keeping them outside the Smart Assembly registry. Completing a funded depot
retains its item ID and atomically commits material consumption, ship metadata,
authored module children and Creation state. It clears construction/assembly
state and does not board the pilot or change the current ship. Failed spawning
restores only the transaction's unchanged rows; a conflicting subsequent edit
blocks rollback explicitly, and unrelated inventory edits are preserved.

The target Creation snapshot now uses authored `type_id`, nested positions and
part ID zero. Historical formats retain their previous representation. The
[snapshot evidence](client-builds/E6C7mc-Stillness-3693609/creation-snapshot-evidence.json)
checks all four actual templates through server marshalling and the unmodified
3693609 data-model readers, including every part's type, position, rotation and
mirror flag. This is a reader oracle, not native engine rendering acceptance.

Construction tests exercise genuine state/module creation, positive
`get_creation`, ship category/group and server entity kind, ownership/material
rejection, duplicate completion and injected initialization, write, spawn and
observer failures. Historical construction-material and activation paths also
pass against an isolated metadata fixture. No live inventory was granted or
reset for these tests. The stopped runtime's pre-change SQLite backup is
`evidence/pre-creation-deployment-3693609.sqlite`, SHA-256
`61e2ba7d56b436f0a2919054a334b164cb07c81bf73cd748cfa1e12c0d46da16`.
The [actual catalog integration report](client-builds/E6C7mc-Stillness-3693609/creation-catalog-deployment-validation.json)
completes all four native hulls in a disposable store with their full authored
module sets and uses the real server ship-entity factory. Scene insertion and
broadcast are mocked; live client rendering is not established by that test.

Manual retry should place a ship depot, deliver its listed materials and board
the completed hull to validate rendering and Creation controls. The classic
capsule has no Creation template and is not used as a synthetic modular hull.

### Completed depot reads and empty hull occupancy

The deposit window queried `get_deposited_items_by_type` once more after the
same-ID depot became a Reiver. That previously returned
`CONSTRUCTION_SITE_NOT_FOUND`. A genuine, validated completion receipt now lets
the current owner read the fully funded recipe while in the same system. This
is read-only completion history, not the completed ship's cargo. Further
deposits/cancellation reject explicitly, and foreign owners, wrong locations
and invalid receipts remain denied.

The persisted ship factory previously treated the inventory owner as a pilot
for every owned hull. It now keeps the inventory/fitting character separate
from actual occupancy. Unboarded hulls have pilot/character zero and no session,
with ownership and all authored modules retained. Only the character's actual
active ship retains an offline pilot; a normal boarding handoff assigns the
live pilot. This clears native Destiny `IS_INTERACTIVE` for empty hulls. The
[native menu contract](client-builds/E6C7mc-Stillness-3693609/creation-empty-pilot-evidence.json)
uses that flag to hide Pilot and permit Board/Swap, so no owner sentinel or
ownership change is needed.

Sixteen related occupancy/wire/NPC/bootstrap tests pass. Thirteen focused and
actual-catalog construction checks plus twenty-nine historical material and
activation checks pass. The [final catalog report](client-builds/E6C7mc-Stillness-3693609/creation-catalog-deployment-validation-final.json)
also verifies the unpiloted identities and retained owner/module context for
all four hulls. Broader NPC/safe-logoff fixtures could not run from the bare
local baseline because required legacy type/character fixtures are absent;
they are not reported as passing. Attempt 7 refreshes the existing Reiver for
the user's occupancy and boarding retest; it is preserved with all 23 modules.

### Persisted hull restoration and native boarding

The user subsequently reported that the two earlier Reivers were missing.
Read-only inspection confirms all three completed Reivers remain saved:
9988400000616, 9988400000648 and 9988400000744, each with its original 23 module
children. The scene loader excluded every player-owned hull unless marked
`offlinePersistent`, including unboarded ships. It now defers only an actual
active player ship to login. Inactive owned ships restore with their saved
identity, position, ownership and fittings, without a migration or replacement.
The [restoration integration report](client-builds/E6C7mc-Stillness-3693609/creation-scene-restoration-validation.json)
verifies two cold scene loads of all four real target templates and unchanged
inventory rows. Six restoration/occupancy checks pass.

Attempt 7 also exposed a separate boarding stub: `creation.take_command`
acknowledged ownership without changing the active ship. The
[native boarding contract](client-builds/E6C7mc-Stillness-3693609/creation-take-command-evidence.json)
shows that the menu passes only the target ID and ignores the returned value.
Successful boarding requires a real session `shipid` change and ego handoff;
failures require a supported exception so the native session-change guard can
unwind. The new exact369 service route delegates to the existing authoritative
boarding transition instead of treating an acknowledgement as success.

Before deploying this route, the current live store was backed up to
`evidence/pre-boarding-restoration-3693609.sqlite`, SHA-256
`b3c6512ba04eeb975f94822919daca383ee19a15f5c85c52b00477868d8ef074`, with
SQLite integrity check `ok`. This includes all three Reivers, their modules,
the original Network Node and the active capsule with its four cargo children.
The target boarding policy preserves the abandoned capsule and its contents;
it does not consume that inventory or invent a cargo-capacity adjustment.

The target handoff uses seven ordered actions because Frontier derives object
identity from CR data and accepts no legacy SlimItem action. A named exact369
capability now validates these seven actions, their entity IDs, pilot toggles,
immutable payload fingerprint and live session generation. It cannot authorize
capsule teardown. Historical ten-action validation and one-use following
teardown retain their original constraints.

Thirteen focused handoff, boarding and occupancy tests pass. The
[boarding validation report](client-builds/E6C7mc-Stillness-3693609/creation-boarding-validation.json)
records the real service-to-transition path, canonical character/session ship
change, emitted `shipid` delta, sole pilot, unchanged module IDs, other owned
hulls and retained capsule cargo. Its focused fixture has one module per hull;
the separate catalog/restoration report covers full authored module sets.
Repository build and all four type-check projects pass after these changes.

The isolated runtime and staged client were restarted for attempt 8. Launch
verification still reports the strafe adapter disabled, XMPP port 28605 and
valid existing stage/trust checks. Read-only post-restart inventory inspection
confirms all three Reivers retain the same 23 module IDs and byte-identical
module rows; the capsule's four cargo rows and original Network Node are also
preserved. On 2026-11-12 the user confirmed the native retest: "All three
visible; boarding works." This accepts restoration of the three existing
Reivers and boarding in the staged Windows client. The isolated test receipt
retains its original pending status because that run did not launch the client;
the later manual acceptance is recorded here separately.

The [native boarding observation](client-builds/E6C7mc-Stillness-3693609/creation-native-boarding-observation.json)
corroborates that report: the server records boarding Reiver 9988400000616 from
capsule 9988400000001 and emitting a ship-only session delta. Read-only SQLite
inspection confirms Test Pilot's active ship is that Reiver. All three hulls
retain their original 23 module IDs, and every capsule cargo row exactly
matches the pre-boarding backup. The captured native log prefix ends more than
a minute after boarding with no matching parser, boarding-session-guard,
unknown-Creation, ego-camera or stale-construction-site errors. Visibility and
the successful visual handoff are accepted from the user's report; no agent
UI inspection or private session-memory read was performed.

## Remaining acceptance boundaries

Warp/gates, station interiors, multiplayer chat delivery, mining, broader
inventory/fitting, Creation, progression and chain/dApp workflows remain outside
the current acceptance. The [follow-on Reiver checks](FRONTIER_3693609_FLIGHT_INVENTORY_FITTING.md)
now accept native ordinary acceleration/stopping, 216 m³ cargo capacity and
Weapon Receiver OFF→ON in addition to construction/restoration and boarding.
Existing Creation/scanner and temporal-drift
warnings remain separate from Destiny stream parsing. The earlier milestone
documents describe their own historical validation state; this record carries
the subsequent native login/render result.

The subsequent [Reiver flight, inventory and fitting record](FRONTIER_3693609_FLIGHT_INVENTORY_FITTING.md)
tracks the target fuel/propulsion, authored cargo capacity and 3D layout work.
The validator now resolves target `type_id` parts and full XYZ occupancy.
Structural INSTALL still needs native temporary-item/source-item mapping;
layout validation and module online/offline checks do not establish full
editor acceptance.

The native inventory progress bar also divides used volume by capacity without
a zero guard. The classic test Capsule has authored capacity zero and QA cargo;
this produces separate UI tasklet/logging exceptions. The
[zero-capacity evidence](client-builds/E6C7mc-Stillness-3693609/creation-zero-capacity-evidence.json)
identifies that limitation. Cargo capacity is not fabricated to suppress it;
the completed Reiver transaction and material accounting are unaffected.
