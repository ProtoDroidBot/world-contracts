# Assembly access

`world_assembly_access::assembly_access` provides durable grants and an action journal for upstream v1 Entities. It retains player, tribe, NPC, and faction principals, capability masks, deterministic grant IDs, expiry, attenuation, revocation, and the original action claim/complete state machine.

## Objects and ownership

`AssemblyAccessRegistry` derives one policy per Entity. Grants are derived under that policy from its ID plus a 16-byte grant UUID. The capabilities remain `gui.view`, `operate`, `inventory.deposit`, `inventory.withdraw`, `configure`, and `manage_access`.

Owner APIs now receive the actual `&core::entity::Entity` immediately before `&core::access_cap::AccessCap`. Generic `<T>` parameters and `OwnerCap<T>` are gone. Authorization goes through core's Caller requirement, checking the Entity/cap versions and the current cap rather than merely comparing an ID. Policies retain the specific cap ID that issued them. Revoking or reissuing the Entity cap invalidates its former policy's custody grants. The current owner can call `rebind_policy(policy, entity, cap, expected_revision)` to retain the policy ID after a cap rotation. Rebinding increments its generation: old grants remain invalid, and the new owner can issue fresh grants with new grant UUIDs.

Delegation must reduce capability and depth and cannot extend expiry. Custody grants must be issued directly by the Entity owner and cannot be delegated. Non-custody consumers must validate the complete delegation ancestry; a descendant object is not proof that every ancestor remains active. Player/tribe membership comes from the same core registry's Entity and Identity. NPC/faction subjects use a non-retired permanent `NpcProfile` and its bound wallet.

Server-authored journal operations now take core `AdminACL` and require `acl.is_admin(ctx.sender())`. They no longer take the removed ServerAddressRegistry.

## v1 inventory integration

`bind_storage_unit(policy, entity, cap, ctx)` installs core policy rules for `inventory::inventory::CargoIn` and `CargoOut`. The rules contain the exact policy ID and deposit/withdraw capability. The owner must also expose suitable inventory actions with the intended component, variant, and quantity restrictions.

`grant_requirement(policy, capability)` builds a composable v1 Requirement. `authorize_character` and `authorize_npc` satisfy it only when the Request targets the policy's Entity, the current cap still matches the issuing cap, the exact rule data matches, and the subject holds the required active direct grant. The NPC handler also verifies the current Entity against its permanent profile binding.

The six custody entrypoint names remain, with v1 arguments:

- `move_owned_to_open` / `move_owned_to_open_by_npc` take an `Item` originating from the actor Entity and the destination Entity's active deposit Request.
- `move_open_to_owned` / `move_open_to_owned_by_npc` take the source withdrawal Request, the actor Entity's deposit Request and current AccessCap, a `VariantKey`, and `u64` quantity; they deposit into the actor's Inventory atomically.
- `move_open_between_storage_units` / its NPC variant take both Entities and their withdrawal/deposit Requests and move items atomically.

Clients start the Requests with `entity::interact`, invoke the handlers, then call `entity::complete_request` for each. Ownership partitions from the old StorageUnit ABI are now modeled by inventory components and owner-defined actions. The wrappers retain upstream inventory limits, live power checks, tenant binding, and docking requirements. A grant cannot bypass those checks. `AssemblyCustodyTransferred` retains the operation UUID and source/destination/actor/type metadata; quantity is now `u64` to match v1 Inventory.

The game server still needs to reconcile a finalized transfer before mutating off-chain item ownership. This contract migration does not update or deploy the parent server.

## Deployment and testing

The package depends on `core`, `character`, `inventory`, `power`, `variant`, `world_npc`, and the shared authorization helper in `world_action_queue`. Publish dependencies first. The v1 ABI and underlying types are incompatible with the prior `world` deployment; existing clients and deployment records must be migrated explicitly.

See [Package topology](package-topology.md) for package/type-origin/registry distinctions.

```sh
sui move test --build-env testnet --path contracts/world_assembly_access
```

Tests exercise deterministic policy/grant/action objects, relinquishment, Request authorization, rejection of substituted permissions and revoked caps, real inventory movement between docked Entities, and failure when docking is missing.
