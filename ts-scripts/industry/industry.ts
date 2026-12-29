import 'dotenv/config'
import { readFileSync, statSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { parseArgs } from 'node:util'
import { Ed25519Keypair } from '@mysten/sui/keypairs/ed25519'
import {
  createWorldClient,
  grpcUrlForNetwork,
  signAndExecute,
} from '../../sdk/world-sdk/src/client.js'
import { envProfile } from '../../sdk/world-sdk/src/config/env.js'
import { loadWorldConfig } from '../../sdk/world-sdk/src/config/load.js'
import type { Env } from '../../sdk/world-sdk/src/config/types.js'
import {
  buildIndustryTransaction,
  deriveIndustryId,
  industryWorldFromConfig,
  readIndustry,
} from './client.js'
import {
  parseIndustryLaneStates,
  parseIndustryProduction,
  parseIndustrySnapshot,
  u64,
} from './snapshot.js'

async function main() {
  const { positionals, values } = parseArgs({
    allowPositionals: true,
    options: {
      assembly: { type: 'string' },
      snapshot: { type: 'string' },
      env: { type: 'string' },
      manifest: { type: 'string' },
      execute: { type: 'boolean', default: false },
      help: { type: 'boolean', default: false },
    },
  })
  if (values.help) {
    console.log(
      'pnpm industry read --assembly <entity-object-id> [--env localnet|dev|test|uat|ptu|live] [--manifest <world.json>]\n' +
        'pnpm industry sync --assembly <entity-object-id> --snapshot <file.json> [--execute]\n' +
        'Snapshot file: {observed_at_ms, lanes: [{lane_id, snapshot: {owner_id, solar_system_id, blueprint_id, run_time, inputs, outputs, blueprint_inputs, blueprint_outputs}, production}]} (legacy snapshot/production is accepted as lane one)\n' +
        'Sync prints a transaction plan unless --execute is provided. Live game sync uses the EveJS worker.',
    )
    return
  }
  if (
    positionals.length !== 1 ||
    !['read', 'sync'].includes(positionals[0]) ||
    !values.assembly
  ) {
    throw new Error(
      'Specify read or sync and --assembly. Use --help for details.',
    )
  }
  if (positionals[0] === 'read' && (values.snapshot || values.execute))
    throw new Error('read does not accept --snapshot or --execute')
  const deployEnv =
    values.env ?? process.env.ENV ?? process.env.DEPLOY_ENV ?? 'localnet'
  const env = deployEnv === 'localnet' ? 'local' : deployEnv
  if (!['local', 'dev', 'test', 'uat', 'ptu', 'live'].includes(env)) {
    throw new Error(
      'Unsupported deployment env (want localnet|dev|test|uat|ptu|live)',
    )
  }
  const manifest =
    values.manifest ??
    fileURLToPath(
      new URL(
        `../../deployments/${env === 'local' ? 'localnet' : env}/world.json`,
        import.meta.url,
      ),
    )
  const config = loadWorldConfig(manifest)
  const world = industryWorldFromConfig(config)
  const network = envProfile(env as Env).network
  const grpcUrl =
    process.env.SUI_GRPC_URL ??
    process.env.SUI_RPC_URL ??
    grpcUrlForNetwork(network)
  const client = createWorldClient({ config, grpcUrl })
  const previous = await readIndustry(
    client,
    world,
    values.assembly,
    positionals[0] === 'sync',
  )
  if (positionals[0] === 'read') {
    console.log(
      JSON.stringify(
        previous ?? {
          objectId: deriveIndustryId(world, values.assembly),
          status: 'not_synced',
        },
        null,
        2,
      ),
    )
    return
  }
  if (!values.snapshot) throw new Error('sync requires --snapshot <file.json>')
  if (statSync(values.snapshot).size > 256 * 1024)
    throw new Error('Snapshot file exceeds 256 KiB')
  const document = JSON.parse(readFileSync(values.snapshot, 'utf8'))
  const observedAtMs = u64(document.observed_at_ms, 'observed_at_ms', true)
  const lanes =
    document.lanes === undefined
      ? undefined
      : parseIndustryLaneStates(document.lanes)
  const snapshot = parseIndustrySnapshot(
    document.snapshot ?? lanes?.[0]?.snapshot,
  )
  const production = parseIndustryProduction(
    document.production ?? lanes?.[0]?.production,
  )
  const tx = buildIndustryTransaction(
    world,
    values.assembly,
    snapshot,
    observedAtMs,
    previous,
    production,
    undefined,
    lanes,
  )
  if (!values.execute) {
    console.log(
      JSON.stringify(
        {
          network,
          operation: previous ? 'sync' : 'create',
          objectId: deriveIndustryId(world, values.assembly),
          expectedRevision: previous?.revision ?? '0',
          observedAtMs,
          snapshot,
          production,
          lanes,
          transaction: tx.getData(),
        },
        null,
        2,
      ),
    )
    return
  }
  const privateKey = process.env.SUI_PRIVATE_KEY
  if (!privateKey)
    throw new Error(
      'SUI_PRIVATE_KEY (an authorized sponsor) is required to execute a sync',
    )
  const result = await signAndExecute(client, {
    transaction: tx,
    signer: Ed25519Keypair.fromSecretKey(privateKey),
  })
  await client.waitForTransaction({ digest: result.digest })
  console.log(
    JSON.stringify(
      {
        digest: result.digest,
        state: await readIndustry(client, world, values.assembly),
      },
      null,
      2,
    ),
  )
}

main().catch((error: unknown) => {
  console.error(error instanceof Error ? error.message : String(error))
  process.exitCode = 1
})
