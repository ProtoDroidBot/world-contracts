# Frontier build 3693609 port plan

**Current port target:** [Stillness 3712181 in this worktree](FRONTIER_BUILD_3712181_PORT_PLAN.md). The 3693609 plan and implementation history below supply the comparison baseline.

Status: implementation started on 2026-11-12; source/discovery/contracts, exact
identity and isolated Windows file staging are implemented. The target-derived
native patch, full copy integrity and TLS/Windows trust checks pass. Human
login, the imported UR7-5FN space scene and Reiver construction, restoration
and boarding, ordinary Reiver flight/stop, cargo-capacity display and module
power toggles now pass
[native validation](FRONTIER_3693609_NATIVE_VALIDATION.md); broader gameplay
acceptance remains open. See the
[Windows staging record](FRONTIER_3693609_STAGING.md),
[implementation record](FRONTIER_3693609_IMPLEMENTATION.md)
and [gap register](FRONTIER_3693609_GAPS.md) for current evidence and limitations.
The requested [3551616 universe donor import](FRONTIER_3551616_DONOR_IMPORT.md)
is complete. The [catalog/world milestone](FRONTIER_3693609_WORLD.md) now supplies
target catalogs, an explicit FSD composition, an independently verified fresh
seed and an isolated Windows runtime with startup, TLS, restart and exact-target
world-reader checks passing. Conflicting donor snapshots remain separate.
Recorded: 2026-11-11. Worktree: `3693609`, reference `a2ba171`.

The original planning observations below retain their original paths and
environment. Implementation uses `D:\carbonengine-stuff_EF\EveJS-Frontier`,
starting at `8494f9e`, with the supplied
`clientbuilds/E6C7mc-Stillness-3693609` installation. The implementation report
supersedes the preparation-gap observations for this checkout.

Port the supplied Stillness client into this worktree by extending its existing
Frontier implementation. Use the implemented 3640684 services as the technical
baseline, then establish compatibility with actual 3693609 code, contracts and
catalogs. A build-number substitution does not provide that compatibility.

The intended result is an explicitly selectable `frontier-3693609` candidate
covering staging, extraction, world data, server protocols, gameplay, chain/dApp
integration and native Windows launch. Keep current repository features in the
scope, including custom client adapters where they are still needed. Windows is
the first acceptance platform for this supplied Windows installation; any
Linux/Wine claim needs a separate acceptance record.

This planning pass changes documentation only. It does not patch the installed
client, initialize a world, migrate state, deploy contracts or change defaults.

## Verified inputs and current gaps

| Item | Finding |
| --- | --- |
| Worktree | `G:\Codex\EveJSFrontierstuff\3693609`; branch `3693609`; initially clean tracked state |
| Target build directory | `G:\Codex\EveJSFrontierstuff\3693609\clientbuilds\EF-3693609\stillness` |
| Target cache | `G:\Codex\EveJSFrontierstuff\3693609\clientbuilds\EF-3693609\ResFiles`, with parent `index_stillness.txt` |
| Identity in `start.ini` | Build/sync `3693609`, version `20.04`, codename `cycle-7`, branch `//frontier/cycle-7`, app `FRONTIER`, region `ccp` |
| Runtime files | Windows `bin64/exefile.exe`, `blue.pyd`, `_destiny.pyd`, `_pyfsd.pyd` and `python312.dll` are present; exact Python patch level, MachoNet and birthday still need target evidence |
| Archive inventory | `code.ccp` contains 12,340 entries and 12,335 distinct names, including 949 `_pb2.pyc` entries; resolve duplicate names explicitly during extraction |
| Static payload availability | All 120 `res:/staticdata/` payloads in the target resource index exist in the target cache and match indexed MD5 and size; this is a scoped static-cache check, not full-client asset or gameplay validation |
| Geography packaging | `bin64/staticdata/mapObjects.db` is absent and has no entry in parent `index_stillness.txt`; the target resource index has no geography/landscape table family |
| Other nearby clients | `clientbuilds/3675348/start.ini` identifies build `3675348`, branch `//frontier/master`; `EF-3693609/utopia/start.ini` identifies build `3366068`, branch `//frontier/v2026.05` |
| Wrong cache hazard | Outer `clientbuilds/ResFiles` lacks 67 of the target's 120 indexed static payloads; it is not an interchangeable cache |
| Build selection | No 3693609 catalog entry exists; `tools/frontier-host/config.mts` rejects unknown exact identities |
| Server implementation | The capability registry enables gateway contracts, economy, voxel mining and progression only for 3640684; additional services have direct 3640684 checks |
| Client staging | No `blue-pyd.3693609.patch.json` or 3693609 code-patch plan exists |
| Checkout preparation | Node `24.22.0` is available; default Python is `3.15.0`; root `node_modules` is absent and the three submodule directories are empty |

