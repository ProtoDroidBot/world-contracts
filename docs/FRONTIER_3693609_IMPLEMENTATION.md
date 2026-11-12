# Build 3693609 implementation record

Recorded 2026-11-12. Implementation milestones against branch `3693609`,
starting commit `8494f9e322f37a51d2d6e5444799fbbdc2fded9c`.

The supplied base is `clientbuilds/E6C7mc-Stillness-3693609/stillness`, with its
sibling `ResFiles` cache and parent `index_stillness.txt`. This checkout uses
`D:\carbonengine-stuff_EF\EveJS-Frontier`; the original plan's `G:` paths are
historical planning evidence. The [port plan](FRONTIER_BUILD_3693609_PORT_PLAN.md)
and [gap register](FRONTIER_3693609_GAPS.md) remain the implementation scope.

## First implemented milestone

- Installation discovery recognizes the real layout without requiring
  `mapObjects.db`. Discovery records available geography/collision paths;
  full static extraction still rejects missing required geography explicitly.
- Source inspection records selected installation/native/CA hashes, every ZIP
  occurrence, all 120 indexed static payloads and target-derived handshake and
  wallet evidence. Inspection reads constants without executing client modules.
- Contract export reads all 949 packaged protobuf descriptors, validates their
  complete dependency/type closure, and publishes full and public snapshots.
  Requested differing duplicate ZIP entries and descriptor failures reject.
- Export uses isolated external CPython 3.12 with installed protobuf, without
  importing client packages or loading native client modules. A failed output
  publication restores the prior snapshot, or retains its named backup if
  filesystem failure also prevents rollback.
- `frontier-3693609` is selectable in the runtime catalog and host workflow.
  Direct Windows server selection now uses exact catalog identity for both
  Sui and EVM profiles, rejects conflicting identity settings, and preserves
  the separate EVM bridge preparation condition.
- The target profile explicitly supplies its recovered birthday. Historical
  profiles without birthday receipts retain operator configuration. Profile
  snapshots identify the target birthday's source as `profile`.
- `npm run test:frontier-3693609` checks actual installation/export receipts,
  identity propagation, mismatch rejection, isolated saved state, discovery,
  and exporter failure paths. Missing target contract selection fails the run.

No target gameplay capability is enabled by registration. All 22 scoped domain
observations remain `U` until their feature audit is completed; the independently
verified wallet protocol is Sui. Existing build defaults and conventional EVE
configuration remain unchanged. This first milestone changed no retail client
files, player store, selected world, chain deployment or system certificate trust.
The subsequent staging milestone below records the explicitly authorized CA import.

## Target evidence

| Item | Verified result |
| --- | --- |
| Identity | Build/sync 3693609, version 20.04, Stillness, `cycle-7`, `//frontier/cycle-7`, region `ccp`, app `FRONTIER` |
| MachoNet | 489, literal assignment in `eveMachoNetVersion.pyc` |
| Handshake birthday | 170472, literal assignment in `GPS.pyc` |
| Wallet | Consuming Sui service/provider/signer imports and supported signing methods |
| Archive | 12,340 occurrences, 12,335 distinct names, every occurrence CRC/hash checked |
| Static cache | 120/120 indexed static payloads present and matching MD5/size |
| Protobuf | 949 complete descriptors: 747 internal, 190 public, 12 Google; public dependency closure contains 194 descriptors |
| Scoped module inventory | 291 consuming modules in the exporter's declared prefixes |
| Determinism | Two source inventories/manifests and two contract exports agree byte for byte; contract timestamps excluded |
| Full descriptor SHA-256 | `0b431e1b2a2016a19d5239adf48ed3af2eae63b8a13db42ceafcf0c444587c06` |

The [source manifest](client-builds/E6C7mc-Stillness-3693609/source-manifest.json),
[contract receipt](client-builds/E6C7mc-Stillness-3693609/contract-receipt.json)
and [source reproduction notes](client-builds/E6C7mc-Stillness-3693609/README.md)
contain the detailed receipts. Large generated outputs remain build-scoped:

```text
_local/frontier-evidence/3693609/archive-inventory.json
_local/frontier-contracts/3693609/frontier-contract-manifest.json
_local/frontier-contracts/3693609/frontier-contract-index.json
_local/frontier-contracts/3693609/frontier-protos.{pb,json}
_local/frontier-contracts/3693609/frontier-public-protos.{pb,json}
_local/frontier-contracts/3693609/frontier-client-modules.json
```

