# Selected item and ship conversion

`eve_online_importer.data.plan_types(source, target, type_ids, destination, type_id_map=None)`
stages files and returns a JSON-serializable review plan. It does not install
anything. A blocked plan exposes no replacements, including when some earlier
tables compiled successfully. Source IDs already occupied by target types block
the import unless that selected source type has an explicit stored-ID mapping.

`type_id_map` maps selected donor type IDs to their stored target IDs. Each
stored ID must be a positive uint32 absent from both source and target `types`
tables, and two source IDs cannot share it. This prevents a remapped reference
from becoming ambiguous with an existing donor identity. The original client is
never modified. The plan re-keys `types`, `typedogma`,
`requiredskillsfortypes`, and `spacecomponentsbytype` rows and rewrites explicit
type-ID scalars, vectors, keyed type sets, type-valued dogma attributes, and
type-list memberships. Native checks then prove the effective stored rows and
all pre-existing target rows. The same mapping is projected into server item,
ship, skill, dogma, movement, and type-list authorities.

The planner follows explicit type, group, category, graphics, market, faction,
race, dogma attribute/effect, and required-skill references. It also includes
per-type dogma and space components where supplied by the source. Attribute
units declaring a type or group reference are followed. Existing target
definitions remain authoritative; incompatible behavior definitions block the
conversion. Explicit type-list memberships are converted as described below.
Manufacturing and other EVE activity
systems are outside this conversion scope.

Matching native schema fingerprints permit relocation of source records.
Different schemas use target-native templates, scalar changes, and optional
field removal. Optional presence bits must correlate with every existing target
row, then pass target-native semantic validation. Unsupported fields block,
except the explicitly reported EVE type metadata: certificate templates,
designers, ISIS groups, quotation IDs, and sound IDs. Frontier's `platforms`
field defaults to zero when absent from the source.

Every output table is checked by the target's generated native loader. The
record count must increase by exactly the imported count, each new record must
match its converted values, and the semantic digest of **every existing target
record** must stay unchanged, except for explicitly reported type-list membership
updates. Reusing staged files requires those same fresh
checks. Export caches must match the current build fingerprint, and used native
payloads must match their resource-index hashes. Native workers use interpreters
matching the client's Python ABI; no extraction of `code.ccp` is required.

Conversion visits source lists directly referencing imported type IDs or newly
imported group IDs. Memberships inherited solely from shared Frontier groups or
categories remain governed by Frontier's own lists. For an existing type-list ID
with the same nonempty role name, conversion appends
only required imported type/group IDs. Existing ordering, memberships, and all
other fields remain intact; conflicting inclusion/exclusion or role names block.
New source roles receive target-native records scoped to imported type IDs:
source type/group/category inclusion and exclusion are evaluated for those IDs
and written as explicit type memberships. This does not import unrelated source
items or broaden the list to existing Frontier groups/categories. Unsupported
nested-list and tag selectors block conversion. Optional source display-description
metadata absent from Frontier is omitted with a warning; plain descriptions and
supported localized display names are retained. A new role whose name already
belongs to a different target list ID also blocks. Role changes are reported
separately from imported type records.

Membership vectors, including empty vectors, are encoded using the target's own
layout and checked with its native loader. Verification requires exact full values
for all edited/new roles, the expected total count, and an unchanged digest for
every untouched role. The server adapter stages the corresponding
`clientTypeLists/data.json` authority and checks membership through the actual
server resolver. Adding a source role does not implement its source dungeon or
other gameplay system.

Bundle staging also checks the resource closure needed by these records. Native
inspection uses a private logical resource tree built from the plan's effective
source and retained-target bytes, with size/MD5 verification before each copy.
Private `.red` aliases are supplied for `.black` resources unless the plan
contains an explicit `.red` file. The engine uses a separate cache and cannot
download missing dependencies during this validation. No bundle files are
applied to either client during these checks.

`prepare_bundle(..., convert_geometry=True)` enables GR2-to-CMF conversion by
default. Only imported GR2 resources selected for copying or replacement are
converted. The importer stages additional CMF files and rewrites exact matching
mesh references in imported `.black` and `.red` objects and SOF definitions; original GR2
files remain available to retained objects. Existing CMF resources follow the
requested conflict policy. `--keep-gr2` or the GUI checkbox disables conversion;
the plan records this preference without invoking the converter.

The converter defaults to `REPO_ROOT.parent/toolstorage/gr2-to-cmf/cli.mjs`.
`ELYSIAN_GR2_TO_CMF` can select its script or directory, and `ELYSIAN_NODE` can
select Node.js 22+ independently of PATH. No loss-enabling converter flags are
passed, including `--drop-morph-targets`. Staging checks the output format and
the converter's input/output hashes, sizes, CRC, decoded geometry, skeleton,
and animation verification report. Unsupported inputs remain blockers. The
manifest's `geometryConversion.conversions` records each processed resource and
the effective CMF chosen by the conflict policy, including retained existing
CMFs, with converter warnings preserved. Native geometry and rewritten-reference
checks follow conversion.

Reference rewriting uses the engine's native YAML serialization of the object
graph so it also covers fields unavailable through public Python attributes.
Only exact mapped resource strings are changed in the parsed graph. The engine
loads that graph, saves it through `SaveObject`, reloads the result, and exports
it again for a complete graph comparison. Verification preserves unrelated
values and object structure, including shared nodes and private fields. Objects
with no matching references keep their original staged bytes.

Imported `.black` and `.red` objects must deserialize successfully. Planned `.gr2` and
`.cmf` resources are prepared with a windowless software device and must report
`good`, `prepared`, and a positive mesh count. The report includes mesh names,
areas, bounds, and vertex elements. SOF definitions are merged into the verified
Frontier aggregate, saved, and reloaded to check the added names. Native diagnostics
are retained, including GR2 deprecation messages: a warning alone is not a failed
geometry load, and the engine's GR2 deprecation setting is not relaxed. Reports
under `native-assets/` describe these checks; they do not demonstrate a complete
in-game render, successful fitting, or other gameplay behavior.

Imported localization messages receive unused target IDs. Language dictionaries
use primitive-only pickle decoding, English fallback, and preservation checks
for all existing messages. The report exposes native-verified `convertedRecords`
and English `localizedMessages` for the server adapter.
Shared groups used by imported types carry their target category and English
name in `serverReferenceGroups`, so the server adapter does not require a
separate full native export cache.

There is one explicit behavior conversion: source capacitor attribute 55 in
milliseconds (unit 101) becomes Frontier energy per second (unit 207), using
`capacity / (milliseconds / 1000)`. This preserves nominal full recharge time,
but replaces EVE's nonlinear recharge curve with a linear rate. The report
records the calculation and a warning, and emits a `frontier-linear` server
type override. The server adapter must stage the corresponding runtime support.
Effects that manipulate the old duration block this conversion. Unknown client
effect implementation GUIDs also block; static records cannot prove that a
missing executable implementation exists.
