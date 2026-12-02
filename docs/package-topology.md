# Package topology and deployment identity

EveJS localnet publishes both package families on the same Sui chain. The legacy game stack uses `world`, the `world_gate` and `world_turret` assembly packages, and ten feature packages for its Smart Assembly and dApp calls. The 0607 SDK uses separately published `core`, `character`, `metadata`, `creation`, `variant`, `power`, `inventory`, `generic_module`, and `killmail` packages. Each family has its own Object Registry, Admin ACL, and package addresses. An object ID derived using one family's registry and key type applies only in that family.

## Localnet entry points

| Command or artifact | Purpose |
| --- | --- |
| `./FrontierWorld.ps1 up -Build 3712181` from EveJS | Deploy both families with efctl, configure the legacy game world, seed test resources, and synchronize EveJS and the dApp. |
| `pnpm deploy-world localnet` | efctl's publish step on a running localnet. It invokes `scripts/deploy-world.sh` for the 0607 packages, then publishes the legacy game and feature packages. |
| `pnpm configure-world localnet` and `pnpm create-test-resources localnet` | Configure legacy sponsors, gates, fuel, and energy, then create the legacy test resources. |
| `deployments/localnet/world.json` and `deployments/localnet/Pub.localnet.toml` | 0607 SDK deployment and Move publication metadata, including package call addresses, type origins, and shared object identities. |
| `deployments/localnet/extracted-object-ids.json`, `deployments/localnet/world-features.v1.json`, and `contracts/world/Pub.localnet.toml` | Legacy game and feature deployment metadata consumed by EveJS and the Smart Assembly dApp. |
| `bash scripts/deploy-world.sh localnet` and `bash scripts/deploy-currency.sh localnet` | Publish the modular deployment and, optionally, its EVE currency on a running localnet. |

The combined publish starts a fresh deployment. Existing objects remain on-chain under their original deployment identities. Use chain-specific manifests from the same publication when configuring a consumer.

For builder-scaffold scripts that need the legacy seed IDs, copy `config/legacy-test-resources.json` to the scaffold's `test-resources.json`. The root `test-resources.json` supplies the 0607 SDK's seed IDs.

## Legacy game package map

Runtime callers use a feature's configured call-package ID. Object derivation and type checks use its stable type-origin ID.

| Package directory | Runtime module | Direct local dependencies | Manifest fields |
| --- | --- | --- | --- |
| `contracts/world` | Base world modules such as `character`, `assembly`, `network_node`, and `storage_unit` | None | `world.packageId`, `world.objectRegistryId`, `world.adminAclId` |
| `contracts/world_gate` | `gate` | `world` | `world.gate.packageId`, `world.gate.typeOrigin` |
| `contracts/world_turret` | `turret` | `world` | `world.turret.packageId`, `world.turret.typeOrigin` |
| `contracts/world_npc` | `npc` | `world` | `packageId`, `typeOrigin`, `npcRegistryId` |
| `contracts/world_assembly_access` | `assembly_access` | `world`, `world_npc` | `accessPackageId`, `accessTypeOrigin`, `accessRegistryId` |
| `contracts/world_catapult` | `catapult` | `world`, `world_gate` | `catapultPackageId`, `catapultTypeOrigin`, `catapultRegistryId` |
| `contracts/world_smart_industry` | `smart_industry` | `world` | `industryPackageId`, `industryTypeOrigin`, `industryRegistryId` |
| `contracts/world_transponder` | `transponder` | `world`, `world_npc` | `transponderPackageId`, `transponderTypeOrigin`, `transponderRegistryId` |
| `contracts/world_action_queue` | `action_queue` | `world` | `actionPackageId`, `actionTypeOrigin`, `actionRegistryId` |
| `contracts/world_industry_actions` | `industry_actions` | `world`, `world_action_queue`, `world_smart_industry` | `industryActionsPackageId`, `industryActionsTypeOrigin`, `industryActionsRegistryId` |
| `contracts/world_logistics_actions` | `logistics_actions` | `world`, `world_action_queue` | `logisticsPackageId`, `logisticsTypeOrigin`, `logisticsRegistryId` |
| `contracts/world_infrastructure_actions` | `infrastructure_actions` | `world`, `world_action_queue` | `infrastructurePackageId`, `infrastructureTypeOrigin`, `infrastructureRegistryId` |
| `contracts/world_automation` | `automation` | `world`, `world_action_queue` | `automationPackageId`, `automationTypeOrigin`, `automationRegistryId` |

The source address names (`world_npc`, `world_assembly_access`, and so on) are compile-time names. A submitted Move target has the form `<configured-call-package>::<module>::<function>`.

Each feature identity has three distinct parts:

