# EVE Online → EVE Frontier Importer

A separate Python 3 application based on SerenityImporter's resource dependency traversal, native SOF handling, and Elysian's transactional deployment. It has its own selection, staging, verification, and rollback workflow. Serenity's region-specific discovery is not used.

Launch `tools\Launch-EveOnline-Importer.bat`, or choose **EVE Online Importer** in `tools\Launch-Elysian-Tools.bat`.

## Clients and runtimes

Defaults in this workspace:

* Source: `D:\carbonengine-stuff_EF\clients\eo\3503375\EVE\tq`
* Target: `D:\carbonengine-stuff_EF\clients\ef\3502403\EVE Frontier\stillness`

The older spelling `D:\carbonengine-stuff\_EF` is not a real directory here. Build/shared-cache/channel folders are accepted, and every bundle records the resolved channel and resource cache.

The desktop application requires Python 3.11+ x64. **The supplied EVE Online build 3503375 actually uses CPython 2.7 x64** (`python27.dll`); Frontier 3502403 uses CPython 3.12 x64 (`python312.dll`). Resource browsing and copying need no client Python interpreter. Static-data conversion runs each generated loader in a subprocess with its own matching interpreter. Native Frontier object checks run the target's engine. A future Python 3 source is detected by its actual DLL ABI rather than assumed from its product name.

Item catalogs need matching client interpreters when their static-data exports are not cached. Runtime discovery checks Windows registry entries and standard installation folders, including `C:\Python27\python.exe`, independently of the launcher's PATH. Each executable is checked for the exact Python minor version and architecture before client loaders run. For custom installations, `ELYSIAN_PYTHON27` and `ELYSIAN_PYTHON312` can select separate source and target interpreters; `ELYSIAN_NATIVE_PYTHON` forces a single interpreter for every client and should be unset when importing between these two Python versions.

No command extracts `code.ccp`. Native runtime imports can read the archive in place. Static-data conversion exports `.fsdbinary` tables as needed; these are data, not extracted client code. Starting this importer does not run the suite's automatic FSD export.

## Workflow

1. Select source and Frontier folders and click **Load items / ships**. The **Items / ships** tab lists the source client's types, including Python 2.7 EVE Online builds.
2. **Not in Frontier** is the default filter. Search by item name, type ID, or group, then check the desired rows. Category and publication filters are available; unpublished types are included by default. Checked IDs also appear in the editable type-ID field. To import a source type under a different ID, enter one or more `SOURCE:STORED` pairs in **Stored ID remaps**. For individual assets, click **Scan resource indexes** and use the **Resource files** tab. Type and resource selections can be combined.
3. Choose the geometry mode, build a plan, and review conflicts. **Convert GR2 meshes to CMF** is checked by default. If the target already indexes the corresponding logical CMF path, that CMF is verified and reused without running the converter. **Keep target files** is the default conflict policy for generated paths that are not already indexed. Changing the geometry option requires a new plan.
4. Stage into an empty folder outside both clients. Type conversion, resource checks, native object and geometry checks, and SOF merging run here. A failure leaves diagnostic files and no installable manifest.
5. Review the bundle, then apply it with the target client/server stopped.
6. Verify the installation or roll back the same bundle. Keep the bundle directory: it contains the exact baseline files needed for rollback.

Staging does not install anything. Applying writes the resolved target only and uses the suite's installation ownership record. Rollback is last-in-first-out; later bundles or changed installed files must be dealt with before an older bundle can be removed. Changes to the target index, retained dependencies, staged payloads, or baseline files stop an unsafe apply/rollback.

The catalog compares IDs from the source `types` table with Frontier's `types` table, rather than inferring items from resource file names. Existing Frontier IDs can be inspected using **All source types** or **Already in Frontier**, but cannot be checked for import. Being listed as absent is a discovery result; full conversion compatibility is checked during staging.

## Resources

The planner follows `resfiledependencies.yaml` and `.red`/`.black` aliases. Missing files or references block staging. Selected source files are frozen after size/MD5 verification, then staged with SHA-256 checks. Shared assets retained from Frontier are checked against Frontier's index. If the target supplies its own dependency graph, retained resources use that graph. This Frontier build has no original graph, so the importer records only the imported dependency edges in its generated graph.

By default, staging runs the existing GR2-to-CMF converter for GR2 resources being copied or replaced. It adds CMF resources and rewrites exact matching mesh references in imported `.black` and `.red` objects and SOF definitions. Original GR2 files remain available for retained objects. An indexed target CMF with the same logical stem is verified and reused before converter discovery, regardless of conflict policy; other generated-path conflicts follow the selected policy. Retained or converted CMFs must pass Frontier's native geometry checks. Uncheck **Convert GR2 meshes to CMF**, or pass `--keep-gr2` to `prepare`, to retain GR2 references without running the converter. Planning records the option but does not run conversion.

