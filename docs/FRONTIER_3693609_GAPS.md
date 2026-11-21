# Build 3693609 compatibility gap register

Recorded 2026-11-12 against repository commit
`8494f9e322f37a51d2d6e5444799fbbdc2fded9c`. This is an implementation audit,
not native acceptance. The [port plan](FRONTIER_BUILD_3693609_PORT_PLAN.md)
defines the work packages and acceptance gates; this register identifies
concrete consumers that still need target evidence or implementation.

The installation supplied for this checkout is
`clientbuilds/E6C7mc-Stillness-3693609/stillness`, with its adjacent `ResFiles`
and parent `index_stillness.txt`. The plan's older `G:` paths describe another
checkout. `start.ini` explicitly identifies build/sync `3693609`, version
`20.04`, branch `//frontier/cycle-7`, codename `cycle-7`, region `ccp` and app
`FRONTIER`. These fields alone do not establish MachoNet, birthday, wallet
protocol or wire compatibility.

## Packaging and available world sources

The target resource index contains `ecosystem.fsdbinary`, types/Dogma,
Creation and recipe/property tables. It does **not** contain the geography
resources required by the existing modern extractor: regions, constellations,
systems, jumps, location cache and solar-system content. It also lacks
`landscape.fsdbinary`. `bin64/staticdata/mapObjects.db` is absent. An available
ecosystem catalog is not an available landscape placement or geography source.

At the start of this audit there was no repository `_local` directory. Neither
the selected `3502403-MOD4-STUFF1` world nor the canonical
`3572727-for-3640684` candidate was established locally. The latter's
[implementation record](FRONTIER_3572727_IMPLEMENTATION.md) records artifacts
under a different Linux checkout; it is not proof those artifacts exist here.
The user subsequently selected the adjacent installed `Era6Cycle7x-Umb-3551616`
build as the universe donor. Its [source import](FRONTIER_3551616_DONOR_IMPORT.md)
keeps the internally consistent FSD tables separate from the incompatible
SQLite and landscape snapshots. This selects the data source; target catalog
export and a verified runtime composition remain separate work.

The first implementation pass now exports all **949** packaged protobuf
descriptors, including internal and public contracts plus Google dependencies,
and indexes 291 scoped client modules. Dependency closure and descriptor-pool
type resolution pass; the 190 public descriptors have a 194-file dependency
closure. All six output hashes match an independent repeat export. See the
[contract receipt](client-builds/E6C7mc-Stillness-3693609/contract-receipt.json).

The available compact 3640684 comparison is deliberately scoped: 20 of 21
bundled shared type shapes match; target `eve_public.Notice.TargetGroup` adds
`tenant_wide` boolean field 7. Existing strict notice targeting rejects this
unsupported target. All 37 bundled economy message summaries match. Complete
3640684 descriptors are unavailable here, so these findings do not prove full
schema/options/dependency or runtime equivalence. G06 therefore remains open
for protocol integration and broader baseline comparison.

## Open gaps

Statuses below describe the audit baseline. Newly implemented selection and
discovery work is recorded in the accompanying implementation report; no row
may be considered accepted merely because the exact profile becomes selectable.