- **Call package:** the latest compatible implementation used for Move calls. It changes after a package upgrade.
- **Type origin:** the first package that introduced the feature's key/object types. It remains stable across upgrades so deterministic IDs and exact type checks do not change.
- **Registry:** the shared feature registry created by the initial package. It remains stable across compatible upgrades.

The base-world package, Object Registry, and Admin ACL are separate invariants. Replacing those values is a new world, not a feature upgrade.

## Fresh legacy deployment

`scripts/efctl-world.sh deploy` publishes the legacy packages in dependency order:

1. `world`
2. `world_gate`
3. `world_turret`
4. `world_npc`
5. `world_catapult`
6. `world_smart_industry`
7. `world_transponder`
8. `world_assembly_access`
9. `world_action_queue`
10. `world_industry_actions`
11. `world_logistics_actions`
12. `world_infrastructure_actions`
13. `world_automation`

It then writes `deployments/<network>/extracted-object-ids.json` and the combined public feature manifest. On a fresh deployment, every feature's call package and type origin are the same newly published feature-package ID.

The feature packages share `contracts/world/Pub.localnet.toml` so their local `world` and `world_npc` dependencies resolve to the packages published earlier in the same deployment.

The publish results record Gate and Turret call packages and type origins under `world.gate` and `world.turret` in both deployment JSON files. Both families use the base `ObjectRegistry` and `TenantItemId` to derive object IDs. The Gate package initializes `GateConfig`, which is recorded as `world.gateConfig` in `extracted-object-ids.json`. The configure phase uses the base `GovernorCap` to register each split assembly family before seeding. Historical monolithic deployments use the base `world` address for both modules.

Use the upgrade flow below when preserving an existing feature identity.

## Versioned world-feature manifest

The authoritative public manifest is `deployments/<network>/world-features.v1.json`. New deployments use an explicit format and independent capability records, so an absent feature no longer invalidates unrelated deployed features:

```json
{
  "format": "eve-frontier-world-features",
  "schemaVersion": 1,
  "chainId": "CHAIN_IDENTIFIER",
  "world": {
    "packageId": "0xORIGINAL_WORLD_PACKAGE",
    "objectRegistryId": "0xORIGINAL_OBJECT_REGISTRY",
    "adminAclId": "0xORIGINAL_ADMIN_ACL"
  },
  "capabilities": {
    "npc": {
      "status": "deployed",
      "packageId": "0xLATEST_NPC_PACKAGE",
      "typeOrigin": "0xFIRST_NPC_PACKAGE",
      "registryId": "0xNPC_REGISTRY"
    },
    "assemblyAccess": {
      "status": "deployed",
      "packageId": "0xLATEST_ACCESS_PACKAGE",
      "typeOrigin": "0xFIRST_ACCESS_PACKAGE",
      "registryId": "0xACCESS_REGISTRY"
    }
  },
  "factionConfig": {
    "default": {
      "id": "default",
      "path": "factions/default.v1.json"
    },
    "factions": {
      "500001-caldari": {
        "path": "factions/500001-caldari.v1.json",
        "fallback": "default"
      }
    }
  }
}
```

The complete capability vocabulary is `npc`, `assemblyAccess`, `catapult`, `smartIndustry`, `transponder`, `actionQueue`, `industryActions`, `logisticsActions`, `infrastructureActions`, and `automation`. A record with `status: "deployed"` must contain one complete canonical, nonzero package/origin/registry triple. An omitted record or `status: "unavailable"` disables only that capability. Package deployments remain global because all factions share the same Move code and registries.

Faction policy is split into files rather than duplicating deployment metadata. `factions/default.v1.json` uses format `eve-frontier-faction-features`, policy schema 2, `configId: "default"`, and a capability allowlist. Every canonical `factionID-factionStringOnlyID` entry has its own `factions/<faction-key>.v1.json` and explicitly references fallback `default`. A faction file may omit `capabilities` to inherit the default or provide an array to replace the default allowlist. Policy schema 2 also records the faction transponder code, dynamic `npcProfiles` type-list selectors and type-ID overrides, expanded ally/enemy contacts, one combined `leadership` list, and a separate `commanders` list. Contacts are bound to canonical faction keys and the target's current code. Character lists accept NPC or player IDs but are empty in the shipped configuration so later authority assignment remains dynamic. The manifest and faction files are synchronized and validated together; traversal, aliases, reparse points, mismatched faction identities, stale contact codes, unknown capabilities, and references to undeployed capabilities are rejected. The explicit file/reference boundary is intended to map cleanly to later on-chain faction objects. A later on-chain migration must publish only the existing transponder commitment, never the plaintext code or salt.

Faction policy also carries `startingRegion: { regionID, solarSystemIDs }`. The region ID takes precedence: future NPC respawn selection can choose a random known system in that region. The explicit system list is used only when the region cannot be resolved, including as an SDE home-system fallback. This is off-chain seed policy, not a Move contract or a replacement for persisted NPC location and migration state.

