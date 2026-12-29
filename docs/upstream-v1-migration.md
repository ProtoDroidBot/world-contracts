# Upstream v1 migration

This checkout rebases the custom feature history onto `evefrontier/world-contracts`
`main` at `efc68b755851e7a4373f4a40b3a95236cf9ed264` (fetched 2026-12-29).
The original tip, `5c213af3`, is preserved on
`backup/world-stuff-001-before-upstream-20261229`. The active local branch is
`world-stuff-001-rebased-main`.

## Contract model

Upstream's core, character, creation, inventory, power, metadata, currency,
variant, generic-module, and killmail sources are retained. The removed v0
`world` package is not restored. Eleven custom packages extend the current
Entity model; see [package topology](package-topology.md).

| Former integration | Current integration |
| --- | --- |
| `world::character::Character` | `core::entity::Entity` with `character::identity::Identity` |
| `OwnerCap<T>` | `core::access_cap::AccessCap`; owner APIs also receive the corresponding Entity |
| `TenantItemId` | `core::entity_key::EntityKey` (`id`, `tenant`) |
| `world::access::AdminACL` | `core::admin_service::AdminACL` |
| `ServerAddressRegistry` | Core AdminACL; server operations check the sender's admin membership |
| Assembly / network node status | Entity's current upstream PowerGrid projection |
| StorageUnit extension custody | Inventory component handlers and CargoIn/CargoOut policy requirements |
| Gate / Catapult parent | Entity with `world_catapult::transport::Transport`, connected to PowerGrid |
| Industry parent | Entity with `world_smart_industry::facility::Facility` |
| Rift / location registry | `world_spatial` Rift and Location components on core Entities |
| `world-features.v1.json`, extracted-object-ids.json | Upstream `deployments/<env>/world.json` packages and sharedObjects |

Owner checks validate the current Entity capability, including revocation and
replacement. They do not authorize an operation merely because a cap records the
right Entity ID. NPC bindings remain permanent, and changing an Identity cannot
create authority over the NPC's previously bound faction. Upstream's admin
Identity APIs still exist; they are not patched to mimic the old Character ABI.

The custom industry and catapult sponsor checks retain the authorized-sender OR
authorized-gas-sponsor behavior, including an unlisted separate payer. Upstream
core authorization remains unchanged.

Action queue, typed industry/logistics/infrastructure commands, automation,
NPC lifecycle, transponder commitments, delegated access, industry snapshots,
and catapult routing retain their feature state and validations. Spatial
components retain rift disclosure and the exact object/location binding used
for paired-gate distance proofs. Signed proofs use the upstream kind, sender,
deadline and signature envelope.

## Deployment and application migration

This is a source migration with changed Move type identities and function ABIs.
It requires a fresh v1 deployment; it is not an in-place upgrade of the old v0
on-chain objects. No transactions or remote pushes are performed by the rebase.
Committed upstream public deployment manifests contain upstream packages only;
they do not imply that these custom features are published there.

`bash scripts/deploy-world.sh localnet` publishes the current packages in
local dependency order and writes `world.json`. For named environments, follow
the upstream README and configure the intended accounts/environment first.
`bash scripts/upgrade-feature.sh <feature> <env>` checks an already published
v1 feature; submission requires its explicit execution flag.

Clients must read `packages.<name>.publishedAt` for calls and
`packages.<name>.originalId` for type names and derived-object keys, together
with the feature's shared registry. Core and feature package IDs are distinct.
Supply Entities and Requests where the migrated APIs require them, and satisfy
every Request before completing the transaction. Prepare Entity components
before creating sidecars; the industry CLI does not install a Facility for you.

The containing EveJS application was not changed or deployed. Its legacy world
calls, environment readers, seeding, and indexers must be adapted before using
this new deployment. Obsolete v0 CLI scripts and their tests were removed in
favor of upstream SDK/deployment workflows; their source remains on the backup
branch. The old assembly-energy JSON is retained as game configuration reference;
current chain power specifications are set through the upstream PowerGrid APIs.

## Validation

Use Node 26.15.1, pnpm 12.10.1, and Sui testnet-v1.86.0. The package scripts are
upstream POSIX commands. On Windows, invoke `sui move test --build-env testnet
--path contracts/<package>` for each package (or use a POSIX environment).

- `pnpm install --frozen-lockfile`
- `pnpm fmt:check` and `pnpm lint:ts:check`
- `pnpm --filter @evefrontier/world-sdk typecheck`
- `pnpm --filter @evefrontier/world-sdk test`
- `pnpm test:features`
- `bash tests/deploy-command.test.sh` (fake CLI; no chain transactions)
- `pnpm lint` and `pnpm test`

Local validation binaries, dependency caches, and detailed logs are isolated in
ignored `.codex-validation/`. No wallet or chain state is needed for Move unit
or SDK unit tests. Live localnet integration requires a running node and a fresh
deployment; unit tests do not establish application compatibility or deployed
state migration.

### Local result (2026-12-29)

| Check | Result |
| --- | --- |
| Ten upstream Move packages | 791 tests passed |
| Eleven custom Move packages | 120 tests passed |
| SDK unit tests | 7 passed |
| Industry and deployment-manifest tests | 15 passed |
| Deployment command failure/success fixtures | 6 passed |
| Custom Move lint/build, Move formatting | Passed (compiler lint warnings remain) |
| SDK and scripts TypeScript typechecks | Passed |
| TypeScript lint/format | Passed with 10 warnings and 2 configuration notices |

The full upstream Move source/test trees are unchanged. No live deployment,
end-to-end game-server integration, or on-chain state conversion was performed.
