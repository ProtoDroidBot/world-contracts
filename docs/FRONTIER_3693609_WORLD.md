# Build 3693609 catalogs and isolated 3551616 FSD world

Recorded 2026-11-12. This candidate uses the **3693609 executable and catalogs**
with the explicitly selected **3551616 FSD geography**. Its source profile is
`3551616-fsd-for-3693609-v1`; it does not relabel the older geography as retail
3693609 data. The [donor import](FRONTIER_3551616_DONOR_IMPORT.md) and
[Windows client stage](FRONTIER_3693609_STAGING.md) remain separate artifacts.

## Catalog export

`_local/frontier-catalogs/3693609` contains 27 normalized catalog tables,
108 complete native root exports, all 120 indexed static payloads, English
localization and the exact target collision bundle. There are 258 attested
output files. Required inputs are checked against their selected resource/app
indexes and installed native loaders before decoding; source hashes match
before and after export. Independent repeat exports are byte-identical.

The target includes 33,092 type rows, 1,465 groups, 48 categories, 396 dungeon
templates, 35 ecosystems, 188 recipes and nine recipe facilities. Native
Frontier industry tables remain distinct from EVE activities-based blueprints.
Exporting definitions does not enable their gameplay implementations.

The [catalog receipt](client-builds/E6C7mc-Stillness-3693609/catalog-receipt.json)
records output counts and hashes. Catalog manifest SHA-256:

```text
6c420e19e271c685fb67892aac59906bf62f88f9c6768ad27a17614810f3a867
```

## Named world conversion

The world is `_local/frontier-worlds/3551616-for-3693609/candidate/world.json`.
It contains 274 regions, 2,163 constellations, 24,026 systems and primary stars,
83,130 planets, 148,167 moons, 415,650 Lagrange points, 7,072 reciprocal gates
and 103 FSD stations. Authored coordinates, IDs and topology are retained.
Seventeen used type IDs have an exact source/target group and graphic
crosswalk, with target category and radius metadata pinned separately.

The conversion policy declares the donor's missing fields:

- A system with one primary and no authored star position receives a local
  primary origin. A missing planetary host is that sole primary. Ambiguous
  stellar populations reject this rule.
- Nested moons inherit their containing planet and system. Missing display
  ordinals use sorted source moon IDs, without changing their identities.
- Lagrange indices are derived only when
  `pointID = planetID + 360000000 + index * 10000000`, with index 1–5, and all
  five positions pass the corresponding source geometry checks. Target types
  are `88162 + index`.
- Missing station radii and server scene marker/gate radii use the exact
  target type metadata. Universe schema 14 has no stargate radius slot.
- The three infinite source stellar masses remain in the raw donor receipt;
  they are not fabricated into finite world mass values.

SQLite, the conflicting location cache, legacy binary geography and donor
landscape placements are excluded. Target dungeon/ecosystem definitions are
retained, while active landscape sites and asteroid placements are empty.
This candidate makes no native landscape or full stellar-population claim.

The registered [world profile](../server/src/services/frontier/explorationWorld3693609Profile.json)
pins the source receipts, target proof and conversion rules. A repeated full
conversion produced an identical 244,546,107-byte world file.

World SHA-256:

```text
701e3405b86c5e797974c44ee0ba40e572e08aded4a2b713a9aa4d892cf81544
```

Typed world revision:

```text
a255638a8765646e40d011fc037b5edc38aa62f189a7564d34b0d6aff4de0156
```

## Fresh seed and isolated runtime

The explicit snapshot and generated seed are under
`_local/frontier-runtime-data/3693609-3551616/{snapshot,generated}`. The fresh
seed has 155 attested JSON files, 670,973 celestials and the exact target
collision asset. No mutable store is copied into it. Inherited world-specific
authorities and placements are emptied; target definitions and separately
identified repository policies remain available. Ten foreign catalog home
references are explicitly unbound. Local test accounts start at donor system
30000004, station 64000001, corporation 1000442; all bootstrap types exist in
the target catalog.

