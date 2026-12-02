# Elysian Merge & Import

Elysian Merge & Import is the suite's standalone migration entry point. It
brings the generic FSD client merger together with the existing FSD editor,
Serenity importer, and EVE Online importer without replacing any of their
format-specific verification.

## Generic FSD merge

Choose a target/root client and a source client, then:

1. **Analyze clients** compares every table by its cFSD schema fingerprint and
   generated native loaders. It also inventories non-FSD files that are
   physically present in the source resource cache but absent from the target
   index. Exact table matches use a lossless binary transplant; differing
   fingerprints are offered through the destination-layout conversion path.
2. Select the importable tables to include.
3. **Stage + native verify** exports both sides through their matching client
   runtimes, preserves every target key collision, and inserts source-only
   integer records. By default, conflicting source rows are counted and skipped;
   they never overwrite the destination row. Enable **Conflicting FSD IDs** to
   retain those donor rows under automatically allocated, unused IDs instead.
   The optional **Matching-ID comparison**
   checkbox compares decoded values for those shared IDs and records equal and
   different totals in the staged report. It also enables strict decoded-value
   comparison for sampled rows after destination-layout conversion. It is
   disabled by default and never changes the target-wins collision policy.
   Native loading, row counts, inserted-key presence, layout proofs, and ID
   migration checks remain mandatory. Resource payloads are not copied, converted,
   or opened as `.black` files in this stage. A cached asset is eligible only
   when its logical path is absent, its filename is absent from both the target
   and the already selected source plan, and its resource/content hash does not
   occur anywhere in the target index. That hash is the cache filename prefix
   before the first underscore; it is distinct from the MD5 suffix/index
   checksum. Duplicate source entries with the same resource/content hash
   import only the first eligible entry. When layouts differ, shared record IDs
   teach the converter the destination shape. Fixed-record field slots and optional presence masks are
   projected into the destination layout in bulk when that projection can be
   proven. Large semantic conversions reuse native-proven destination
   templates while keeping every cloned nested graph inside its owning bucket;
   smaller or exceptional cases use the bounded destination-field compiler,
   which retains destination defaults and omits source-only fields. Every FSD
   result is reloaded through the target's generated loader before it can be
   applied. When localization ID migrations are configured, their language
   pickle payloads and authoritative source-to-stored mapping are compiled
   first; subsequent FSD reference rewrites consume that frozen plan.
4. Review `client-merge-report.json`. After staging, the optional advanced
   **Inspect / edit imported FSD…** button opens only donor rows that Stage 2
   retained. It shows the exact values decoded from the staged binaries by the
   target runtime, including source-to-stored ID mappings. Record values can be
   edited as schema-aware JSON; stored keys remain fixed so the migration plan
   and rewritten references stay coherent. Saving reapplies the authoritative
   migration map to every edited reference, then recompiles every affected
   table, reloads it through the target generated loader, rebuilds its
   content-addressed resource path and indexes, and records before/after hashes
   under `manualFsdEdits` in the report. Closing the dialog or skipping this
   optional step leaves the verified Stage 2 result unchanged.
5. Choose **Apply verified merge**.
   Stage 3 MD5-verifies and copies the planned cache assets, reuses Serenity
   Importer's whitelist-safe compiler to add donor-only message IDs to the
   target localization pickles (or reuses the localization payloads already
   compiled first for ID migration), and updates the target index as part of
   the transaction. By default, imported `.gr2` meshes
   also run through the EVE Online Importer's verified GR2-to-CMF workflow. The
   original GR2 remains available,
   the generated CMF is proof-checked, imported `.black`/`.red` references are
   rewritten through Frontier's native serializer, and each changed CMF is
   loaded by the target runtime before the transaction commits. If the target
   runtime cannot deserialize an older donor object, the report records that
   object and preserves both its original GR2 reference and donor GR2 while
   unrelated conversions continue. Donor GR2 files and unchanged CMFs are
   excluded from that native-validation file list. When the target
   index already contains the corresponding logical `.cmf`, that CMF is
   verified and reused without running the GR2 converter; references are not
   rewritten for that unchanged CMF. The conversion checkbox can retain legacy
   GR2 references when required. A physical
   cache-name collision is relocated to a deterministic content-suffixed name,
   and an identical unindexed blob is reused. Transformed assets are checked
   against the same name, hash, and physical-target invariants before the bundle
   is frozen. Apply checksum-verifies but does not rewrite a target file that
   already contains the intended bytes. The completed report includes
   `geometryConversion` and `localizationMerge` results.

