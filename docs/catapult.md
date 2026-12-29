# Smart Catapult routes and paired gates

The `world_catapult` package extends current upstream `core::entity::Entity` objects. A `transport::Transport` component stores the transport type, maximum distance and optional linked entity. Its online state comes from the upstream PowerGrid. A deterministic `catapult::Catapult` sidecar adds a one-way destination for Slingshot and Heavy Slingshot types without requiring a gate at that destination.

## Catapult routes

`CatapultKey { gate_id }` derives one shared route from the feature registry. It records the source entity, source and destination solar systems, distance, revision and update time. Install a PowerGrid and Transport component through admin-approved requests before creating a route.

Creation and route changes require an authorized sponsor in the upstream AdminACL. The source transport must be offline, unpaired and a supported catapult type. The destination must differ from the source and remain within the installed transport's maximum distance. Updates use the expected revision; destination zero clears the route.

Jump authorization requires the actual transport module to be online and the stored route to remain within range. The supplied character is an Entity with an Identity component. Successful use emits CatapultJumpEvent; the game server performs the session transfer.

## Paired gates

Install `world_spatial::location::Location` on each gate with its 32-byte location commitment. Enable a Link action using `transport::link_requirement()` on each entity. A linking PTB:

1. Starts each gate's action with `Entity.interact`.
2. Calls `transport::link_gates` with both entities and requests, the AdminACL, a server-signed proof, Clock and transaction context.
3. Satisfies each appended Owner requirement with that entity's current AccessCap and completes both requests.

The proof uses the upstream core::proof envelope: server, sender, DistanceBetween kind, deadline and payload, signed using the upstream personal-message convention. The payload is BCS(source ID, target ID, source location hash, target location hash, distance), also available from `transport::distance_payload`. The proof binds both object IDs and both installed location commitments. It expires at its deadline and is specific to the transaction sender. Both gates must be offline, unlinked, of the same type and tenant, and within both configured distance limits.

Unlink actions use `transport::unlink_requirement()` and `transport::unlink_gates`, followed by both current-owner verifications and request completions. Revoked or replaced capabilities fail. A linked Transport cannot be uninstalled until the pair is unlinked.

## Packages and tests

The package depends on current core, character, power and world_spatial packages. It no longer depends on the removed world package. Existing v0 on-chain objects do not become v1 Entities through a package upgrade; deploy the v1 dependency graph and migrate the server's deployment IDs and PTBs.

`sui move test --build-env testnet --path contracts/world_catapult` runs the catapult and paired-gate tests. Pair tests cover object/location binding, range, tenant/type, expired production envelopes, current-cap authorization and symmetric unlinking. Successful pair-state tests use a test-only payload entrypoint; production always calls core::proof signature verification.
