# Elysian FSD Workbench

Elysian FSD Workbench is a standalone PySide6 editor for the real modern
`.fsdbinary` resources used by the EVE client. It discovers the client selected
by EveJS Client Setup; no machine-specific client path is compiled into it.

EVE Frontier 3502403 is supported through its Python 3.12 x64 generated loaders
and an exact 89-table build profile. See [Frontier instructions](../FRONTIER-COMPATIBILITY.md)
for client selection, native runtime checks, and table-specific write support.

## Verified profiles

| EveJS/client | Version | Build | Native tables | Writable |
| --- | --- | ---: | ---: | ---: |
| EveJS v0.12.3.1 / v0.12.6 / v0.12.7 public release | 24.01 | 3396210 | 149 | 149 |
| Elysian development client | 24.01 | 3444265 | 149 | 149 |

Every writable table is bound to its build, logical resource path, generated
loader, schema fingerprint, and compiler. The stored compiler proof records the
original resource MD5 as provenance, but content-only drift from a merged or
previously modified client does not invalidate a matching layout proof. The
proof demonstrates:

1. the original resource loads through its real `*Loader.pyd`;
2. no-op compilation is deterministic and byte-exact;
3. generated insert, field-edit, and delete mutations reload natively;
4. row counts and requested values match;
5. collision peers in optimized hash buckets remain unchanged.

An unknown or changed build is read-only. The Workbench never guesses that a
profile is compatible merely because its build number looks familiar.

## Capabilities

- Search and inspect all client FSD tables and records.
- Use structured JSON, schema, semantic diff, and binary-offset views.
- Clone, insert, edit, and delete records within the existing loader schema.
- Scan `typeDogma` links and remove attribute/effect entries whose IDs are
  absent from `dogmaAttributes` or `dogmaEffects`.
- Compile real cFSD v4 headers, hashes, optimized integer/string map indexes,
  singleton roots, offsets, vectors, and nested copy-on-write graphs.
- Verify compiled bytes with the configured client's native generated loader.
- Save portable `.elysianfsdproj` deltas without redistributing baseline data.
- Build content-addressed payloads and update resource indexes transactionally.
- Roll back to the exact captured hashes.

The generic writer supports primitive and string field edits and root-record
CRUD for all verified tables. Resizing a table-specific nested container uses
an explicit adapter; Item Forge and Serenity Importer provide the adapters
needed for their complete workflows. New fields remain unsupported because
that would require a new generated loader.

To clean `typeDogma`, open it in **Table editor** and choose **Remove invalid
refs**. The Workbench checks every `attributeID` and `effectID` against the
connected build, shows the removal totals for confirmation, and records the
pruned vectors in the current change set. Use **Compile & verify** before
exporting or installing the result. Compilation and native verification run in
the background so the Workbench remains responsive, and a successful compiled
payload is cached for immediate export or reuse during installation.

## Run

From the EveJS `tools` folder, double-click:

```text
Launch-Elysian-Tools.bat
```

Or run `ElysianFSD\Launch-Elysian-FSD.bat` directly. The shared bootstrap:

- locates or installs 64-bit Python 3.12;
- selects an interpreter matching the client's Python DLL version and architecture;
- installs the five Elysian applications into one local virtual environment;
- exports the configured client's FSD locally through all native loaders;
- opens the Workbench.

Generated exports live under `tools\.elysian-suite\runtime` and are not part of
the distributable source.

Useful CLI commands after the first bootstrap:

```powershell
tools\.elysian-suite\venv\Scripts\python -m elysian_fsd.cli profile
tools\.elysian-suite\venv\Scripts\python -m elysian_fsd.cli extract --if-needed
tools\.elysian-suite\venv\Scripts\python -m elysian_fsd.cli verify types
```

## Merge another client's FSD

The desktop UI for this workflow now lives in the separate **Elysian Merge &
Import** tool in the suite launcher. The CLI below remains available for
automation and uses the same merge engine and transaction format.

`merge-client` unions source-only records from one EVE Online or EVE Frontier
client into the selected root client. Compatibility is checked per table using
the cFSD schema fingerprint consumed by the root client's generated loader; a
matching product name or nearby build number is never treated as proof. Root
records win key collisions. For differing fingerprints, the merger projects
source-only rows into a provable destination fixed-record layout, scales large
semantic conversions from native-proven destination templates with private
per-record nested graphs, or uses its bounded destination-field compiler;
unsupported conversions remain blocked.
Every produced payload is reloaded through the root native loader.
Decoded-value comparison for matching IDs and converted-row samples is
optional; pass `--compare-matching-values` to enable it. Without that flag,
native loading, row counts, inserted-key presence, safe layout proofs, and ID
migration checks still remain mandatory.

The default is a read-only validation and report:

```powershell
tools\.elysian-suite\venv\Scripts\python -m elysian_fsd.cli `
  --client "D:\clients\root\EVE Frontier\stillness" `
  merge-client "D:\clients\source\EVE\tq" `
  --root-python "D:\python312\python.exe" `
  --source-python "D:\python310\python.exe" `
  --report ".\client-fsd-merge-report.json"
```

Add `--apply` only after reviewing the report. Installation uses
content-addressed resources, atomically updates both client resource indexes,
refuses target drift or a running client, and captures an exact rollback
baseline through the existing Elysian bundle ownership system. To limit a run,
repeat `--table`, for example `--table types --table groups`.

Roll back the active merge with:

```powershell
tools\.elysian-suite\venv\Scripts\python -m elysian_fsd.cli rollback-client-merge
```

Rollback refuses to act if a different Elysian tool owns the active layer or
if any installed target has drifted since the merge.

This is a record union, not a whole-file overlay: conflicting rows are skipped,
non-integer roots remain unsupported, and a fingerprint mismatch is accepted
only when destination-layout conversion and native verification both succeed.

Use **Clean for shipping** in the suite menu to remove generated runtimes, caches, and staging output
before zipping the tools. Cleaning refuses to run while any Elysian tool owns
an installed bundle.