The catalog baseline is 3640684. Its [implementation record](FRONTIER_3640684_IMPLEMENTATION.md)
documents F01-F21 server work, while native acceptance remains pending. The
[3572727 implementation](FRONTIER_3572727_IMPLEMENTATION.md) is a geography
candidate served to the 3640684 client, not a newer accepted client baseline.

The root `evejs.config.local.json` intentionally targets conventional EVE Online
3396210/version 24.01. Direct Frontier PowerShell launchers default to 3502403;
their cycle-7 special case covers 3640684 only. Preserve those workflows and
use exact-profile overrides for this port. No running process configuration was
inspected, so these checked-in values do not establish an active server state.

Selected source SHA-256 receipts from this planning pass:

| File relative to `clientbuilds/EF-3693609` | SHA-256 |
| --- | --- |
| `stillness/start.ini` | `c1a2a5dc4a3985ebe61032d6ee8457827804119ce07b8d0fef73befd707231d4` |
| `stillness/code.ccp` | `8f2120a476a6b7c4b146d31a732d0eea4b604b4e39ae6705ec03325d3297f512` |
| `stillness/resfileindex.txt` | `fd4a7510072cb403358f388d830c96f41404c764e15cf0577a5198786a4a4cc4` |
| `index_stillness.txt` | `1ce1601c931e7767e639c7c39154e330d39db4da419f8d7be4b7db80260689a6` |
| `stillness/bin64/blue.pyd` | `d07af4826292d545ebc3d51a96d386eab29e78ed7d78f4e46bd5b6bbd7127797` |
| `stillness/bin64/_destiny.pyd` | `5367befd73c9bcaddb7c2471fee2a3e87d8d87d58a5ac95df70c84fc0b87f780` |
| `stillness/bin64/bundle.collision` | `46efc59bf7c39206e00547413f6e5d6c78846e009b437eb87379b02df4190c20` |

The inspected bytecode magic is `cb0d0d0a`, consistent with Python 3.12.
Compared with the adjacent 3675348 resource index, target additions include
recipe-facility, property-derivation, output-yield-curve and Creation connector-kind
static families. These are concrete audit targets, not evidence of a semantic
diff against 3640684 or of new server behavior.

## World and content strategy

Recommend carrying the existing selected world geography forward into a new
3693609 candidate, using 3693609 executable/protocol and gameplay catalogs.
Locate and verify the actual selected world artifact before choosing its
source; the repository documents both legacy `3502403-MOD4-STUFF1` and the
pinned canonical 3572727 candidate. Their local exported artifacts have not been
established in this checkout. Do not silently switch between them.

The supplied 3693609 client alone cannot reproduce its official universe from
the inspected indexes. A future server-fed universe export or another separately
verified geography source can be added later with its own provenance. The
nearby 3675348/master installation is a possible investigation input, not an
approved replacement world or a proven compatibility baseline.

Keep these identities separate in every manifest:

- Executable and contract target: 3693609, exact source hashes and channel.
- Geography source: exact build, source label, resource hashes and world revision.
- Content sources: type/Dogma, industry, Creation, economy, progression, voxel,
  collision, localization, dungeons and landscape data, each with its own build.
- Conversion: explicit catalog crosswalks, omissions, policy revision and decoder
  or schema version.

Map/exploration, scene placement, routes, travel ranges, scanners, NPC spawning
and assembly placement must consume the same canonical geography. Build a
crosswalk for removed or changed type/graphic IDs and placement references.
Fail required unresolved references; report intentionally omitted optional
content. Preserve authored positions and distinguish missing data from empty
or fully explored data.

Discovery must admit the target's real packaging without pretending missing
geography exists. Static extraction must distinguish target catalogs from the
separately sourced world and content overlays. Keep old extraction profiles
strict; replacing a missing database with an empty dummy would hide the gap.

## Work packages and completion criteria

### P0: Prepare the checkout and establish evidence

1. Record the worktree commit, gitlink commits, client/cache paths and file hashes.
   Capture `start.ini`, `code.ccp`, `manifest.dat`, both resource indexes,
   `carbon.json`, native modules, collision bundle and retail CA resources.
