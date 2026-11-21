# Port Stillness 3712181 into the 3693609 worktree

Revised 2026-11-18 against branch `3693609`, HEAD `3dbd7af` and the current working files. The target installation is `G:\Codex\EveJSFrontierstuff\3693609\clientbuilds\EF-3712181\stillness`. Run repository commands from `G:\Codex\EveJSFrontierstuff\3693609`.

**First milestone:** make discovery return the supplied installation, export its complete contracts and register `frontier-3712181`. In parallel, locate the verified 3551616 geography import used by the previous port. The first playable milestone is a fresh 3712181 Windows login into UR7-5FN, with the pilot's ship present and moving correctly.

## Starting point

The 3693609 port is the immediate implementation baseline. Its recorded Windows run reached human login, the imported space scene, Reiver construction, restoration and boarding, ordinary acceleration and stop, 216 m³ cargo display and Weapon Receiver power toggling. Warp, structural INSTALL and native partial-stack moves remained open. Custom strafe was disabled following a movement jump. In the server registry, 3693609 enables the shared public gateway. Economy, voxel mining and progression still select 3640684 only. These give the new port specific regressions to reproduce and a separate backlog of unfinished features. [Native validation](FRONTIER_3693609_NATIVE_VALIDATION.md) · [Flight, inventory and fitting](FRONTIER_3693609_FLIGHT_INVENTORY_FITTING.md) · [Capability registry](../server/src/config/clientBuildProfiles.ts)

The prior receipts were produced in another checkout. Here, the working discovery code requires `mapObjects.db`, while HEAD makes that file optional. Running discovery with the explicit 3712181 Stillness path currently fails at that check. The working contract exporter selects public descriptors only, and the working Windows staging helpers differ from the committed 3693609 copy-verification and adapter paths. Integrate those differences with the in-progress pure Python reader and tooling edits before using the runners for acceptance. [Discovery](../tools/frontier-static/lib/frontier-client-discovery.mts) · [Contract exporter](../tools/frontier-contracts/dump_frontier_contracts.py)

## Evidence from the supplied installation

| Checked input | Result and implication |
| --- | --- |
| Identity and cache | `start.ini` gives build/sync **3712181**, version **20.04**, `FRONTIER`, region `ccp`, branch `//frontier/cycle-7`. Resolve `index_stillness.txt` and `ResFiles` under **EF-3712181**. Its Utopia sibling is 3366068. The old EF-3693609 cache lacks 22 of the target's static payloads. |
| Handshake and wallet | CPython 3.12 inspection of the target bytecode finds MachoNet **489** and handshake birthday **170472**. The wallet service consumes the Sui signer/provider and zkLogin messenger. Verify session binding, signing and chain execution in the candidate runtime. |
| Installed files | All **437** Stillness app-index entries match installed size and MD5. All **120** indexed static resources match size and MD5 in the target cache. The latter check covers the static subset of the **49,077** indexed resource paths. |
| Resources vs 3693609 | The same 49,077 logical paths occur in both resource indexes. **33** indexed payloads changed: **22** static, **10** localization and **1** audio. The changed static inputs include types, type Dogma, effects, traits, recipe facilities/inputs/outputs, property derivation, skins and dbuffs. Creation tables, dungeon/ecosystem definitions and the collision bundle have matching input hashes. |
| Geography | Neither the installed files nor the app index contain `bin64/staticdata/mapObjects.db`. The resource index lacks the packaged system geography and landscape placement tables. Continue the server-fed map and separate donor workflow. |
| Client code | Python DLL file version **3.12.9**, bytecode magic `cb0d0d0a`. The archive contains **12,349 occurrences**, **12,344 distinct names**, **949 protobuf modules** and five duplicate names with differing payloads. Nine names were added and none removed. Four concern remote repair and its HUD, four concern neotype catalog/craft validation, and one is a map-view test. Check the consuming code for changes in existing modules too. |
| Native components | `blue.pyd`, the executable and `_destiny.pyd` have new hashes. Carbon lists Destiny `v3.6.1-3-g424300e` and Trinity `v8.0.0-hotfix.1-0-gb4e0b478`. Recheck the initial space scene, native motion and renderer on Windows. |