### FSD and localization ID migration

Check **Migrate donor rows whose IDs conflict with target rows** to retain every
conflicting donor row in the selected FSD tables under a different integer key.
The option is disabled by default. When enabled, stored IDs are allocated
deterministically above the IDs already used in the relevant donor and target
namespaces. The target row keeps the original ID, and the migrated donor row and
its known references use the new ID.

Use **Specific ID mappings** only when a particular stored ID is required or a
localization message must be re-keyed. Explicit mappings override automatic
allocation for their source IDs. Enter one or more whitespace- or
comma-separated mappings in this form:

```text
TABLE:SOURCE:STORED
types:2078:900000, localization:595745:990001
```

ID migration must be enabled for these mappings to take effect. An FSD table
named in the field must also be selected in the table list. The
special `localization` namespace re-keys donor message entries in every target
language pickle. Before staging, each source ID must exist and every stored ID
must be a positive 32-bit integer absent from both the donor and target in that
namespace. Stored IDs cannot be shared by two mappings.

Selected donor rows are transplanted under their stored keys without changing
the source client. Known aligned type-keyed roots (`types`, `typeDogma`,
`requiredSkillsForTypes`, and `spaceComponentsByType`) follow a type migration.
Explicit `...ID` and `...IDs` links, known cross-table FSD reference fields, and
localization fields such as `nameID` and `descriptionID` are rewritten in the
imported records. Localization is compiled first and its frozen ID map and
pickle payloads are reused by all later stages, so those FSD links have one
source of truth. Every changed FSD record is checked semantically through the
target generated loader, and localization compilation proves that existing
target message tuples remain exactly unchanged. The staged report records the
   mapping, migrated row/message counts, and rewritten-reference count; allocated
   stored IDs are also retained in the bundle manifest.

The equivalent `elysian-fsd merge-client` command-line option for the separate
matching-value comparison is `--compare-matching-values`.

Localization merging is target-wins at message granularity. Existing target
message tuples and metadata are preserved; a missing translation falls back
to the donor's English text. `localization_fsd_main.pickle` remains untouched,
matching Serenity Importer's localization scope.

Analysis and staging do not change either client. Apply uses the shared Elysian
transaction and ownership system, updates both resource indexes atomically,
updates the `app:/resfileindex.txt` SHA-256 entry in `manifest.dat` in the same
transaction, and captures an exact baseline. Manifest version, path uniqueness,
digest width, and trailer preservation are verified before apply; a missing or
unsupported manifest fails closed. Rollback restores the index and manifest
together and refuses to overwrite later drift.
Asset- and localization-only merges are supported; selecting an FSD table is
not required when the analysis finds cached source-only assets or donor-only
localization entries.

A conversion that has no trustworthy shared template, cannot express a source
value with the destination encoder, or fails native loading is marked
`blocked` for that table. Other selected tables continue through staging; raw
bytes from a mismatched source layout are never copied into the target.

The report separates `source_only_rows`, `inserted_rows`,
`conflicting_rows`, `matching_id_compared_rows`, `matching_id_equal_rows`,
`matching_id_different_rows`, and `rejected_rows`, so a blocked conversion does not
mislabel uncommitted candidates as inserted data.

If the source and target clients use different Python ABIs, choose a matching
native Python executable for each. Leave the fields empty when the shared
runtime resolver already knows both interpreters.