2. Restore the pinned `builder-scaffold`, `world-contracts` and
   `smart-assembly-control` checkouts. Their pinned commits at this reference are
   `db01a7aee1edc25480cdac5ff0ea99b1188fcf46`,
   `5c213af3a646d1de3addd3ef448adf3572c1491c` and
   `9c37a1e75a743582a144bbe8db17829e692b60a3`, respectively.
3. Install the lockfile dependencies described in the README and obtain Windows
   CPython 3.12 x64 for native loaders and bytecode work. The default Python 3.15
   interpreter does not satisfy that requirement. Compile the TypeScript tools
   before invoking generated `.mjs` entry points; stale or missing generated
   files are already present in this unprepared checkout.
4. Separate installation discovery from legacy geography requirements in
   `tools/frontier-static/lib/frontier-client-discovery.mts`. It currently
   requires `mapObjects.db`, which blocks this real target layout and consumers
   such as the contract exporter.
5. Inventory archive members without executing arbitrary client modules. Resolve
   duplicate-name selection consistently with the client loader; reject ambiguous
   differing duplicates until their selection rule is understood.
6. Export target handshake constants, public/internal descriptors, remote service
   call sites, dataclass/marshal shapes, FlatBuffer schema, flight actions,
   blockchain consumers and feature flags. Compare with saved exact 3640684
   evidence; use 3502403 comparisons for older custom adapters where relevant.

Deliverables: source manifest, reproducible extraction inventory, descriptor and
module difference report, static missingness report and a gap register. Each gap
must record the consumer, expected target shape, existing implementation, required
change and acceptance check. Do not infer target values from version 20.04 or
branch ordering.

### P1: Register exact identity and build-scoped selection

Update `server/src/config/clientBuildCatalog.json` and its evidence/report links
after P0 confirms MachoNet, birthday, wallet protocol and packaged features.
Add `frontier-3693609`; retain the distinction between observed client features
and implemented server capabilities in `clientBuildProfiles.ts`.

Make host doctor/setup/server/world commands and Windows launchers propagate
this identity consistently. Remove reliance on the single-build cycle-7 special
case where the exact catalog can provide the values. `windowsServerPlan` also
has a birthday fallback: verify that the target's value is explicitly available
or that any retained fallback matches independently recovered evidence.

Completion: wrong build/channel/environment combinations fail clearly; direct
and host launch paths agree on identity; selecting the profile alone does not
enable unverified gameplay capabilities.

### P2: Derive a target-specific stage and trust path

Audit `tools/frontier-client/frontier_windows_client.py`, its `CODE_PATCH_PLANS`,
native patch profiles and each requested code adapter. Derive
`blue-pyd.3693609.patch.json` from the actual target PE and control flow with
source/patched hashes. Recheck feature and docking patchers against target module
hashes and bytecode. Old offsets and whole patch lists are comparison inputs.

Review the older optional industry-storage, map lifecycle, fitting, inventory,
Creation transform, collision VFX, asteroid scale, hologram, physics-gun and
turret adapters individually. Decide whether each is still required, replaced
by target behavior or needs a new adapter. Follow the scoped
`tools/frontier-client/AGENTS.md` resilience rules for any injected functions.

Use worktree-local staging base
`G:\Codex\EveJSFrontierstuff\3693609\_local\frontier-client-stage`; the normal
Windows staging default is shared across worktrees by build number. Prefer a
copied resource cache when disk permits. A cache junction shares writable source
files and must be treated accordingly when applying resource/CA changes.

Completion: disposable-copy patch/check/repeat/restore succeeds, altered inputs
and unsupported builds fail, unrelated archive members remain unchanged, source
hashes remain unchanged and the staged local TLS chain verifies independently.

### P3: Build target catalogs and an explicit world composition

Adapt `static-schema.mts`, `extract-frontier-static.mts`, static exporters and
database builders from target evidence. The current broad modern-format fallback
does not prove support: its extractor requires geography/landscape resources
which the target index does not contain.

Reuse verified source catalogs only through an explicitly named compatibility
composition. Export 3693609 types/Dogma, industry, Creation, economy, progression,
voxel and localization data with the target's matching loaders. Check payload
schema changes, enum/ID widths and binary/native ABI, not only table counts.
Inventory collision and required rendering resources separately from static
payload completeness.

Existing `export-compatible-catalogs.py`, canonical-world tooling, landscape
loaders and several economy/progression/voxel exporters pin old hashes or
builds. Add exact profile support where needed. The exploration loader currently
requires `targetBuild == 3640684` and specific source provenance; create a new
validated target composition rather than editing old artifact labels. Check
`scripts/FrontierWorld/canonical-runtime.ts` and landscape/content selection too.