| ID / consumer | Expected target shape | Existing implementation | Required change | Acceptance check |
| --- | --- | --- | --- | --- |
| G01 / installation discovery | Real Windows Stillness installation with archive, native modules and adjacent matching cache; geography may be absent | `frontier-client-discovery.mts` originally makes `mapObjects.db` an installation requirement | Separate installation validity from consumer-specific geography requirements | Target discovery and contract dry-run succeed; legacy static extraction rejects missing required geography; invalid app/identity still rejects |
| G02 / archive and source evidence | Exact receipts, stable duplicate-member policy and matching Python bytecode format | Saved 3640684 evidence exists; current exporter reads ZIP entries by name and records descriptor failures without asserting completeness | Record target source hashes and all archive entries; compare differing duplicates explicitly; establish target constants from bytecode/native evidence | Repeated receipts agree; ambiguous differing duplicate selection rejects; altered sources cannot retain original receipts |
| G03 / build identity and launch configuration | Exact build/channel/version/MachoNet/birthday with independently evidenced wallet protocol and observed features | Catalog baseline is 3640684; host rejects unknown exact identities; direct Windows server launcher special-cases 3640684 cycle-7 | Register a target evidence-backed profile and propagate its exact values through direct/host paths | Wrong build/profile/environment fails; both launch paths agree; selecting 3693609 leaves unverified server capabilities disabled |
| G04 / static catalog extraction | Target catalogs exported with target loaders, separate from a named geography composition | `resolveStaticSchema()` assigns all non-2703993 builds the modern schema; `buildRequest()` requires missing geography/landscape and `mapObjects.db` | Add an explicit target catalog-only export/composition path without relaxing historical profiles or fabricating empty geography | Verify indexed MD5/size, matching native ABI and output schema; deterministic target receipts; missing required composed references fail |
| G05 / world composition and exploration loader | Verified separately sourced world, explicit 3693609 target catalog crosswalk, shared geometry for map/scene/travel | `explorationWorld.ts` requires target 3640684 and exact legacy/canonical provenance; `canonical-runtime.ts` hard-codes 3572727 geography/3640684 catalogs | Locate actual selected artifact; create a new named target composition and conversion policy; retain original labels | Validate topology/parents/coordinates/IDs and omissions; actual unmodified target Universe decoder reads all pages and representative detail; stale revisions reject |
| G06 / public and internal contracts | Target request, response, event, notice, error, internal schemas and complete dependencies | `dump_frontier_contracts.py` scans only `eveProto/generated/eve_public/*_pb2.pyc`; existing shared/economy runtime JSON is derived from 3640684 | Export target descriptor closure and compare all wire/value semantics; select exact target schemas only after verified equivalence or adaptation | Target-derived fixtures cover sint IDs, wide IDs, oneofs/defaults/enums, notices and stream ACK/retry/drain; unsupported messages reject |
| G07 / handshake and session | Full outgoing/incoming target framing, constants, marshal/session shapes | Current server has configurable identity but incoming birthday/Macho mismatch handling can warn; matching 20.04 does not prove protocol identity | Derive constants and shapes from target, then validate both directions and the intended mismatch policy | Complete target handshake fixture plus rejected wrong identity/profile and forged session/peer binding |
| G08 / native stage and trust | Target PE/module fingerprints, isolated copy, individually reviewed code adapters and verified local TLS | `CODE_PATCH_PLANS` and native patch profiles include 3640684 but no 3693609 profile at audit start | Derive target PE patches and bytecode adapter decisions from actual target modules; use worktree-local stage | Disposable patch/check/repeat/restore; modified inputs reject; unrelated archive entries and original source hashes unchanged; independent TLS verification |
| G09 / domain capability gates | Evidence per target domain rather than inferred release ordering | `clientBuildProfiles.ts` enables shared gateway, economy, voxel mining and progression only for 3640684 | Add exact target capabilities per proven descriptor/catalog/runtime domain; retain unsupported boundaries | Target fixtures and regression checks for each enabled capability; profile selection alone cannot enable a domain |
| G10 / direct gameplay guards and persisted shapes | Target docking, scanning, exploration, environmental/status effects, inventory, mining, dungeons and landscape behavior | Direct `3640684` checks remain in these services; `explorationDiscovery.ts`, `explorationReferenceData.ts`, `systemScanIndex.ts`, `dockingPointRuntime.ts` and `temporaryLandscapeProfile.ts` are concrete examples | Audit each guard and bundled/persisted 3640684 shape; implement a versioned adapter or retain explicit unsupported status | Domain tests cover ownership, duplicate/retry behavior, atomic mutation and restart recovery where changed; native feature state recorded separately |
| G11 / chain and dApp | Packaged target signer/wallet consumers, bound identities and synchronized deployment/package/object configuration | Pinned submodules and baseline Sui services exist; target identity/contract parity is not established by the plan | Establish target wallet protocol and consumer contracts before selecting a bridge/Sui adapter; validate pinned checkout and configuration receipts | Reject address/signer/character mismatch and incompatible deployment artifacts; prepared/sponsored/confirmed transactions reconcile correctly |
| G12 / isolated runtime and acceptance | Fresh target store from verified catalog/world/contracts, explicit ports/TLS/process ownership and Windows results | Build-scoped host paths exist; no local world/runtime artifacts were present at audit start | Assemble the candidate only after its inputs are available; add focused target runner and explicit contract-index selection | V0-V4 input/contract/server gates, then V5 Windows login/rendering/gameplay/reconnect/two-client checks; document native skips and preserve existing defaults/state |

## Next integration sequence

The [Windows staging milestone](FRONTIER_3693609_STAGING.md) now supplies the
exact native profile, target docking/feature profiles, copied client stage and
an [independent actual-stage receipt](client-builds/E6C7mc-Stillness-3693609/staging-receipt.json).
G08's baseline file-stage/trust work is implemented and verified; native client
execution and the ten deferred optional adapters still need acceptance. The
CA was added only after explicit user authorization, preserving existing roots.
The [catalog/world milestone](FRONTIER_3693609_WORLD.md) now implements the
G04/G05 data foundation: exact target catalogs, an explicit 3551616 FSD world,
a fresh attested seed and an isolated Windows runtime. All supplied world wire
fields pass the actual target readers, and startup/TLS/restart checks pass.
G12's server-store isolation is established. Subsequent
[native validation](FRONTIER_3693609_NATIVE_VALIDATION.md) establishes human
login and the imported UR7-5FN space scene after exact-target Destiny and shared
gateway adaptations. Economy, voxel mining and progression remain disabled.
G06/G09/G10/G11 still contain unported protocol, capability, gameplay and chain
boundaries. The original work sequence below is retained as historical scope,
not a list of current blockers.

1. Finish source/archive/static receipts and expose the actual target layout to
   discovery and contract tooling. Discovery must not claim absent world data.
2. Recover handshake and wallet evidence, register the exact identity, and add
   a focused 3693609 runner with target-derived assertions. Retain capability
   gates until the corresponding domain evidence passes.
3. Export target public/internal contracts and catalog data independently from
   world extraction. Resolve descriptor failures and dependency closure before
   treating the output as full protocol evidence.
4. Derive the target native stage and establish the selected world artifact in
   parallel. Compose verified geography with target catalogs using explicit
   source/target identities and crosswalks.
5. Port protocol/gameplay domains and assemble the isolated candidate; native
   Windows acceptance and any later promotion remain separate milestones.

After compiling TypeScript tools, the initial read-only discovery/contract
commands use the supplied installation explicitly:

```powershell
npm run frontier:discover -- --client-root 'D:\carbonengine-stuff_EF\EveJS-Frontier\clientbuilds\E6C7mc-Stillness-3693609' --build 3693609
npm run frontier:contracts -- --client-root 'D:\carbonengine-stuff_EF\EveJS-Frontier\clientbuilds\E6C7mc-Stillness-3693609' --build 3693609 --dry-run
```

Contract `--dry-run` checks selection and archive availability; it does not
decode descriptors or prove descriptor completeness. The full contract export
requires compatible CPython 3.12 and protobuf dependencies. Omitting `--dry-run`
now produces full and public descriptor sets with complete dependency checks;
any descriptor failure or ambiguous selected ZIP member rejects the export.
The existing full
static extraction command should continue rejecting this layout until an
explicit catalog/world composition implementation exists.
