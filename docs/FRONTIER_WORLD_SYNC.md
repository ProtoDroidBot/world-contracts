# Frontier World Sync

For the ordered first-start workflow, including client/server data and dApp
prerequisites, start with [Frontier server, world, and client setup](FRONTIER_SETUP.md).
With no running or synced world, use `up`; `sync` requires an existing deployment.

`FrontierWorld.ps1` connects EveJS to the disposable Sui localnet managed by
native `efctl.exe` on Windows or `efctl` on Linux. The EveJS repository root is the default efctl workspace, with
`world-contracts` and `builder-scaffold` supplied by pinned Git submodules. It
publishes the current deployment identity into EveJS only after the local chain
and generated artifacts agree.

The deployment is split into the base world plus NPC, assembly-access,
catapult, Smart Industry, transponder, action-queue, Industry Actions, Logistics
Actions, Infrastructure Actions, and Automation feature packages. The public
feature manifest keeps each package's current call target, stable type origin,
and shared registry separate from the base-world identity.

`efctl env up` regenerates this disposable local chain and redeploys the world,
so package and shared-object IDs can change on every up/restart. Using this
wrapper ensures EveJS receives the newly deployed values. For a game-server-only
restart or a plan for a durable Sui service, see [Preserving the Sui world](#preserving-the-sui-world).

The default workspace is the repository containing `FrontierWorld.ps1`, not
a fixed drive or checkout path. For the default build `3502403`:

```text
efctl workspace:  <repo>
world contracts:  <repo>\world-contracts
builder scaffold: <repo>\builder-scaffold
assembly dApp:    <repo>\smart-assembly-control
EveJS config:     <repo>\_local\frontier-world\3502403\world.private.json
Feature config:   <repo>\_local\frontier-world\3502403\world-features.v1.json
```

The `_local` output is ignored by Git. Its ACL is restricted to the current
Windows user, or its file mode to `0600` on Linux, because it contains the admin signer used by local character
provisioning. The tool copies no player, governor, or sponsor keys and does not
copy either submodule, dependency stores, build output, or logs. Generated
deployment artifacts remain ignored inside `world-contracts`.

Linux uses native PowerShell 7.2+ through `bash FrontierWorld.sh sync -Build 3502403`,
or `npm run frontier:host -- world sync --build 3502403`. The same
workspace ownership, artifact hashes and live chain checks apply on both hosts.
The wrapper passes its selected build explicitly to NPC faction funding.

This workflow is independent of the EveJS databases. It neither initializes a
database nor starts the EveJS server, so the world can be prepared and synced
while the rest of the server setup is still incomplete.

Every successful `sync`, `up`, or `restart` also regenerates the dApp's
public-only `.env.local` and `.deployment-source.json` from the same validated
`world-contracts` deployment. It never copies the admin signer into the dApp.
The native Windows server launcher builds and starts that configured dApp
automatically.

For a catalogued EVM client, pass its exact `-Build` to setup, world commands and
the server launcher. Initial Windows setup prepares the build's private
`legacy-evm-sui.private.json`; world `sync`, `up` and `restart` synchronize it
and add its path to `world.private.json`. The bridge selects the corresponding
wallet/bootstrap adapter automatically. Authenticated characters receive stable
encrypted wallet passphrases, and owned runtime assemblies use the build's
object-ID formula without a separate account or assembly mapping file.
Sync preserves existing recovery keys, wallet pins and authored settings.
Keep the private bridge file with the wallet database across world resets.
For EVM clients, energy metadata records the deployment's source build separately;
the worker permits a client catalog subset while still matching every deployed
energy requirement and rejecting missing requirements for client assembly types.
See [EVM clients with a Sui backend](client-builds/evm-to-sui.md) for details.

## Commands

Run from PowerShell 7:

```powershell
# Synchronize an already-running efctl localnet into EveJS.
.\FrontierWorld.ps1 sync

# Start/deploy with efctl, validate the live chain, then synchronize EveJS.
.\FrontierWorld.ps1 up

# Mark the EveJS config inactive, then tear down the efctl Docker environment.
.\FrontierWorld.ps1 down

# Replace the disposable world with down -> up -> validation -> sync.
.\FrontierWorld.ps1 restart

# Show efctl environment status and the local EveJS sync state.
.\FrontierWorld.ps1 status

# Set up the current Sui world for a catalogued EVM client.
.\FrontierWorld.ps1 up -Build 2703993
```

`FrontierWorld.bat` exposes the same commands from `cmd.exe`. A no-write check
is available for every command:

```powershell
.\FrontierWorld.ps1 restart -DryRun
```

Only supported, action-specific flags after the tool options are forwarded to
the guarded efctl command. For example:

```powershell
.\FrontierWorld.ps1 up --with-frontend --with-graphql
```

`up` and `restart` accept `--with-frontend[=true|false]`,
`--with-graphql[=true|false]`, and `--debug`; restart forwards these flags
to its up step and also forwards `--debug` to down. `down` accepts only
`--debug`. `status` accepts
`--debug` and `--rpc-url`. Help, positional, workspace, config-file, and
unknown arguments are rejected so efctl cannot exit successfully without
performing the requested lifecycle action. The tool itself always supplies
absolute `--config-file` and `--workspace` values.

## Preserving the Sui world

The Sui chain ID comes from the genesis checkpoint digest. The Frontier
deployment also has its own identity on that chain, including the world package,
`ObjectRegistry`, `AdminACL`, and feature registries. Preserve the original
ledger and deployment together. A new publish creates a new deployment even on
the same chain, and keeping the genesis alone can leave you with the same chain
ID and an empty world. [Sui LedgerService](https://github.com/MystenLabs/sui-apis/blob/main/proto/sui/rpc/v2/ledger_service.proto)

Use the EveJS-only restart while the existing node is healthy. For persistence
across Docker or host restarts, an independent Compose project fits the current
Docker workflow. A native Sui service is the equivalent option for a host that
manages its own processes and storage. Both use the endpoint-aware sync below.

### Restart EveJS while Sui keeps running

For an already-running, synchronized world on build `3712181`, use these
commands from the repository root. Close the game client first and use the
world status to confirm the node is running and the deployment is `ready`.
For a foreground EveJS process, use `Ctrl+C` in its terminal for the stop step.

```text
npm run frontier:server -- stop --build 3712181
npm run frontier:world -- status --build 3712181
npm run frontier:server -- start --build 3712181 --background
```

Use `npm run frontier:sync -- --build 3712181` only if the same live deployment
needs to be synchronized again. Sync validates the existing deployment, may top
up NPC wallet balances, and refreshes the dApp configuration.

Reserve `frontier:world up`, `down`, and `restart` for disposable worlds. The
efctl v0.4.0 Sui entrypoint passes `--force-regenesis` on every container start
and recreates the indexer database when enabled. In the standard setup,
`efctl-sui-config` holds client configuration at `/workspace/.sui`, and
`efctl-sui-pgdata` holds the PostgreSQL index. The validator and fullnode
databases are created in a temporary directory under `/tmp` in the Sui
container's writable layer. `docker restart sui-playground` and a Docker
stop/start both rerun that entrypoint. [Builder scaffold entrypoint](../builder-scaffold/docker/scripts/entrypoint.sh)

### Self-host Sui on a native host

This is a proposed EveJS hosting mode. On a host with a pinned, compatible
Sui CLI, use a dedicated service account and a durable local disk. For a **new
world only**, initialize an empty directory once. The example uses Bash and
includes faucet configuration for development funding.

```bash
state="$HOME/.local/share/evejs-sui/localnet"
mkdir -p "$state"
sui genesis --working-dir "$state" --with-faucet
```

Configure the service manager to start Sui with the same absolute state path
on every boot. In the startup script, set `state` to that path and require
the original config files. Reserve genesis generation for the explicit
initialization step.

```bash
test -f "$state/genesis.blob" && test -f "$state/network.yaml" || exit 1
exec sui start --network.config "$state" --with-faucet=127.0.0.1:9123
```

Keep the fullnode gRPC endpoint on loopback for same-host use. For a separate
Sui host, make that endpoint reachable to EveJS through a private network or
tunnel, and provide the client and dApp with URLs they can reach. Add a durable
PostgreSQL database via `--with-indexer=<database-url>` and a private
`--with-graphql=127.0.0.1:9125` listener when the deployment uses GraphQL. The
same Sui config and validator/fullnode databases stay in use across service
restarts. [Sui local network persistence](https://docs.sui.io/getting-started/onboarding/local-network#how-to-persist-local-network-state)

### Run Sui in Docker with persistent storage

Use a separate Compose project for the Sui service so EveJS can be restarted
or recreated independently. The repository's root `compose.yaml` contains the
EveJS and market services. Its `evejs-data` volume covers game and market state.

1. Pin the Sui image by digest. Create the dedicated volume with
   `docker volume create evejs-sui-3712181` and declare it `external: true` in
   the Sui Compose project. Mount it read-write at a fixed path such as
   `/data/sui-localnet`. An explicit host bind mount works as well if the host
   path, permissions, and backups are managed. Mount the whole state directory.
   [Docker Compose volume lifecycle](https://docs.docker.com/reference/compose-file/volumes/)
2. Initialize or restore that volume once using the pinned toolchain. The
   steady-state entrypoint checks the required files and starts only
   `sui start --network.config /data/sui-localnet`, with the selected faucet
   and indexer flags. Keep PostgreSQL in its own persistent volume when using
   GraphQL. A missing volume or deployment should stop startup for recovery.
3. Publish the RPC port on host loopback for a native EveJS server. For an
   EveJS container on the same Docker network, set
   `EVEJS_SUI_RPC_URL=http://sui:9000` if the Sui service is named `sui`.
   Mount the synchronized world files read-only and keep their referenced
   deployment artifacts available at paths valid inside the EveJS container.
   Configure the browser or game client with the appropriate host-facing
   endpoint. Check gRPC readiness and the expected identity before allowing
   EveJS to connect.
4. For the proposed Sui Compose project, use `docker compose stop sui` and
   `docker compose start sui` for routine Sui downtime. Container recreation
   with `docker compose up -d --force-recreate sui` must reattach the same
   volume and pass the checks below. Compose preserves external volumes during
   teardown. [Docker Compose down](https://docs.docker.com/reference/cli/docker/compose/down/)

The submodule's [snapshot example](../world-contracts/docker/docker-compose-snapshot-image.yml)
is a useful way to test a seeded chain. It mounts the exported deployment files
and PostgreSQL data, while the Sui databases live in the container's writable
layer. Recreating that container returns to the image's baked state, even when
the chain ID matches. A snapshot-based deployment would need to seed the
persistent volume once from a pinned image and verify the exact Frontier ABI,
tenant and deployment manifests before use.

### Preserve or recover the current deployment

1. Before touching an existing environment, identify its Sui image/toolchain,
   state directory and mounts. If the node is running, record the short chain
   ID, full genesis digest, deployed IDs, a known character or assembly, and a
   recent checkpoint. If the stock efctl container has stopped, leave it intact
   while checking for a usable backup or recoverable data. Starting it again
   triggers fresh genesis. A surviving temporary database alone leaves
   recovery unproven until a copy starts with the original genesis, network
   config and validator keys and passes the checks below.
2. Stop game and dApp writes. Take a consistent backup of the Sui state and
   validator configuration, including signer keystores, and of PostgreSQL if
   used. Use a clean shutdown or a supported consistent snapshot. Capture
   `world-contracts/deployments/localnet/`, the generated `Pub.localnet.toml`
   files, `world-contracts/config/assembly-energy.json`, `world-contracts/.env`,
   and `_local/frontier-world/<build>/`. Include the matching EveJS gameStore
   using a consistent SQLite backup and its companion runtime files. Record the
   checkout revision, image digest, data paths and service configuration. Keep
   backups with private signer and wallet material access-restricted.
3. Restore a copy on an isolated host or Docker network. Keep the original
   database paths where possible and verify embedded paths and ownership on
   the restore. Re-sync against the restored endpoint after a workspace move
   so absolute source paths and artifact hashes match. Keep the original
   environment and backup until the restore passes validation.
4. If the original ledger and network config are unavailable, plan a single
   fresh bootstrap and record its new IDs. Keep the game runtime backup for
   reconciliation of its existing character and assembly records.

### Attach EveJS to a persistent world

1. Give the persistent service its own name and storage outside efctl's
   teardown scope. Record the full genesis digest and publication IDs after
   bootstrap. Keep genesis, initial deploy and reset outside routine startup.
   Resolve any interrupted deployment before attempting another publish.
2. For a fresh `3712181` ledger, set up the funded deployment signer and admin
   environment for the pinned `world-contracts` checkout. Run `pnpm run
   deploy-world localnet` and `pnpm run configure-world localnet` there as
   one-time operations. The scripts expect the gRPC node at `127.0.0.1:9000`
   from the deploy process. The `deploy-world` package script publishes both
   the modular and legacy gameplay packages and writes their manifests. The
   generic `scripts/deploy-world.sh` covers the modular packages on this pin.
3. Run `npm run build:tools`, then set `EVEJS_SUI_RPC_URL` to the independent
   fullnode's gRPC URL. For an independently managed deployment, run
   `FrontierWorld.ps1 sync -Build 3712181 -SourceRoot <workspace> -SkipDockerOwnershipCheck`.
   Sync still verifies the source artifacts and live chain. Fund the admin
   from the intended chain before sync if it uses a nondefault faucet port.
   The server launcher uses the same RPC URL. Normal sync writes the dApp
   configuration for that endpoint. Native game clients can still use port
   `9000` for localnet signing, so check their route before switching players.

### Acceptance checks

- Record `sui client --client.env localnet chain-identifier --format hex` and
  the same command with `--format base58` using a `localnet` CLI alias pointed
  at the correct endpoint. Today's launch guards compare the short hex ID.
- Compare the world package, `ObjectRegistry`, `AdminACL`, modular manifest and
  feature registries with the recorded deployment. Read a known pre-restart
  character or assembly and verify its ID, type and saved state. Check a
  recorded checkpoint or confirmed transaction and verify checkpoint progress
  after restart. [Sui checkpoint check](https://docs.sui.io/getting-started/onboarding/local-network#how-to-persist-local-network-state)
- Run the checks after an EveJS-only restart, a native Sui service restart or
  Docker stop/start and container recreation, a host reboot, and an isolated
  backup restore. Exercise the game login and dApp against the same existing
  records. Test that missing state, a mismatched endpoint and a failed or
  interrupted first deployment block startup without creating a new world.

## efctl executable ownership

By default the executable is resolved fresh from `PATH` for each tool run:

```powershell
Get-Command efctl.exe
```

The tool reports the resolved file and version but never downloads, copies,
pins, or updates efctl. Continue updating your PATH-installed `efctl.exe`
manually. `-EfctlPath` exists for an intentional one-off override.

## What is synchronized

After `efctl env up` succeeds, the tool validates all of the following:

- `deployments\localnet\extracted-object-ids.json` is a localnet deployment;
- the world package, ObjectRegistry, and AdminACL IDs are canonical Sui IDs;
- `contracts\world\Pub.localnet.toml` names the same package;
- its chain ID matches `sui client --client.env localnet chain-identifier --format hex`
  in `sui-playground`, using the CLI's gRPC connection to localnet;
- `.env` contains exactly one checksum-valid, Ed25519
  `suiprivkey` `ADMIN_PRIVATE_KEY`.
- when `deployments\localnet\world-features.v1.json` exists, its versioned
  capability records contain canonical nonzero package/origin/registry addresses
  and its chain/base-world IDs match the synchronized world;
- otherwise, a historical `npc-deployment.json` schema 1–3 is migrated without
  allowing an incomplete capability to block unrelated valid capabilities.

It copies only the approved public feature fields to the sibling
`world-features.v1.json`; no private key is written to that file. Only then does it
atomically publish a `ready` private config. The native
Frontier launcher passes this stable config path to EveJS, which reads it when
provisioning a character. Explicit `EVEJS_SUI_*` overrides still take
precedence.

Before starting the server, `StartFrontierServer.ps1` verifies the synchronized
artifact hashes and checks the live chain through the same bounded Sui CLI
command. This works with localnets that return HTTP 404 for the retired
JSON-RPC endpoint. If the expected chain is unavailable or the live chain
differs, follow the [recovery plan](#preserve-or-recover-the-current-deployment)
before updating the synchronized config.

World scripts, the server's assembly and Industry workers, both control dApps,
and builder scripts use the SDK's native gRPC client. Keep the fullnode URL
(localnet defaults to `http://127.0.0.1:9000`); the client selects the gRPC service
paths. Transaction recovery preserves signed bytes and waits for confirmed
effects, and Move events and view results are decoded from BCS. The wallet bridge
still uses its existing JSON-RPC message envelope to communicate with the wallet;
this is separate from the fullnode transport.

Each capability is independent. A missing or explicitly unavailable capability
does not block other valid feature records. The package/origin/registry remains
global rather than being duplicated per faction. Faction policy is stored in
`factions/default.v1.json` plus one canonical
`factions/<factionID-factionStringOnlyID>.v1.json` per configured faction. When
`_local/frontier-sde/<build>/factions.jsonl` is present, sync detects every
numeric SDE faction, appends missing entries to `npc-factions.config.json`, and
creates missing synchronized faction files/references. Existing authored entries
and source deployment files are not overwritten. Generated entries use
`FACTION<factionID>` as their faction-wide test transponder and the SDE home
solar system only as a fallback (`regionID: null`); an SDE row alone does not
make that faction spawn-ready. Existing string-only factions remain included.
`-DryRun` validates and reports these additions without writing files. Each
faction reference names fallback `default`; omission of a faction capability
array inherits that default. Faction-policy schema 2 additionally carries the
resolved transponder code, dynamic type-membership selectors and overrides,
expanded ally/enemy contacts, one combined `leadership` character list, and a
separate `commanders` list, and `startingRegion` with region-first precedence.
Character lists are empty by default and may contain
NPC or player character IDs later. Contact codes are cross-checked against the
referenced faction file, and type-list selectors are limited to the live
`npcProfiles`/faction-identity mapping. During legacy migration, incomplete triples
are omitted and named in `migration.incompleteCapabilities`. A synchronized
historical destination is archived as `npc-deployment.legacy.json`. If an
authoritative source disappears while synchronized metadata exists, sync
preserves the destination for recovery but fails closed.

After publishing the configuration, sync tops every configured NPC faction,
including newly detected SDE factions,
wallet up to the common `suiWalletFunding.budgetMist` minimum from the
synchronized admin account. When enabled and necessary, the Localnet faucet
funds the admin, never the faction wallets directly. A dry run reports the
deficit without transferring; `-SkipNpcFactionFunding` is for isolated tests or
explicit recovery only.

After wallet funding succeeds, sync runs the checked-in dApp configuration
generator against the exact `world-contracts` directory used above. A missing
dApp submodule or rejected public deployment manifest fails the sync and marks
the private world state as `error`; run `git submodule update --init --recursive`
or repair the deployment and retry. `-SkipDappSync` is reserved for isolated
tests or explicit recovery workflows.

## Package-split validation boundary

Sync validates feature addresses and base-world bindings, but it does not yet
query each live feature package for its expected module or include the public
feature manifest and per-feature publish outputs in `world.private.json`'s
artifact hashes. Before activating manually upgraded metadata, verify the live
module set, exact shared-registry type, retained type origin, UpgradeCap
owner/policy, and a feature-specific transaction dry run.

The `world-contracts` package's `deploy-world` command refreshes publication
outputs and publishes both package families for a fresh localnet. Use an explicit
package upgrade workflow to preserve the base package, Object Registry, Admin ACL,
feature type origins and registries when upgrading a call implementation. See the
[package topology and current upgrade limitations](../world-contracts/docs/package-topology.md).

`down` changes the synchronized state before tearing down the chain. A
character-provisioning attempt while the state is `syncing`, `starting`,
`stopping`, `down`, or `error` fails closed instead of using stale
deployment IDs. A named host-global lock serializes concurrent tool commands,
and IDs plus artifact hashes are published from the same stable file snapshot.

## Alternate workspace or build

```powershell
.\FrontierWorld.ps1 sync `
  -Build 3502403 `
  -SourceRoot 'D:\another\efctl-workspace'
```

The fixed efctl container names allow only one local environment at a time.
Before publishing a sync or running `up` or `down`, the tool inspects an
existing `sui-playground` container
and refuses to touch it when `/workspace/world-contracts` belongs to another
workspace. It also refuses to operate when Docker cannot be queried or when
only partial fixed-name efctl containers remain and ownership cannot be proven.

This lifecycle is separate from EveJS's own `compose.yaml`. efctl creates and
manages the Sui containers directly. `FrontierWorld.ps1 down` tears down that
disposable environment.