Five names have differing duplicate payloads: `const.pyc`,
`eveLocalization/__init__.pyc`, and `more_itertools/{__init__,more,recipes}.pyc`.
The actual client-loader selection remains unresolved. Used handshake/wallet
members and exported protobuf members are unambiguous; this does not resolve
duplicates for native loaders or future staging adapters.

The static comparison against saved 3640684 receipts finds eight additions,
two removals, 48 changed payload hashes and 64 unchanged hashes. Of 30 saved
baseline module receipts, 29 have changed bytes and `const.pyc` is ambiguous.
Complete baseline archives/descriptors are unavailable here, so these are
explicitly scoped comparisons rather than full semantic equivalence.

The target adds `tenant_wide` boolean field 7 to `eve_public.Notice.TargetGroup`.
The other 20 bundled shared type shapes and all 37 bundled economy message
summaries match. Existing strict notice authorization rejects the unsupported
target field. These summary comparisons do not establish descriptor options,
internal contracts, authorization, stream behavior or runtime compatibility;
the 3640684 capability gates remain unchanged.

## Reproduce this milestone

Node 24.20.0 x64 and CPython 3.12.10 x64 were used. All pinned submodule
checkouts already matched the plan: builder-scaffold `db01a7a`, world-contracts
`5c213af`, smart-assembly-control `9c37a1e`. The default Python here is 3.14.7,
so commands use the 3.12 interpreter explicitly.

After installing the README's locked root/server dependencies and compiling:

```powershell
$python312 = 'C:\Users\sebor\AppData\Local\Programs\Python\Python312\python.exe'
& $python312 -m venv _local/frontier-contract-python312
& _local/frontier-contract-python312/Scripts/python.exe -m pip install protobuf==6.33.5
$env:EVEJS_FRONTIER_PYTHON312 = (Resolve-Path _local/frontier-contract-python312/Scripts/python.exe).Path

npm run frontier:discover -- --build 3693609 --client-root clientbuilds/E6C7mc-Stillness-3693609 --json
npm run frontier:contracts -- --build 3693609 --client-root clientbuilds/E6C7mc-Stillness-3693609
# To deliberately regenerate an existing exporter-owned contract snapshot, add --force.

$env:EVEJS_FRONTIER_CONTRACT_INDEX = (Resolve-Path _local/frontier-contracts/3693609/frontier-contract-index.json).Path
npm run test:frontier-3693609
```

Use `FRONTIER_3693609_CLIENT_ROOT` to override the actual-installation test's
default parent directory. It must contain the recorded `stillness` source and
matching cache. The test fingerprints supplied inputs, so a different source
cannot silently pass as this candidate.

## First milestone validation and remaining gates

| Check | Result |
| --- | --- |
| `npm run typecheck` | All four TypeScript projects pass |
| `npm run build` | Server, tools, browser and test emission pass |
| `npm run test:frontier-3693609` with the actual target index | 59 Node checks pass, one platform skip; both six-test Python suites pass |
| `npm run test:frontier-static` | 71 pass, one skip for the absent local 3502403 SDE |
| Windows client/runtime Node regression files | 21 pass, zero skips, using native Python 3.12 explicitly |
| `npm run test:frontier-host` | 93 pass, 23 platform skips, one host ACL failure described below |
| Client patcher Python regression suite | 253 run; three failures, three errors, 32 skips; unresolved baseline fixture/host issues described below |
| `git diff --check` | Pass |

Windows filesystem/symlink checks required execution outside the desktop
sandbox; sandboxed attempts raised `EPERM` even in disposable workspace paths.
The remaining host-suite failure is portable TLS test setup: Windows `Set-Acl`
reports missing `SeSecurityPrivilege` for the disposable key's ACL operation.
No certificate trust or production TLS behavior was changed to bypass it.

The Python patcher suite was run with the installed 3.12 executable rather
than the package script's unprepared `_local/frontier-python312` environment.
Its remaining issues are the existing 3502403 industry-storage/map upgrade
fixtures omitting the required asteroid-scale adapter state, plus a native-cache
file-symlink test lacking Windows symlink privilege. Production patcher code
and those Python fixtures are unchanged by this milestone. These failures
remain open; the broad Windows suite is not reported as passing.

Eight stale Windows Node fixture failures were corrected without changing
production staging behavior: disposable runtime repos now contain the catalog,
stage markers declare `sourceSync`, and the unsigned-executable rejection test
supplies isolated prerequisite certificate files. These requirements were
already present in the starting revision's production scripts.

