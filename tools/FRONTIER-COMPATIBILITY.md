# Elysian tools: EVE Frontier / Python 3

The suite recognizes the supplied **EVE Frontier build 3502403**, version
20.04, cycle-6, and its 89 FSD resources. Its native extensions use **CPython
3.12, 64-bit**. The GUI runs on Python 3.11 or later; the separate native worker
must match the client's Python major/minor version and architecture exactly.

## Start

Double-click `Launch-Elysian-Tools.bat`. On this workspace the client is:

```text
D:\carbonengine-stuff_EF\clients\3502403\EVE Frontier\stillness
```

For an explicit selection, from the repository root:

```powershell
.\tools\Launch-Elysian-Tools.bat -Tool FSD -Client "D:\carbonengine-stuff_EF\clients\3502403\EVE Frontier"
.\tools\Launch-Elysian-Tools.bat -Tool ItemForge
.\tools\Launch-Elysian-Tools.bat -Tool Serenity
```

The shared cache root, build folder, or `stillness`, `utopia`, and `tq` channel
folders are accepted. A Frontier cache root selects `stillness` first. Saved
client selection, `EVEJS_CLIENT_PATH`, and explicit `-Client` choices override
automatic discovery of sibling `clients/<build>/EVE Frontier` folders.

`-Python` selects the GUI interpreter and `-NativePython` selects the compatible
native worker. Both take a full `python.exe` path. `-NoLaunch` performs setup
and extraction without opening a window. The launcher prepares one virtual
environment at `tools/.elysian-suite/venv`; it no longer downloads Python 2.7
for Frontier. Earlier clients can still use a separately supplied matching
Python 2.7 worker.
For mixed source/target versions, `ELYSIAN_PYTHON27`, `ELYSIAN_PYTHON312`, and
equivalent version-specific variables can identify separate interpreters.

## Workflows

**FSD Workbench** reads and exports all 89 tables, including Frontier-specific
creation, ecosystem, landscape, industry, and system-state data. The bundled
3502403 profile records actual logical paths, loader names, schema fingerprints,
and resource hashes. It never substitutes an EVE Online schema for a Frontier
table. Each table requires its own native compiler proof before edited binaries
can be deployed. A project checks every table it changes; unrelated unproven
tables do not block an otherwise verified project.

Four source tables are empty: `agentsinspace`, `effectsequences`,
`environmenttemplateanchorcategoryids`, and `requiredskillsindex`. They can be
read and exported, but contain no records from which to derive a verified
insertion layout. They remain read-only. All **85 nonempty tables** passed native
insert/edit/delete verification against this baseline. See the build profile's
`compiler-proofs` and local verification reports for the exact writable set.

**Item Forge** builds its Frontier catalog from the selected client's type,
group, dogma, icon, and localization resources. Frontier packs contain client
FSD, localization, icons, and index updates, with native row verification and
transactional rollback. They do not create server-authoritative items or market
orders. Existing EveJS server/market adapters remain available for the EVE
Online profiles they were written for.

**Serenity Importer** uses the selected client's channel and shared resource
pool, and its workers support Python 3 text/bytes and protocol-4 localization.
Source selection and auditing remain available. A cross-build migration still
requires a compatible source, target schema checks, and native SOF verification;
an EVE Online source is not automatically a compatible Frontier content pack.
The historical Serenity 3416949 to EVE Online 3396210 results in the older
documentation are not Frontier validation results.

## Command-line checks

From the repository root after setup:

```powershell
$python = ".\tools\.elysian-suite\venv\Scripts\python.exe"
& $python -m elysian_fsd.cli runtime --json
& $python -m elysian_fsd.cli profile
& $python -m elysian_fsd.cli extract --if-needed
& $python -m elysian_fsd.cli verify types
& $python -m elysian_fsd.cli prove types
```

`verify` loads the selected resource. `prove` runs temporary deterministic,
no-op, insert, edit, and delete checks and persists a proof only on success.
These checks do not modify installed client resources. Native worker faults
return table-specific errors with Windows status codes; worker processes disable
Windows crash dialogs. `--native-python` selects an explicit worker;
`--python27` remains a command-line compatibility alias.

## Validation on the supplied client

Final validation: **566 regression tests passed** (9 skipped), plus **three
separately enabled native Item Forge integration tests passed**: module/dogma/
type-list membership, ship/native rendered icon, and custom PNG icon. Six skipped
regression cases require legacy client fixtures; the other three are these
opt-in Frontier integration tests. See
`.elysian-suite/runtime/frontier-validation-3502403.json` for the saved results.

The local validation includes all 89 native exports and baseline loads, the
shared bootstrap with `-NoLaunch`, and offscreen construction of all three GUI
windows. A complete sample Item Forge bundle passed changed-record checks and
full digests of untouched records. The client's native SOF engine loaded
1,319 hulls, 123 factions, 130 layouts, and 776 materials. Regression tests cover
Python ABI mismatch rejection, Unicode/bytes,
native worker termination, resource discovery, empty maps, client-specific
profiles, and protocol-4 localization. Generated exports and reports are in
`tools/.elysian-suite/runtime`; the client installation remains the baseline.

Run the regression suite with `pytest` installed in the tool environment:

```powershell
& $python -m pytest tools/ElysianFSD/tests tools/ElysianItemForge/tests tools/SerenityImporter/tests -q
$env:ELYSIAN_FRONTIER_TEST_CLIENT = "D:\carbonengine-stuff_EF\clients\3502403\EVE Frontier"
& $python -m pytest tools/ElysianItemForge/tests/test_frontier_client_integration.py -q
```

The opt-in tests prepare temporary module, ship, and custom-icon bundles,
verify changed and unchanged native records, and leave the installed client
resources intact. The prepared example at
`ElysianItemForge/runtime/frontier-3502403-proof` is also **not installed**.