**Protocol comparison.** All 949 packaged protobuf modules decoded in both archives. Matching descriptor names produced byte-identical deterministic serializations across 747 internal EVE, 190 public and 12 Google descriptors. This supports reusing the shared schema with a target-specific export and routing tests. Macho RPC, Destiny stream layout and Universe FlatBuffers have separate compatibility checks.

**Python comparison.** After removing each 16-byte bytecode header, 65 shared module names have changed marshal payloads. Prioritize the changed consumers in Digital Chemistry, Creation, skillshot/HUD, inventory, berthing, navigation, chat, smart assemblies and roaming traders. The Sui wallet/provider and signer payloads match the baseline. Pin the full target file hashes for staging even when only the header changed.

Selected SHA-256 values for the target, relative to `clientbuilds/EF-3712181`:

| Input | SHA-256 |
| --- | --- |
| `index_stillness.txt` | `b020d359896fadb9f692cfc14962a7efaf9ce61ac498708f43246a2cd61669a0` |
| `stillness/start.ini` | `c8948344e85f254d8ebfaac6be2452cef0dd7df2e61defcc46434edec8a68b73` |
| `stillness/code.ccp` | `d76a534b1a1f953ffe21aa078467f8ae1434ab29ef4efb5b7971b92065c3c228` |
| `stillness/resfileindex.txt` | `f67c0390847c1136a4ffa153d388d763985d4c2a1fffceb33aa0e6f11f3842b8` |
| `stillness/manifest.dat` | `a9de7953160d20fa7cfdceddec61ff5f9550715d24a4ae562fceadac2fb3d0fa` |
| `stillness/bin64/blue.pyd` | `40383b6e6e4a9a69b44052160d86737b3365ea6d2dad236296c72e51e8be9d8b` |
| `stillness/bin64/_destiny.pyd` | `1162fa4430662a67fd14aa6c9eecdd861a571a5bf202b3f0bb20c935ee33e46f` |
| `stillness/bin64/bundle.collision` | `46efc59bf7c39206e00547413f6e5d6c78846e009b437eb87379b02df4190c20` |

## Implementation sequence

1. **Discover the install and register its identity.** Restore geography-independent discovery in the TypeScript source while retaining checks for build, channel and the required installed files. Rebuild the emitted tools. Use the existing source inspector on both local archives, preserving duplicate occurrences. Produce the manifest, archive inventory, complete descriptor set and dependency-closed public export under 3712181-specific paths. Add the audited identity, birthday, Sui consumer evidence and feature observations to `server/src/config/clientBuildCatalog.json`. Exercise host and direct Windows launch arguments. Exit when `frontier:discover` resolves this exact cache, the host resolves `frontier-3712181`, and a conflicting build or cache fails. [Source inspector](../tools/frontier-contracts/inspect_frontier_source.py) · [3693609 contract receipt](client-builds/E6C7mc-Stillness-3693609/contract-receipt.json)

2. **Prepare a Windows stage.** Use a copied cache and a worktree-owned stage at `_local/frontier-client-stage/3712181`. Bind its marker to the target channel, archive, executable, native modules and source hashes. Reassess the supported local client configuration, certificate trust, docking/feature settings, XMPP port and strafe policy against this build. Make staged changes reversible and preserve certificate and manifest verification. Exit when source files still hash correctly, mismatched inputs reject, repeat staging gives the same result, restore recovers the originals and the staged client trusts the local server. Record native launch separately from file verification.

3. **Export target catalogs and compose the world.** Adapt the geography-independent catalog exporter behind `frontier:catalogs-3693609` to take an exact target profile. Verify each binary and loader or pure-reader layout against the target inputs. Use matching hashes to reuse verified decoding work. Decode the 22 changed resources, compare normalized rows by ID, and recheck localized names, Reiver fitting requirements, recipe inputs/outputs and Dogma references. The current standalone reader reports 101 named layouts and seven physical-only views on 3693609. Recheck coverage on 3712181 and record unresolved fields wherever a consumer needs their meaning. [Catalog exporter](../tools/frontier-static/export_frontier_catalogs_3693609.py) · [Reader coverage](client-builds/E6C7mc-Stillness-3693609/README.md)

   Carry forward the selected **3551616 FSD** geography. The prior import, composed world and generated seed are absent at the documented paths in this worktree. Recover the source import against the existing receipt, or regenerate it from the exact donor installation. This dependency affects the full world and live scene. Discovery, contracts, staging and target catalog work can proceed immediately. Build a new `3551616-fsd-for-3712181-v1` composition with target metadata, rechecking the 17 used type mappings, positions, parent IDs, reciprocal gates, bootstrap references and radii. Preserve the distinction between dungeon definitions and actual site placements. Validate all 24,026 donor systems through the unmodified target Universe reader and a fresh generated seed. [Donor import](FRONTIER_3551616_DONOR_IMPORT.md) · [World conversion and prior acceptance criteria](FRONTIER_3693609_WORLD.md)

