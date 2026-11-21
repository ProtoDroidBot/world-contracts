# Build 3551616 universe donor import for the 3693609 port

Recorded 2026-11-12. The requested donor installation is:

```text
D:\carbonengine-stuff_EF\EveJS-Frontier\clientbuilds\Era6Cycle7x-Umb-3551616\EVE Frontier\stillness
```

Its adjacent `EVE Frontier/ResFiles` cache supplies the indexed resources.
The source remains build/sync **3551616**, branch `//frontier/2026-px-events`.
The intended consumer is the **3693609** port. Importing these records does
not change the executable build or establish a compatible running server world.

## Import and source authority

The source import is written to:

```text
_local/frontier-imports/3551616-for-3693609/
```

The `fsd` tables preserve the donor's `.static` hierarchy, global system
centers, detailed solar-system content and topology. These five tables agree
internally. The completed import contains:

| FSD record | Count |
| --- | ---: |
| Regions / constellations | 274 / 2,163 |
| Systems / primary stars | 24,026 / 24,026 |
| Planets / moons | 83,130 / 148,167 |
| Lagrange points | 415,650 |
| Jumps / reciprocal stargate objects | 3,536 / 7,072 |
| Embedded NPC stations | 103 |

The complete decoded records retain source fields, including stellar objects,
orbital metadata and authored coordinates. Twenty associated native catalogs
are exported separately, including 32,894 types, 1,454 groups, 48 categories,
Dogma, Creation, NPC, station-operation and type-list data. These are donor
catalogs; they do not substitute for a target 3693609 catalog audit.

The donor also packages **448,477 SQLite celestials and 229 NPC stations**.
That snapshot contains different planet identities: of the FSD planet IDs,
68,864 are absent from SQLite, 14,250 belong to a different SQLite system and
only 16 have the same system. The native landscape's parent references align
with the SQLite snapshot. Neither source can supply metadata or parent links
to FSD objects merely because a numeric ID matches. SQLite, native landscape
and the additional legacy `.fsdbinary` resources are retained as separately
attributed source sidecars. The actual import also found location-cache
ownership mappings that conflict with the detailed FSD objects. The location
cache is retained separately with conflict diagnostics; it cannot override
the authoritative FSD parents. Of its 193,471 entries, 55,130 conflict with
FSD ownership, 75 match and 138,266 refer to IDs outside the exported FSD object
set. All destination system IDs exist. These are ownership diagnostics, not
an ID crosswalk.

Three source primary-star mass values, in systems 30000001–30000003, are
positive infinity. Raw JSON records preserve them as `{"$float":"inf"}`;
geometry must remain finite. A later runtime adapter must declare how it
handles this metadata. It must not turn these values into fabricated masses
or silently discard detailed source records.

The raw source also omits all 24,026 primary-star positions, 7,072 gate radii
and 103 station radii. Planet stellar-host fields are absent for all 83,130
planets; the 148,167 moon records omit their own system ID while retaining
their containing planet hierarchy. The manifest records these absences and
sets `geometryComplete:false` and `renderableWorldAccepted:false`. The import
does not borrow missing fields from SQLite or invent coordinates, radii or
stellar parents. An explicit conversion policy is required before runtime use.

The retained landscape sidecar has 23,846 rows, with 35 ecosystems and 393
dungeon templates. The seven legacy binary geography tables remain raw
because matching decoders are unavailable. The 39 output files total
614,208,895 bytes, excluding the manifest. Retail source receipts match before
and after the import.

The existing mixed static extractor rejects this exact donor with a pointer
to the source importer. Its SQLite-to-FSD gate join previously failed on
stargate 60007073, providing a concrete example of the snapshot mismatch.
Historical extractors for other builds retain their existing behavior.

## Reproduce

Use Windows CPython 3.12 x64. The wrapper selects the repository analysis
environment, or an explicitly supplied `EVEJS_FRONTIER_PYTHON312` executable,
with Python environment isolation enabled:

```powershell
npm run build:tools
npm run frontier:import-donor -- --client-root 'clientbuilds/Era6Cycle7x-Umb-3551616/EVE Frontier/stillness'
```

Use `--out` for another destination. `--force` replaces only an importer-owned
output. Source identities, indexed payload hashes, decoder inputs and output
receipts belong to the import manifest. The importer verifies source bytes
again before publication and writes outside the supplied installation.

## Independent verification

The [validation receipt](client-builds/Era6Cycle7x-Umb-3551616/import-for-3693609/validation-receipt.json)
passes independently of the importer and without executing client modules.
It verifies all 39 output files and 785,841 JSONL rows, the 31 selected source
files and all 141 indexed static payloads, exact SQLite rows/columns, and all
seven legacy binary copies. It also decodes the 3,536 original binary jump
records independently, checks their exact coordinates against system centers,
and validates the FSD hierarchy, supplied parent links, reciprocal topology and
type references.

Import manifest SHA-256:

```text
2626933408d8bbbd76ca3ddce2a0d4e62ca540a98f51529018520a91feb1b8a1
```

To repeat the read-only verification:

```powershell
& '_local/frontier-python312/Scripts/python.exe' -I -B tools/frontier-static/verify_frontier_donor_3551616.py --client-root 'clientbuilds/Era6Cycle7x-Umb-3551616/EVE Frontier/stillness' --import '_local/frontier-imports/3551616-for-3693609' --report '_local/frontier-evidence/3551616-donor-verification.json'
```

The new CLI and mixed-source rejection checks pass (14 Node tests), as do
15 focused Python tests (nine importer and six verifier tests). Tools
compilation and type checking pass.

## Remaining integration boundary

This import supplied the selected inputs for the subsequent
[3693609 catalog/world milestone](FRONTIER_3693609_WORLD.md), which now records
the explicit conversion, exact-target decoder checks and isolated server runtime.
The raw donor records and their missing fields remain unchanged. SQLite stations
and landscape placements still require a separately validated composition policy
before use with the FSD galaxy. Client launch, rendering and gameplay have not
been validated by the source import or the server data milestone.
