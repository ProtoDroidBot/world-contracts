# Package topology and deployment identity

The base is upstream's modular v1 contracts, extended by eleven custom packages.
All custom dependencies terminate at core Entities and upstream components;
there is no `contracts/world` dependency. See [migration notes](upstream-v1-migration.md)
for the changed ABI and deployment requirements.

| Custom package | Main module / purpose | Direct package dependencies |
| --- | --- | --- |
| world_spatial | location, rift: commitments and server disclosure | core |
| world_action_queue | action_queue: durable action lifecycle | core |
| world_npc | npc: permanent NPC profiles and faction binding | core, character, metadata |
| world_smart_industry | smart_industry, facility: server-observed industry state | core, power |
| world_catapult | catapult, transport: powered travel routes and paired gate links | core, character, power, world_spatial |
| world_transponder | transponder: scoped commitments | core, character, world_npc |
| world_assembly_access | assembly_access: delegation and inventory policies | core, character, inventory, power, variant, world_npc, world_action_queue |
| world_industry_actions | industry_actions: validated industry commands | core, world_action_queue, world_smart_industry |
| world_logistics_actions | logistics_actions: transfer settlement | core, world_action_queue |
| world_infrastructure_actions | infrastructure_actions: typed infrastructure commands | core, world_action_queue |
| world_automation | automation: durable workflows and retries | core, world_action_queue |

The deployment script is the executable source of dependency order. Spatial
components have no package-level shared registry. Other custom packages create
registries at publish time, which are recorded in `world.json` and exposed by
SDK shared-object helpers.

## Identity across upgrades

Each `packages.<package>` entry has `originalId`, `publishedAt`, `upgradeCap`, and
`version`. Calls target `publishedAt`. Type checks and derived keys use the
stable `originalId`; registry object IDs also remain stable across compatible
upgrades. `sharedObjects` records the object ID, type, and initial shared version.

Never substitute the core package address for a feature address or derive a
feature type using its latest upgraded package ID. The industry client and
manifest tests exercise this distinction. Upgrades preserve entries for other
packages and registries, while new publish output supplies newly created roots.

The v0 feature manifest and old deployment extraction files are superseded by
this single upstream manifest. Old deployments cannot be made compatible by
renaming their package IDs in configuration.