Completion: deterministic manifests, stable IDs, validated parents/topology,
coordinate conventions, target catalog references, collision provenance and
database counts derived from actual inputs. Record all unavailable content.
The actual target FlatBuffer decoder must read every delivered universe page
and representative detail objects before map compatibility is accepted.

### P4: Port handshake, gateway, RPC and chain contracts

Check the outgoing handshake in `server/src/network/tcp/handshake.ts` as well as
the incoming checks; current incoming birthday/Macho mismatches can only warn.
Validate framing, marshal objects, session fields, remote methods, result shapes
and Destiny actions against target-derived fixtures.

Audit these concrete integration points:

| Area | Required work |
| --- | --- |
| Shared gateway descriptors | `gatewayServices/frontierContractProfile.ts` currently selects bundled 3640684 contracts; introduce target descriptor selection or prove exact equivalence with complete dependencies |
| Economy wire layer | Check `frontierEconomyProto.ts` and `frontierEconomyGatewayService.ts`, which use/gate exact 3640684 definitions |
| Authentication and notices | Review direct build checks in `_secondary/express/publicGatewayLocal.ts`; preserve peer/session identity binding, character ownership, strict notice targets and authorization for every mutation |
| Protobuf details | Compare responses, notices, events and internal messages as well as requests; test signed user IDs, wide identifiers, field numbers, enum/oneof/default behavior and stream ACK/retry/drain semantics |
| Exploration | Verify the target Universe schema against the current schema-14 encoder, paging, detail completeness, reveal notices, knowledge persistence and revision/cursor invalidation |
| Wallet/chain/dApp | Establish packaged wallet protocol before selecting Sui or bridge behavior; check signer/address binding, sponsored/prepared transactions, object/package IDs and synchronized world/dApp config against the pinned contracts |

Completion: target-derived request/response/error/notice round trips and decoder
checks pass. Unsupported messages fail explicitly. A successful socket connection
or an empty success response does not establish contract compatibility.

### P5: Carry gameplay and custom functionality forward

Inventory both `hasServerBuildFeature` callers and direct 3640684 comparisons.
For each, record: reuse proven by target evidence, target adapter required, or
explicitly unsupported. Add capabilities per verified domain; avoid blanket
numeric ranges or changing every `3640684` literal to an inclusive comparison.

| Domain | Carry-forward and acceptance scope |
| --- | --- |
| Space and travel | Native manual controls, flight/warp, gate state/fuel/rebuild, jumps, heat and environmental effects, scene/object identity |
| Exploration and scanning | Known universe/detail/reveal, local signatures, remote-system scanning, network-node energy costs, discovery persistence and IFF/publication |
| Creation and structures | Modular fitting, deployment and construction packs, assembly ownership, gates/storage/industry, node energy, docking/berthing/refuel |
| Mining and combat | Composite geometry and depletion, collision replacement, held beams/aimed weapons, regolith/scoop accounting, NPC/dungeon/landscape policies and custom prop/physics tools |
| Inventory and production | Type registry, cargo/storage authorization, blueprints/jobs, materials/outputs, Digital Chemistry, timers, cancellation and recovery |
| Progression and economy | Crowns/shell/memory/ascension, skills/Dogma, medical/status effects, LUX/EVE ledgers, relay/feral trade, occupancy, claims, killmail and cycle objectives |
| Chain and dApp | Wallet bootstrap, character and NPC identities, assemblies/storage/industry/gate synchronization, transaction confirmation and reconciliation |

Known direct guards include `dockingPointRuntime.ts`, `explorationDiscovery.ts`,
`explorationReferenceData.ts`, `iffMapService.ts`, `systemScanIndex.ts`,
`statusEffectMgrService.ts`, `environmentalEffectsService.ts`,
`server/src/services/inventory/itemTypeRegistry.ts`, `dungeon/dungeonContentProfile.ts`, mining
runtime/world modules, `space/runtime.ts`, `space/transitions.ts` and
`temporaryLandscapeProfile.ts`. Also audit bundled 3640684 catalogs and persisted
fields such as `target3640684`; their meaning may require a versioned adapter.

Completion: every retained feature has target-specific coverage and a declared
native acceptance state. Validate unauthorized attempts, atomic inventory/ledger
changes, duplicate/retry behavior, injected write failure and restart recovery
where that behavior changes. Existing tests remain useful regression coverage.