The converter is discovered at `../toolstorage/gr2-to-cmf/cli.mjs` relative to the repository: `D:\carbonengine-stuff_EF\toolstorage\gr2-to-cmf\cli.mjs` here. Set `ELYSIAN_GR2_TO_CMF` to a different `cli.mjs` or its directory if needed. Node.js 22+ must be on PATH, or selected with `ELYSIAN_NODE`. The importer does not pass loss-enabling options such as `--drop-morph-targets`. Conversion reports include input/output hashes and decoded-geometry verification; unsupported conversion remains a blocker. The bundle review records the mode and mesh resources processed, including cases where an existing CMF was retained. Detailed results distinguish those outcomes in `geometry-conversion.json` and `geometryConversion.conversions` in the manifest.

Native checks use a private resource tree under the bundle's `native-assets/resources/` directory. It contains verified copies of the effective resource plan: selected source bytes and dependencies retained from Frontier. Size and MD5 are checked again before copying. Private `.red` aliases support `.black` references without replacing an explicitly planned `.red` file. The engine uses this tree and a private cache, with remote downloads disabled; validation does not write either client's resource cache or indexes.

Imported `.black` and `.red` objects must load in Frontier's native engine. Mesh references are rewritten in the engine's structured YAML serialization, including private native fields, then saved through the engine and reloaded to verify that only the intended references changed. Every planned `.gr2` or `.cmf` geometry resource must report good, prepared data and at least one mesh using a windowless software device. The geometry report records mesh names, area counts, bounds, and vertex elements. New SOF hull/faction/race/material/layout/pattern definitions are merged into Frontier's own aggregate; the donor aggregate is never copied over it. Staging verifies the merged aggregate can be saved/reloaded and that added names are present.

Native diagnostics remain in the bundle reports and warnings. A GR2 deprecation message alone does not mean loading failed: the importer checks the actual geometry preparation result without changing the engine's GR2 deprecation setting. Review the reports under `native-assets/`: `validation.json`, `geometry.json`, the object reports, and `sof-merge.json` when present. These checks do not prove that a complete ship renders correctly in-game or that its gameplay systems work.

Raw runtime/code files, FSD tables, static caches, localization pickles, and the aggregate SOF database are excluded from direct resource copying. Selected type conversion produces the necessary target-native data replacements instead. Physical files in the source `ResFiles` tree can also be selected through the CLI, which maps them back to their indexed logical paths.

## Item and ship data

Type IDs are preserved by default. An explicitly selected ID already present in Frontier is blocked rather than overwritten. **Stored ID remaps** provide an opt-in escape hatch: `2078:900000` reads donor type 2078 and stores it as type 900000. A stored ID must be absent from both clients' `types` tables and unique within the request. The converter re-keys the type and its aligned per-type FSD rows, rewrites imported type references (including parent/wreck links, effect links, type-valued dogma attributes, required-skill maps, component type sets, and type-list memberships), and uses the stored IDs in all staged server authorities. The donor client is read-only and is never rewritten.

Every remapped row passes the same target-native loader checks as an ordinary import. The bundle records `typeIdMap`, the source selection, and the effective stored IDs; existing target rows remain unchanged except for reported additions to type-list memberships. The converter also traverses required definitions, handles supported target schema differences, and allocates collision-free localization IDs. Unsupported schemas, missing target-native layouts, overlapping IDs, and unresolved dependencies produce explicit blockers.

Selected types also stage the corresponding local Frontier server reference documents, with preservation checks for existing records. The default authority is the selected build's active `_local/frontier-runtime/<build>/gameStore/data` directory; `--server-data` can explicitly select another authority. The generated baseline is not silently substituted for the running server's data.

The adapter makes supported imports available to the server's item/ship, dogma, and converted type-list registries after a restart. It does not implement arbitrary EVE Online gameplay systems or effect code. Unsupported behavior and ambiguous type-list roles block conversion. Staging/native-loader checks do not prove in-game spawning, fitting, manufacturing, or rendering.

One explicit conversion handles capacitor recharge: EVE's duration in milliseconds becomes Frontier energy units per second using `capacity / (duration / 1000)`. This preserves nominal full recharge time, while replacing EVE's nonlinear curve with Frontier's linear representation. For Zephyr, `250 / 375` becomes approximately `0.6666667`. The bundle also stages a narrowly scoped server runtime adapter for tagged imported ships; existing ships retain their current behavior. Both the TypeScript source and compiled JavaScript participate in the same drift checks and rollback. [Conversion details](DATA_CONVERSION.md) describe the supported dependencies and current blockers.