In the complete EveJS workspace, a fresh deployment automatically uses the root `npc-factions.config.json` schema-2 unified source and creates the default plus one policy file for every configured faction before atomically publishing the root manifest. `WORLD_FACTION_FEATURES_SOURCE` can select another source shaped like `config/faction-features.example.json`; a standalone world-contracts checkout with neither source simply omits faction policy. Canonical keys are derived from the explicit numeric/string identity fields, never from display names or transponder signals.

`npc-deployment.json` schemas 1, 2, and 3 remain accepted migration inputs. Synchronization converts them to `world-features.v1.json`, retains documented action-package fallbacks for older schemas, omits incomplete capability triples, and records those names under `migration.incompleteCapabilities`. A synchronized historical destination is archived as `npc-deployment.legacy.json`; new deployment tooling writes only the versioned filename.

## Upgrade invariants and current limitation

A supported feature upgrade must:

1. use that feature's existing `UpgradeCap` and an allowed upgrade policy;
2. compile against compatible base-world and, where applicable, NPC package APIs;
3. preserve the feature type origin and registry;
4. replace only the feature call-package ID in that capability record;
5. retain the original base-world package, Object Registry, and Admin ACL;
6. reconcile or quiesce pending signed transaction journals before switching the runtime fingerprint; and
7. store the new publication evidence without deleting the original deployment evidence.

`scripts/upgrade-feature.sh` and `ts-scripts/utils/update-feature-deployment.ts` implement these invariants for the supported upgrade features. `ts-scripts/utils/write-world-features.ts` is a fresh-deployment writer and deliberately sets every type origin to its newly published package. Do not use the fresh writer to author upgrade metadata. The historical `write-npc-deployment.ts` entry point remains as a compatibility wrapper.

The feature packages also require a compatible base ABI. `world_npc` calls NPC bridge functions in `character`; access and transponder depend on `world_npc`; the other sidecars call base assembly/gate APIs. Package splitting isolates feature type origins, but does not make the features installable on an arbitrary older base package. Historical base-package bytecode remains callable after an upgrade, so new guard logic does not retroactively constrain old entry points.

For the 3712181 Localnet travel rollout, `FrontierWorld.ps1 upgrade-travel -Build 3712181` runs the travel upgrade inside the existing efctl container. On a split deployment it checks `world`, `world_gate`, `world_turret`, and `world_catapult` in dependency order and uses each package's existing upgrade capability when an upgrade is required. The extracted deployment preserves the original world and registry identity and records the guarded call packages and travel key origins in `travelRelocation`. The normal sync sends those values to EveJS and refreshes the dApp feature manifest. Assembly type admission still requires `EVEJS_SUI_ASSEMBLY_RELOCATION_TYPES`. A monolithic deployment that needs an upgrade requires its matching monolithic contract sources.

## Synchronization and verification boundary

EveJS `FrontierWorld.ps1 sync` validates deployment metadata against the live chain ID. For build 3712181, it also verifies all nine modular package records and the shared ObjectRegistry, AdminACL, and VariantRegistry types against that chain. The synchronized workspace stores public feature records beside its protected `world.private.json`.

Current synchronization does not query each live feature package for its expected module and does not include the combined manifest or per-feature publish outputs in the private config's deployment hashes. Before activating an upgraded manifest, independently verify:

- the call package exists and exposes the expected normalized module;
- the registry exists as a shared object with the exact type-origin type;
- the retained type origin and registry match the prior deployment;
- the `UpgradeCap` owner and policy are the intended values; and
- a feature-specific dry run or transaction simulation succeeds.

These checks are deployment requirements even when address/schema validation passes.

## Build and test commands

Use the Sui CLI supplied by the efctl build environment so the CLI and pinned framework agree. The aggregate scripts use POSIX `find`/`xargs` and are intended for that Linux environment:

```sh
pnpm install
pnpm build
pnpm test
node --import tsx --test tests/world-features-manifest.test.ts tests/smart-industry.test.ts
```

Focused Move suites can be run independently:

```sh
sui move test --path contracts/world
sui move test --path contracts/world_gate
sui move test --path contracts/world_turret
sui move test --path contracts/world_npc
sui move test --path contracts/world_assembly_access
sui move test --path contracts/world_catapult
sui move test --path contracts/world_smart_industry
sui move test --path contracts/world_transponder
sui move test --path contracts/world_action_queue
sui move test --path contracts/world_industry_actions
sui move test --path contracts/world_logistics_actions
sui move test --path contracts/world_infrastructure_actions
sui move test --path contracts/world_automation
```

Tests and source must be committed and reviewed together with intentional `Move.lock` changes. Generated publication files and deployment JSON are environment-specific evidence; define their retention policy explicitly rather than relying on an uncommitted working tree.
