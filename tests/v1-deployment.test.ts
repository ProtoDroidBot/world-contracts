import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { loadWorldConfig } from '../sdk/world-sdk/src/config/load.js'
import { industryWorldFromConfig, objectId } from '../ts-scripts/industry/client.js'

const buildManifest = fileURLToPath(new URL('../ts-scripts/build-manifest.ts', import.meta.url))
const tsx = import.meta.resolve('tsx')
const singletons = [
  ['world_npc', 'npc::NpcRegistry', 'npcRegistry'],
  ['world_smart_industry', 'smart_industry::SmartIndustryRegistry', 'smartIndustryRegistry'],
  ['world_catapult', 'catapult::CatapultRegistry', 'catapultRegistry'],
  ['world_transponder', 'transponder::TransponderRegistry', 'transponderRegistry'],
  ['world_assembly_access', 'assembly_access::AssemblyAccessRegistry', 'assemblyAccessRegistry'],
  ['world_action_queue', 'action_queue::ActionQueueRegistry', 'actionQueueRegistry'],
  ['world_automation', 'automation::AutomationRegistry', 'automationRegistry'],
  ['world_logistics_actions', 'logistics_actions::LogisticsRegistry', 'logisticsRegistry'],
  ['world_infrastructure_actions', 'infrastructure_actions::InfrastructureActionRegistry', 'infrastructureActionRegistry'],
  ['world_industry_actions', 'industry_actions::IndustryActionRegistry', 'industryActionRegistry'],
] as const

function publish(dir: string, pkg: string, id: string, structs: readonly string[]) {
  writeFileSync(join(dir, `${pkg}.publish.json`), JSON.stringify({ objectChanges: [
    { type: 'published', packageId: id, version: '1' },
    { type: 'created', objectType: '0x2::package::UpgradeCap', objectId: objectId('0x900') },
    ...structs.map((suffix, index) => ({
      type: 'created', objectType: `${id}::${suffix}`,
      objectId: objectId(`0x${(BigInt(id) + 1000n + BigInt(index)).toString(16)}`),
      owner: { Shared: { initial_shared_version: '17' } },
    })),
  ] }))
}

function runManifest(dir: string, env: string, packages: string[]) {
  const result = spawnSync(process.execPath, [
    '--import', tsx, buildManifest, dir, env, '12345678', ...packages,
  ], { cwd: dir, encoding: 'utf8' })
  assert.equal(result.status, 0, result.stderr || result.stdout)
  return JSON.parse(readFileSync(join(dir, 'world.json'), 'utf8'))
}

test('fresh v1 feature deploy exposes every singleton and loads the industry client', (t) => {
  const dir = mkdtempSync(join(tmpdir(), 'world-v1-manifest-'))
  t.after(() => rmSync(dir, { recursive: true, force: true }))
  publish(dir, 'core', objectId('0x100'), ['object_registry::ObjectRegistry', 'admin_service::AdminACL'])
  singletons.forEach(([pkg, suffix], index) => {
    publish(dir, pkg, objectId(`0x${(0x200 + index).toString(16)}`), [suffix])
  })
  publish(dir, 'world_spatial', objectId('0x300'), [])
  const manifest = runManifest(dir, 'localnet', ['core', 'world_spatial', ...singletons.map(([pkg]) => pkg)])
  for (const [pkg, suffix, key] of singletons) {
    assert.equal(manifest.sharedObjects[key].type, `${manifest.packages[pkg].originalId}::${suffix}`)
    assert.equal(manifest.sharedObjects[key].initialSharedVersion, '17')
  }
  assert.equal(Object.keys(manifest.sharedObjects).length, 12)
  const world = industryWorldFromConfig(loadWorldConfig(join(dir, 'world.json')))
  assert.equal(world.industryPackageId, manifest.packages.world_smart_industry.publishedAt)
  assert.equal(world.industryRegistry, manifest.sharedObjects.smartIndustryRegistry.id)
})

test('named feature upgrade preserves singleton IDs, original types, and other packages', (t) => {
  const dir = mkdtempSync(join(tmpdir(), 'world-v1-upgrade-'))
  t.after(() => rmSync(dir, { recursive: true, force: true }))
  publish(dir, 'core', objectId('0x100'), ['object_registry::ObjectRegistry', 'admin_service::AdminACL'])
  publish(dir, 'world_smart_industry', objectId('0x200'), ['smart_industry::SmartIndustryRegistry'])
  const before = runManifest(dir, 'localnet', ['core', 'world_smart_industry'])
  const pkgDir = join(dir, 'contracts', 'world_smart_industry')
  mkdirSync(pkgDir, { recursive: true })
  writeFileSync(join(pkgDir, 'Published.toml'), [
    '[published.test]',
    `original-id = "${objectId('0x200')}"`,
    `published-at = "${objectId('0x201')}"`,
    `upgrade-capability = "${objectId('0x900')}"`,
    'version = 2',
  ].join('\n'))
  writeFileSync(join(dir, 'world_smart_industry.publish.json'), JSON.stringify({ objectChanges: [] }))
  const after = runManifest(dir, 'test', ['world_smart_industry'])
  assert.deepEqual(after.sharedObjects, before.sharedObjects)
  assert.deepEqual(after.packages.core, before.packages.core)
  const world = industryWorldFromConfig(loadWorldConfig(join(dir, 'world.json')))
  assert.equal(world.industryPackageId, objectId('0x201'))
  assert.equal(world.industryTypeOrigin, objectId('0x200'))
})
