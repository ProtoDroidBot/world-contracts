# Elysian Serenity Importer

Serenity Importer is a standalone cross-build FSD and Space Object Factory
(SOF) migration tool. A user selects a Serenity EVE client, its `tq`/`EVE`
folder, or a Serenity EveJS folder; the source is always read-only.

The native workers now support Python 3 clients, Frontier channel/shared-cache
paths, and protocol-4 localization. See [Frontier compatibility](../FRONTIER-COMPATIBILITY.md)
for the current scope. The historical full migration results below apply only
to the listed source and target builds.

The verified public path is:

| Role | Region | Version | Build |
| --- | --- | --- | ---: |
| Serenity source | optic | 23.02 | 3416949 |
| EveJS v0.12.3.1 target | tq | 24.01 | 3396210 |

The target's EveJS version is not part of that fingerprint. The importer keys
off the client build and the repository layout, both of which are unchanged on
v0.12.6 and v0.12.7; the server runtime adapter's hook sites were re-verified
against each. See [what changed for
v0.12.7](../ELYSIAN-TOOLS-README.md#what-changed-for-v0127).

This is not an old-file copier. It discovers published source-only ships,
walks their resource and FSD dependency closure, merges authored
`EveSOFDataHull`, faction, material, pattern, and race definitions into the
target's own aggregate, compiles matching server/market authority, and proves
the result in the target client's native Blue/Trinity runtime.

## Verified result

- 74 published Serenity-only types carrying their own model: 23 ships, 36
  drones, 8 structures, 4 mobile tractor units and 3 fighters. All five ride
  the same closure, staging and native render path; only ships get a
  `shipTypes`, `movementAttributes` or `shipDogmaAttributes` row, because those
  three are what EveJS reads for hulls alone.
- 8 hull-restricted modules — Serenity-only items no hull outside this import
  can fit, reached by following their fitting restriction back to a hull the
  import installs. They need no new client art: every group, market group, icon
  and graphic they use already exists on the target.
- 13 migrated FSD tables containing 720 imported records and 21 membership
  changes. `spacecomponentsbytype` is **not** among them: both builds have it
  and encode it differently, and the bundle report says so in
  `tablesNotCarried`.
- 117 merged SOF definitions.
- 1,481 source-only content-addressed assets (429,940,156 bytes).
- Nine whitelist-safe localization payloads and 55 Info Bubble additions.
- 82 grants, 73 market rows — a structure has no market group and is not
  seeded — and, for each of the 3 fighters, both halves of its abilities: a
  `fighterAbilities` record on the server, without which a squadron launches
  with no abilities at all, and a `fighterabilitiesbytype.static` row in the
  client, without which the abilities exist but no button is drawn.
- 82 target-native DNA model builds: 64 `EveShip2`, 12 `EveMobile`, 4
  `EveStation2` and 2 `EveSwarm`. Modules add none — they carry no SOF hull.
- 1,518 checksummed staged artifacts in the complete prepared bundle, including
  the owned `/elysianitems` and presentation runtime adapter.
- 1,518/1,518 live artifact checks and 73/73 market checks on the public EveJS
  target.

Re-measure these from `compiled-*-report.json` and `prepared-bundle-report.json`
after a full run rather than trusting them to the digit.
- Client-only sources resolve `typeNameID` and `groupNameID` through their own
  English localization pickle, so server authority and market rows retain the
  real Serenity names without requiring a separate public SDE download.

The target's conflicting resources remain authoritative. Every FSD table is
recompiled against the target schema and reloaded through the target's real
loader. The target SOF aggregate is extended, never replaced by Serenity's
older aggregate.

## Run

Double-click `tools\Launch-Elysian-Tools.bat`, choose **Serenity Importer**,
click **Browse**, and select the source. The choice is saved in generated local
suite state, not in the distributable source.

The GUI audits the ships, compiles each layer, prepares a checked bundle,
applies it transactionally, verifies live files/market rows/native models, and
removes only its own child layer. It can be installed on top of whatever
already owns the target; rollback restores that exact parent rather than
erasing it.
While installed, `/elysianitems` grants all 74 imported types and their 8
hull-restricted modules to the docked character's station hangar.

The selector beside the title switches the window between **English**,
**Русский** and **中文**, and the choice is remembered with the source path.
Chinese also switches the ship, group and module names and their descriptions
to the ones the Serenity client itself carries — the same localization the
client renders, not a translation of the English. Russian translates the
window but leaves the names in English: the Serenity client's Russian table
has no entry for any of the imported types. Either way the language is a view
only. It changes nothing a build carries, and switching it keeps whatever is
currently ticked.

**Apply missing server patches** installs the EveJS fitting rules on their own,
with no ships and no market rows — for a fork that already carries one of them,
or a tree whose pack shipped without them. It is a removable layer like any
other, and the same button takes it back off again.

The source may be client-only. The importer will export FSD semantics through
the source's own generated loaders and Python 2.7 runtime. No ClientSDE checkout
is required from the recipient.

Running either market seeder after installation is supported. Immediate bundle
apply verifies the authored seed price exactly; later full reseeds may choose
their own deterministic prices and are verified by publication, market group,
positive stock, and the selected seed station.

## Safety

- Source clients are read-only.
- Audit and compilation do not modify the target.
- Apply refuses unknown fingerprints, target drift, missing dependencies,
  unsupported server dogma modifiers, running protected processes, or another
  Elysian owner.
- Client, public EveJS authority, localization, SOF, assets, and market changes
  are one journaled transaction.
- Resource payloads are written before indexes.
- Recovery resolves an interrupted journal to fully applied or fully restored.
- Rollback verifies restored hashes and deletes only unreferenced owned
  payloads.
- No Docker support, login patching, handshake changes, `code.ccp` injection,
  or client gameplay patches are used.
