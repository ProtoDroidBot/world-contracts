# Elysian Item Forge

Elysian Item Forge creates native, removable custom EVE items for the client
configured by EveJS. It is built on the FSD Workbench release gate and will not
package against an unverified or drifted client.

For EVE Frontier 3502403, Item Forge uses the client's own catalog and compiles
client resource bundles through its Python 3.12 loaders. It does not write the
legacy EveJS server/market data described below. See
[Frontier compatibility](../FRONTIER-COMPATIBILITY.md) for this workflow.

## What it creates

A clone can have a new type ID, name, description, icon, dogma values,
required skills, publication state, market placement, and seed stock while
retaining the source item's existing effects and structural dependencies.
Client FSD, localization, icons, resource indexes, EveJS authority data, and
market rows are compiled as one parity-checked bundle.

The catalog contains 26,896 published types for build 3396210. The icon picker
is a searchable, Minecraft-inventory-style grid of 4,621 client icon
definitions with 64-pixel previews, IDs, paths, and usage labels. Icons are
resolved through the real route:

```text
type.iconID -> iconIDs.iconFile -> resfileindex.txt -> ResFiles
```

Ships without `iconID` continue to use EVE's native 3D type-photo rendering.
PNG/WebP masters can be cropped, scaled, tinted, recolored, framed, badged,
previewed at 64/32 pixels, and emitted as validated 64x64 RGBA PNGs.

## IDs and behavior

- Custom type IDs: `340000-349999`
- Custom icon IDs: `900000-999999`
- Localization message IDs: `2000000-2999999`

The type range is intentionally below
`inventorycommon.const.minDustTypeID == 350000`; the client routes IDs at or
above that boundary through the obsolete DUST icon table.

V1 inherits existing effects. Changing their attribute values is supported;
inventing a new effect or mechanic requires the corresponding EveJS runtime
handler. This keeps the client and server honest.

The public EveJS adapter keeps the custom type authoritative for inventory,
fitting, activation, and dogma, while binding outbound special-FX presentation
to the source type. A custom Warp Scrambler therefore sends the native Warp
Scrambler I presentation identity for its inherited space effect instead of
asking the client to invent FX for an unknown type ID.

## Run

Double-click `tools\Launch-Elysian-Tools.bat`, choose **Item Forge**, then:

1. Pick a published source item.
2. Clone it and edit its identity, guided attributes, expert dogma, skills, and
   market settings.
3. Pick an existing icon from the visual inventory or import a master image.
4. Save the portable `.elysianitempack`.
5. Validate, then compile and deploy.

Published packs require EveJS's generated market database. If it is absent,
Item Forge blocks deployment and offers a **Build EveJS market database**
button which opens `tools\market-seederv2\BuildMarketSeedV2.bat`.

The deploy operation captures a clean hashed baseline, writes immutable
content-addressed payloads first, writes resource indexes last, journals each
phase, and owns its server and market rows. **Rollback active Item Forge
bundle** restores original hashes and removes only bundle-owned rows and
unreferenced payloads.

While a pack is installed, `/elysianitems` grants every item in its manifest
through EveJS's normal batch station-hangar inventory path. You must be docked;
ships and ordinary items are persisted exactly like other granted inventory.
The command and FX adapter are installed and removed by the same bundle, so
they cannot be stranded by a successful rollback.

The public EveJS adapter writes static authority under
`_local\gameStore\data`. `_local\gameStore\gamestore.sqlite` remains the
runtime character/item store. Market rows go to
`externalservices\market-server\data\generated\market.sqlite`.