Build/type checking and the first milestone's focused checks are implementation
verification. The subsequent Windows file-stage and trust checks are recorded
below. Native client login, rendering, gameplay, restart and two-client
acceptance have not started. Linux/Wine runtime acceptance is not claimed.

The installation does not contain `mapObjects.db` or indexed geography and
landscape resources. Neither documented selected world export is established
locally. The user has since selected the adjacent 3551616 installation as the
universe donor. Its [source import](FRONTIER_3551616_DONOR_IMPORT.md) preserves
the FSD geography and separately attributed SQLite/landscape inputs. Target
catalog-only extraction and a verified world composition remain the next
integration work; required geography is never replaced by empty tables.

## Second milestone: native profile and isolated Windows staging

The [Windows staging record](FRONTIER_3693609_STAGING.md) and
[actual-stage receipt](client-builds/E6C7mc-Stillness-3693609/staging-receipt.json)
cover the completed file-stage milestone. The PE profile was derived from the
actual target's string references, unwind bounds and verifier/result-consumer
control flow. Target-specific docking/feature profiles modify three unique
archive members; optional older adapters remain explicitly deferred.

The candidate at `_local/frontier-client-stage/3693609` has a copied cache.
Independent verification compared every byte of all 56,945 cache files and
checked 437 installed files, indexed MD5/size, file identities, archive
occurrences, native PE spans/checksum, manifest trailer, executable signature
and local TLS chains. Retail inputs remain unchanged. Patch/check/repeat and
disposable-copy restore/tamper rejection pass. The ordinary Windows stage
command now succeeds with the local CA trusted after explicit user approval;
all 49 previous trust entries were preserved.

Staging now rejects interrupted negative Robocopy results, uses a worktree-local
default and copied cache for 3693609, records `sourceSync: null`, and pins the
target's exact identity and eight source receipts. `--skip-root-trust` supports
file-only preparation while keeping the native launch trust requirement.
Fresh native certificate-store reads prevent stale post-import provider results.

P3 catalog/world composition, P4 wire adapters, P5 gameplay/custom adapters and
P6 runtime/native acceptance remain open. A live TLS connection and native
client launch have not been tested. The broad 3640684 gameplay suite and
generated-data 3693609 server suite have not been used as target acceptance.

## Selected universe donor import

At the user's request, the [3551616 universe source](FRONTIER_3551616_DONOR_IMPORT.md)
was imported into `_local/frontier-imports/3551616-for-3693609`. Its 39 outputs
preserve five internally consistent FSD geography/topology tables and twenty
associated catalogs, with incompatible location-cache, SQLite, landscape and
legacy binary data retained as separate source sidecars. All source receipts
match before and after export.

The imported source includes 24,026 systems, 83,130 planets, 148,167 moons,
415,650 Lagrange points, 7,072 gates and 103 FSD stations. Missing source
coordinates, radii and stellar-host metadata remain explicit. This completes
the requested source import; P3's target-catalog conversion and runtime world
composition remain open, with no running-world activation.

## Catalog export and isolated runtime world

The subsequent [catalog/world milestone](FRONTIER_3693609_WORLD.md) completes
the catalog, world conversion and isolated server-store foundation. It exports
27 normalized 3693609 catalog tables plus complete native/raw input receipts,
and builds the explicitly named `3551616-fsd-for-3693609-v1` world. Missing donor
fields use declared, validated conversion rules; SQLite, location-cache and
landscape identities do not enter through numeric-ID fallback.

The generated seed and collision asset are independently attested. The final
Windows runtime copies that seed into its own store, binds durable state to the
world revision and retains exact target catalog identity. Geometry checks,
pagination, independent-process restart, 47 full world wire pages through the
unmodified target readers, and six production loopback listeners/TLS/handshake
checks pass. Shutdown flushes state, releases the lease and closes the listeners.
See the [runtime receipt](client-builds/E6C7mc-Stillness-3693609/runtime-receipt.json).

The runtime was stopped after that verification. That milestone did not enable
the public gateway, economy, voxel-mining or progression capability gates.
The subsequent [native validation record](FRONTIER_3693609_NATIVE_VALIDATION.md)
documents target shared gateway support, human login and the rendered UR7-5FN
space scene. Broader gameplay and chain/dApp acceptance remain open.