## Command line

Run from `D:\carbonengine-stuff_EF\EveJS-Frontier` using the suite's Python, not a system Python 2.7 executable:

```powershell
$importPython = '.\tools\.elysian-suite\venv\Scripts\python.exe'
& $importPython -m eve_online_importer scan --query 'conf5' --status source-only
& $importPython -m eve_online_importer types --query 'Zephyr' --category-id 6
& $importPython -m eve_online_importer plan --resource 'res:/ui/texture/shared/cornertop.png'
& $importPython -m eve_online_importer prepare --resource 'res:/ui/texture/shared/cornertop.png' --destination '.\tools\EveOnlineImporter\bundles\my-texture'
& $importPython -m eve_online_importer prepare --type-id 2078 --destination '.\tools\EveOnlineImporter\bundles\my-zephyr'
& $importPython -m eve_online_importer prepare --type-id 2078 --stored-id 2078:900000 --destination '.\tools\EveOnlineImporter\bundles\my-remapped-zephyr'
& $importPython -m eve_online_importer prepare --type-id 606 --destination '.\tools\EveOnlineImporter\bundles\my-velator-cmf'
& $importPython -m eve_online_importer prepare --type-id 606 --keep-gr2 --destination '.\tools\EveOnlineImporter\bundles\my-velator-gr2'
& $importPython -m eve_online_importer verify '.\tools\EveOnlineImporter\bundles\my-texture'
& $importPython -m eve_online_importer apply '.\tools\EveOnlineImporter\bundles\my-texture'
& $importPython -m eve_online_importer verify '.\tools\EveOnlineImporter\bundles\my-texture' --installed
& $importPython -m eve_online_importer rollback '.\tools\EveOnlineImporter\bundles\my-texture'
```

`--resource`, `--type-id`, and `--stored-id SOURCE:STORED` are repeatable. Every `--stored-id` source must also be selected with `--type-id`. Quote resource glob patterns. `scan`, `plan`, and `prepare` accept `--source`, `--target`, and `--output`; `plan` and `prepare` accept `--conflict-policy keep-target|replace|error` and `--keep-gr2`. The resource plan describes immediate asset work; requested type IDs, stored-ID collision checks, reference rewrites, and geometry conversions are fully checked during `prepare`. Exit code 2 means the operation is blocked or verification failed.

## Validation

```powershell
& '.\tools\.elysian-suite\venv\Scripts\python.exe' -m pytest '.\tools\EveOnlineImporter\tests' -q
```

Tests cover dependency policies, resource aliases, missing files, source integrity, path containment, GUI selection, transactional apply/rollback on temporary clients, drift refusal, and interrupted transaction recovery. Real-client validation bundles stay under `bundles/` and are not automatically installed or committed.

Validated against the supplied clients: `bundles/3503375-to-3502403-zephyr-complete-proof/` contains an **unapplied** Zephyr (2078) sample with 47 artifacts: 40 client files, five server documents, and two runtime files. Five converted FSD tables insert 12 records while preserving all 57,602 existing records in those tables. Nine localization languages are included. Frontier loads the three imported native objects and reloads the merged SOF aggregate. The actual server resolvers find Zephyr, and the recharge adapter passes 18 VM checks and matches the repository's TypeScript compiler output. `bundles/zephyr-complete-verification.json` records the final staged-file verification.

`bundles/3503375-to-3502403-velator-verified/` contains an **unapplied** Velator (606) sample that passed staged-file verification: 175 artifacts comprise 167 client files, six server documents, and two runtime files. Six native table proofs include two edited type-list roles and eight new roles, with all 418 untouched roles preserved. Frontier loaded 19 native objects and prepared 26 geometry resources. This is a staging and native-loading proof, not an in-game rendering or gameplay test.

These sample bundles predate automatic GR2-to-CMF conversion and do not establish validation of that integration.

The CMF integration is verified by `bundles/3503375-to-3502403-velator-cmf-native-verified/`: 26 mesh resources were processed, producing 22 new CMFs and retaining four Frontier CMFs under the default conflict policy. All 26 effective CMFs prepared successfully in Frontier. The importer changed 67 references across 17 native objects, preserving their complete serialized graphs, and saved/reloaded the merged SOF aggregate. All 197 staged artifacts (189 client, six server, two runtime) passed verification, recorded in `runtime/velator-cmf-verification.json`. This bundle remains unapplied; in-game rendering and gameplay have not been tested. The combined Elysian FSD, Item Forge, Serenity Importer, and EVE Online Importer regression run passed 849 tests, with nine skipped and 36 subtests passed.