The [independent seed receipt](client-builds/E6C7mc-Stillness-3693609/runtime-data-validation-receipt.json)
verifies all 40 snapshot files, 155 generated files, 27 target catalogs, every
celestial's coordinates/type/parent/name, all gates and stations, bootstrap
references and collision bytes. Final generated manifest SHA-256:

```text
761473cb9af59430f0bb076bbdbbc4409383d1547e9381ecbc774325c6238937
```

The runtime launcher copies the attested seed and collision asset into a
new store. Its default directory is:

```text
_local/frontier-worlds/3551616-for-3693609/runtimes/a255638a8765646e-761473cb9af59430/
```

The ownership marker binds both complete world and seed hashes. Changed
seeds receive a separate default directory; reused stores retain their durable
state. Paths overlapping retail inputs, client stages, imports, catalogs,
snapshots, existing stores or the selected world directory reject. Config,
SQLite, exploration state, logs, chat and TLS files are runtime-local. The six
network listeners use loopback and default ports 28600–28605. Windows shutdown
uses owned-process IPC to invoke the server's existing flush hooks.

## Commands

Compile the repository before invoking emitted tools:

```powershell
npm run build
npm run frontier:catalogs-3693609 -- --client-root clientbuilds/E6C7mc-Stillness-3693609 --force
```

To rebuild the world into fresh output files using the registered profile:

```powershell
& '_local/frontier-python312/Scripts/python.exe' -I -B tools/frontier-static/build-3693609-world.py --import-dir _local/frontier-imports/3551616-for-3693609 --catalog _local/frontier-catalogs/3693609 --out NEW_WORLD.json --report NEW_WORLD_REPORT.json --starter-system 30000004
npm run frontier:seed-3693609 -- --world NEW_WORLD.json --catalog _local/frontier-catalogs/3693609 --snapshot NEW_SNAPSHOT_DIRECTORY --out NEW_GENERATED_DIRECTORY
```

Existing source outputs are not overwritten implicitly. With the prepared
candidate, runtime commands are:

```powershell
npm run frontier:runtime-3693609 -- --mode validate
npm run frontier:runtime-3693609 -- --mode restart-check
npm run frontier:runtime-3693609 -- --mode smoke
npm run frontier:runtime-3693609 -- --mode serve
```

Use `--runtime-root`, `--world`, `--generated` and `--port-base` for explicitly
selected alternatives. `validate` exports all detail wire pages; the
[target-reader receipt](client-builds/E6C7mc-Stillness-3693609/world-wire-receipt.json)
checks all 24,026 systems, 47 pages and 11,024,196 supplied fields through the
unmodified 3693609 generated readers, with unique source-system coverage.

## Runtime verification

The [final runtime receipt](client-builds/E6C7mc-Stillness-3693609/runtime-receipt.json)
binds the final world, catalog and seed hashes to the native Windows results.
All 702,174 geometry comparisons pass. A second process retains the SQLite
receipt and exploration knowledge; an explicit duplicate visit emits zero
new notices. The production server answers all six loopback listeners, a
48-byte game handshake, authorized gateway HTTP/2 TLS and XMPP TLS, and HTTP
200 from the status endpoint. Owned IPC shutdown exits zero, flushes state,
closes every listener and releases the lease. The runtime is left stopped.

The data checks pass under the restricted environment. The first startup probe
timed out there; the final production smoke and persistence checks run under
native Windows execution. Thirty-six relevant Node tests and sixteen focused
Python tests pass. The historical canonical-runtime tests use their isolated
store harness, with Windows junction fixtures replacing privileged symlinks.
Repository type checking and build pass.

At this data-only milestone, the public gateway, economy, voxel-mining and
progression capability gates were disabled. Subsequent
[native validation](FRONTIER_3693609_NATIVE_VALIDATION.md) enables the exact
target shared gateway and establishes login and the UR7-5FN space scene.
Economy, voxel-mining and progression remain disabled; broader gameplay and
chain/dApp acceptance remain open.
