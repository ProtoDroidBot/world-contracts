# Smart Industry

`world_smart_industry::smart_industry` stores server observations of industry
facilities. The parent is a core Entity with an admin-installed `facility::Facility`
component holding its type ID. The Entity's current upstream PowerGrid supplies
the online/offline status; a parent without a grid is offline.

Each SmartIndustry is derived from its own SmartIndustryRegistry using
`IndustryKey { assembly_id: ID }`. Its parent uses core EntityKey. The two
registries and key types are distinct. See [package topology](package-topology.md)
and [v1 migration](upstream-v1-migration.md).

## State and authority

The record retains parent ID/key/type, observed status, revision, observation
time, synchronization time, game owner ID, solar system ID, blueprint, runtime,
input/output quantities, and recipe capacity. Server observations do not mint
items or execute production. Inventory custody remains in upstream inventory.

Up to 16 lanes carry independent blueprint, recipe, inventory, and production
state. Lane IDs are strictly increasing, begin with one, and are bounded by 16.
Lane one is also exposed through the original snapshot/production projection.
Production records retain job ID, state, paid or continuous runs, completed runs,
start/end times, and validated stop reasons.

Only authorized sponsors may create or synchronize observations. Synchronizing
checks the exact Entity and type, expected revision, newer observation time,
future clock skew, sorted nonzero item quantities, recipe limits, production
consistency, and lane coherence. The parent must still exist during a sync.
After parent deletion, a sidecar is historical rather than proof of a live facility.

Install a Facility on the Entity and complete its core admin Request before
calling create/create_with_production/create_with_lanes/create_with_lane_states.
The synchronization variants retain their corresponding payloads. All accept
`&Entity` in place of the removed `&Assembly`. The shared sidecar's getters remain
available to the typed industry-action package and clients.

## CLI

The CLI uses upstream `deployments/<env>/world.json`, with separate core and
world_smart_industry package identities. `--manifest` selects an explicit manifest;
`--env` accepts localnet, dev, test, uat, ptu, or live. Configure SUI_GRPC_URL or the
upstream network defaults. Executing writes requires SUI_PRIVATE_KEY and the
proper on-chain sponsor authorization.

```sh
pnpm industry read --assembly 0xENTITY --env localnet
pnpm industry sync --assembly 0xENTITY --snapshot facility.json --env localnet
pnpm industry sync --assembly 0xENTITY --snapshot facility.json --env localnet --execute
```

Sync produces a transaction plan unless `--execute` is supplied. A snapshot file
contains `observed_at_ms` and `lanes`, each with `lane_id`, `snapshot`, and
`production`. Single-lane snapshot/production input remains accepted. Use decimal
strings for u64 quantities. The parser rejects unsafe numeric inputs, duplicate
or out-of-order types/lanes, oversized vectors, and inconsistent production.

The standalone client exports ID derivation, validated reads, transaction
construction, and manifest conversion. It verifies object owners, type origins,
parent identity and revisions; transport errors are not treated as missing data.
The containing application's old world integration needs a corresponding v1
migration before it can run this worker.

## Checks

```sh
sui move test --build-env testnet --path contracts/world_smart_industry
pnpm test:features
pnpm exec tsc --project ts-scripts/tsconfig.json
```