## Python 2 `code.ccp` donors

The merge window can also translate explicitly selected, donor-only modules
from an older Python 2 `code.ccp` for a Python 3 target. Enter one or more
comma- or whitespace-separated archive globs in **Legacy code modules**, for
example `abyss/**` or `eve/client/script/legacy/*.pyc`. The source pattern
matches `.pyj` members as their eventual `.pyc` names.

This is a source-to-source bridge, not a bytecode rewrite:

1. the donor `.pyj` is zlib-expanded to its Python 2 `.pyc`;
2. `uncompyle6` reconstructs Python 2 source in an isolated temporary folder;
3. `fissix` applies the standard Python 2-to-3 syntax fixers;
4. the target client's exact CPython executable compiles and unmarshals the
   translated source; and
5. verified `.pyc` members are appended to a copy of the target archive.

Existing target member names always win. The converter never overwrites a
target module, and it automatically includes missing donor package
`__init__.py` parents. Ambiguous duplicate donor members are excluded. The
staged report records the source, translated-source, and compiled hashes for
every added module. The resulting `code.ccp` participates in the same atomic
apply, exact baseline, drift check, and rollback as FSD and resource changes.
Clear the FSD table selection to create a code-only plan; that mode does not
silently pull in source-only cache assets or localization. Keeping one or more
FSD tables selected composes code conversion with the normal data/resource
merge.

Compilation proves Python 3 syntax and bytecode compatibility only. It cannot
prove that an old EVE service, UI hook, native extension, or Carbon API still
exists in Frontier. Select a coherent package or feature, review the converted
module list, and expect to patch API-level differences for nontrivial features.
No donor top-level code is executed during conversion or verification.

### EVE Online and Project Awakening sources

Legacy EO-style clients are valid read-only merge sources. The browser accepts
an EVE Online `EVE/tq` folder and a Project Awakening `Project
Awakening/nebula` folder; selecting the build folder above either product is
also supported. For example:

```text
D:/carbonengine-stuff_EF/clients/ef/phase3-base/Project Awakening/nebula
```

The example is identified as **Project Awakening / EO-style nebula** during
analysis. Its source ABI is resolved separately from the writable target ABI
(build 2615573 auto-detects Python 2.7), so its generated loaders can export
records without granting the historical build write authority. Resource-cache
assets use the same root-wins collision policy as newer Frontier sources.

## Editing and specialized imports

The **Tools** menu opens the selected target in:

- **Elysian FSD Workbench** for schema-aware record editing;
- **Serenity Importer** for Serenity types, SOF, localization, dependent
  assets, and server data;
- **EVE Online Importer** for selected EVE Online types or indexed resources.

These applications run as isolated processes through the suite bootstrap. That
re-checks the selected client's native runtime before opening tools that need
it, keeps their existing staging, verification, and rollback behavior intact,
and shares the target selected in Merge & Import.

The **Options > Advanced merge options** window contains the optional native
Python overrides, legacy code module globs, conflicting-ID migration and
specific ID mappings, geometry conversion, and matching-ID comparison settings.
The staged FSD inspector is intentionally separate: it becomes available only
after Stage 2 has produced at least one verified imported row, and it never
opens or edits the installed client directly.

Launch it from `tools\Launch-Elysian-Tools.bat`, or run
`Launch-Elysian-Merge-Import.bat` in this folder.

## Saved options and table selections

The window writes its local preferences to
`tools/.elysian-suite/merge-import-config.json` when an analysis or staging run
starts and when the window closes. It restores the last target and source,
native Python overrides, legacy module globs, ID-migration settings, geometry
conversion, and matching-ID comparison on the next launch.

Table selections are stored separately for each target/source client pair.
After those same clients are analyzed again, their previous checked-table set
is restored; a client pair with no saved entry still defaults to selecting all
importable tables. The generated config belongs to local suite state and can be
removed safely to reset these preferences.