4. **Validate transport and the first scene.** Compare complete protobuf descriptors and dependencies, remote call shapes, Macho handshake and Universe FlatBuffers. Verify request, response, error and notice fixtures, ownership checks and reconnect behavior against the target. Admit the shared gateway for 3712181 after those tests pass. Recheck the 3693609 bootstrap ordering from `GetFormations` through ballpark readiness, `AddBalls2` and `SetState` against the new Destiny library. Capture a Windows login showing the ego ship, HUD, imported planet and current-system detail in UR7-5FN. Exercise acceleration, stop and turns, and verify the client/server strafe policy together. [Gateway implementation baseline](FRONTIER_3693609_IMPLEMENTATION.md) · [Native scene and movement baseline](FRONTIER_3693609_NATIVE_VALIDATION.md)

5. **Carry gameplay forward by feature.** Audit both the capability registry and direct 3693609/3640684 conditionals. Port and test the target-supported behaviors below. Record each result as offline, native or pending.

   | Area | First acceptance checks |
   | --- | --- |
   | Creation, inventory and fitting | Build, restore and board a Reiver. Verify target-derived capacity, fuel use, receiver power toggles, partial-stack moves and structural INSTALL through the native UI and after restart. |
   | Combat, industry and economy | Trace new remote-repair targeting, effects and HUD feedback from the client to the responsible service. Verify supported repair behavior with two pilots. Exercise affected Dogma, chemistry, production recipes, item debits/credits, cancellation and duplicate requests against target catalogs. |
   | Flight, discovery and resources | Check warp speed, fuel/capacitor and arrival clearance, gate travel and docking/refuel. Validate scans, map reveals, voxel extraction and scoop accounting where the world has verified placements. |
   | Progression, structures and chain | Validate shell/crown/medical flows, trade and claims, Smart Assembly ownership, storage, industry, network energy and gate operations. Verify Sui/dApp identity, signing, confirmation and recovery in the selected local world. |

6. **Run acceptance in an isolated runtime.** Put contracts, catalogs and stages under their respective `_local/frontier-{contracts,catalogs,client-stage}/3712181` directories. Give the world, seed, mutable SQLite store, settings and logs their own target paths. Bind runtime ownership to the world and seed hashes and select available loopback ports. Add a focused 3712181 runner, set `EVEJS_FRONTIER_CONTRACT_INDEX` to the target export, and retain the 3693609 runner as a regression check. Run typecheck/build, affected discovery/host/staging tests, target contract and data fixtures, then native Windows acceptance including a second client, disconnect/reconnect, server restart and rollback to the previous profile. Publish the feature results and remaining gaps before considering a default change.

## Reproducing the first milestone

The source inspector works directly with the supplied path. These commands write build-specific research outputs during implementation.

```powershell
$client = 'G:\Codex\EveJSFrontierstuff\3693609\clientbuilds\EF-3712181\stillness'
& .\_local\frontier-python312\Scripts\python.exe -I -B tools/frontier-contracts/inspect_frontier_source.py `
  --client-root $client --out _local/frontier-evidence/3712181/source-manifest.json `
  --inventory-out _local/frontier-evidence/3712181/archive-inventory.json
```

After reconciling discovery and the full descriptor exporter in step 1, use the normal CLI entry points:

```powershell
npm run build:tools
npm run frontier:discover -- --build 3712181 --client-root "$client" --json
npm run frontier:contracts -- --build 3712181 --client-root "$client"
```

The planning checks establish the source identity, resource differences and the current discovery failure. Implementation, the target world build and native Windows acceptance are pending.