### P6: Integrate isolated runtime, accept and promote

Use the host's existing exact-build paths under this worktree:

```text
_local/frontier-sde/3693609
_local/frontier-contracts/3693609
_local/frontier-gameStore/3693609
_local/frontier-runtime/3693609/gameStore
_local/frontier-world/3693609/world.private.json
_local/frontier-client-stage/3693609
```

Initialize a fresh candidate from verified generated inputs. Pin source/content
revision, contract digest, chain package/object IDs and dApp configuration in
its runtime manifest. Confirm process, port, TLS, stage and store ownership before
running it alongside another checkout; build-scoped files do not isolate network
ports or shared chain services. Reuse the current pinned chain where compatible;
make any deployment change a separate concrete migration task if required.

After native acceptance, document a deliberate state migration only if existing
player/world state must move. It needs ID/catalog crosswalks, foreign-reference
checks, copy-based rehearsal and rollback. A new candidate does not imply resetting
or importing any existing SQLite store.

## Validation gates

| Gate | Required evidence |
| --- | --- |
| V0: inputs | Exact identity/hashes, duplicate-member policy, matching loaders, scoped resource completeness and separately available world source |
| V1: staging | Target PE/module verification, copy isolation, patch idempotency/restore, independent TLS check and original-source hash preservation |
| V2: artifacts | Deterministic snapshots/manifests, target catalogs, canonical geometry/topology, explicit omissions/crosswalks and actual target world decoder checks |
| V3: contracts | Correct complete handshake; target RPC/protobuf/FlatBuffer/Destiny fixtures; rejected wrong profile, stale world, forged identity and incompatible chain/dApp artifacts |
| V4: server regression | Fresh isolated target store; affected gameplay, mutations, notices, rollback/restart and multiplayer ownership; retained 3640684/3502403 and conventional EVE behavior |
| V5: native Windows | Stage launch, local trust, login, character create/select, station/space rendering, map/detail/reveal, undock, flight/warp/gates, inventory/fitting, mining/scoop, docking/refuel, industry/chemistry, progression, assemblies and wallet/dApp workflows; reconnect and a second client |
| V6: promotion | Feature/limitation report, reproducible setup commands, selected world and state policy, verified rollback inputs and only then any requested default changes |

Create `scripts/Tests/run-port-3693609-tests.ts` and its package script during
implementation. Select target-derived fixtures and actual-client oracles; the
3640684 runner is regression coverage, not target acceptance. Explicitly set
`EVEJS_FRONTIER_CONTRACT_INDEX` to the target `frontier-contract-index.json` so
missing exports fail instead of producing intentional skips. Set
`FRONTIER_COMPOSITE_CLIENT_ARCHIVE` and `FRONTIER_PYTHON312` to the target archive
and compatible interpreter when running the geometry oracle; audit the oracle
itself for old target assumptions.

Once the relevant implementation and inputs exist, run the appropriate checks:

```powershell
npm run typecheck
npm run build
npm run test:frontier-static
npm run test:frontier-host
npm run test:frontier-windows
npm run test:frontier-3640684
npm run test:frontier-server -- --build 3693609
```

Add the new focused target runner and affected Sui/industry/scanning/custom-feature
suites to that validation. Several existing tests intentionally select historical
builds internally; label their results accordingly even when the broad server
runner receives `--build 3693609`. Record exact builds, hashes, world revision,
platform, commands and skips with every acceptance report. No build, dependency
installation, gameplay suite or native launch was run for this planning pass.

## Execution order and handoff

P0 establishes the evidence and tooling prerequisites. P1 identity, P2 stage,
P3 catalog/world work and P4 protocol work can proceed in parallel after their
specific target inputs are available. P5 integrates the resulting contracts and
data by domain. P6 joins them into the isolated candidate and runs V0-V5 before
any V6 promotion.

The first implementation milestone should deliver discovery of the real target
layout, source/contract/static receipts and the compatibility gap register.
Then make the exact profile selectable and stageable. Subsequent milestones are
an isolated server/login/map smoke, complete gameplay/chain carry-forward, and
native acceptance with restart and two-client evidence. Re-estimate effort after
the first milestone; protocol differences and missing geography inputs currently
make a calendar estimate speculative.

Resolve these evidence-dependent choices at the relevant milestone: the actual
selected world artifact/source, any unavailable supplemental content, required
custom adapters, confirmed wallet protocol, and whether a later promotion needs
existing-state migration. The recommended initial policy is a fresh Windows
candidate using explicitly preserved world geography and target catalogs.
