# NPC profiles

`world_npc::npc` adds permanent NPC identity and lifecycle observations to upstream v1 `core::entity::Entity`. Characters have a `character::identity::Identity` component, a wallet-owned `core::access_cap::AccessCap`, and a separate shared `NpcProfile`. The package installs an immutable `NpcIdentity` component containing the profile ID.

The profile is derived under the package's `NpcRegistry` using `NpcProfileKey { character_id: ID }`. The parent Entity is separately derived under the core `ObjectRegistry` from its `EntityKey`. These registries and derivation keys are different; clients must use the correct package type origin for each.

## Identity and lifecycle

NPC character IDs are restricted to `1500000000..1599999999`, inclusive. Ship/entity IDs are independent and may change between incarnations. Faction keys use `<numeric-id>-<slug>`, with `0` for an absent numeric ID and `none` for an empty slug. Slugs are lowercase ASCII letters/digits with internal hyphens or underscores and at most 96 bytes. The literal input `none` is reserved.

The first profile binds a tenant/faction pair to one wallet and one core `AdminACL`. Later profiles cannot replace that binding. Registration verifies the parent's registry, reserved game ID, installed Identity, and existing NPC marker.

Lifecycle synchronization requires the bound ACL and an admin transaction sender. It checks the expected revision, monotonic incarnation/death counts, and active-entity consistency. Duplicate snapshots do not increment revisions. Retirement permanently disables lifecycle updates while retaining the Entity, profile, counters, and faction binding.

## Contract API

- `create_npc_character(registry, npc_registry, acl, game_character_id, tenant, tribe_id, character_address, name, faction_id, faction_string_id, incarnation, active_entity_id, deaths, ctx)` creates the Entity, Identity and Metadata components, AccessCap, and profile atomically. It returns an unlocked Entity; call `core::entity::share` to share it.
- `register_profile(registry, npc_registry, character, acl, faction_id, faction_string_id, incarnation, active_entity_id, deaths, ctx)` registers an existing v1 character in the reserved range without replacing its AccessCap or Identity.
- `sync_lifecycle(profile, acl, expected_revision, incarnation, active_entity_id, deaths, ctx)` reconciles observed lifecycle state.
- `retire(profile, acl, expected_revision, ctx)` retires an NPC idempotently.
- `npc::is_npc_character`, `npc::npc_profile_id`, and `npc::npc_component_id` expose the immutable marker.
- `npc::assert_character_binding(profile, entity)` verifies the profile link, Entity ID, tenant, and current Identity wallet before an integration uses the parent as the bound NPC.

The usual profile accessors and `NpcProfileRegistered` / `NpcLifecycleSynced` events remain available. Registration and lifecycle writes now use the core admin allowlist; the removed v0 sponsor and server registries are not used.

## Permanent binding and upstream administration

`NpcIdentity` has no uninstall API, so an NPC Entity cannot be deleted even after an administrator removes its ordinary Identity and Metadata components. Its EntityKey is immutable. The profile's original faction/wallet binding also never changes.

Upstream Identity intentionally remains unmodified: administrators can edit its tribe or uninstall and reinstall Identity. Such an operation does not reassign the NPC profile or faction authority. Integrations that combine a profile with an Entity call `assert_character_binding`; a replacement Identity with another wallet is rejected. Profile-only lifecycle and faction-authority operations remain bound to the original wallet/ACL. This differs from the old fork's blanket mutation prohibition on `world::character::Character`.

## Deployment and integration

This migration changes the base types from v0 `world::Character` / `PlayerProfile` to v1 Entity / Identity / AccessCap. It is not a compatible in-place upgrade of an existing v0 deployment. Publish the v1 dependency graph and migrate clients and deployment records explicitly. Source changes do not publish contracts or mutate any chain.

Record the NPC call package, original type-origin package, and `NpcRegistry` independently of core and the other extensions. Retain these distinctions across later compatible v1 upgrades. See [Package topology](package-topology.md) and the repository migration notes for the complete graph and client transition.

Existing EveJS workers that construct v0 Move calls require a client migration before using this deployment. Do not point an old worker at the new package solely by changing its package ID.

## Verification

```sh
sui move test --build-env testnet --path contracts/world_npc
```

Tests cover reserved IDs, deterministic profile derivation, existing-Entity attachment without replacing its AccessCap, faction/ACL binding, authorization, lifecycle revisions and coalesced respawns, retirement, and the permanent NPC marker.
