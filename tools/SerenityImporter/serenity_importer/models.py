from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass, field, replace
from typing import Any


# What a `canFitShip*` restriction can name. Ships and structures both, because
# EveJS's check is one function over a module and the item it is being fitted
# to, and Upwell service modules name the structures they accept by type ID.
# This is NOT the same list as `ImportAudit.ships`: that one is category 6
# alone because `shipTypes`, `movementAttributes` and `shipDogmaAttributes` are
# keyed on it, and a citadel does not belong in any of them. Two lists because
# two questions, and conflating them is how the structures lost their service
# modules in the first place.
#
# Lives here rather than beside `SEED_CATEGORIES` because `audit.py` imports
# `data.py` and both need this.
FIT_RESTRICTION_HULL_CATEGORIES: frozenset[int] = frozenset({6, 65})


@dataclass(slots=True)
class SourceProfile:
    repository_root: str
    client_root: str
    resfiles_root: str
    export_root: str
    public_export_root: str
    version: str
    build: int
    region: str
    index_sha256: str
    app_name: str = ""
    branch: str = ""


@dataclass(slots=True)
class TargetProfile:
    repository_root: str
    client_root: str
    export_root: str
    public_export_root: str
    version: str
    build: int
    region: str
    index_sha256: str
    app_name: str = ""
    branch: str = ""


@dataclass(slots=True)
class ModelledTypeAudit:
    """A Serenity-only type with a SOF model, and the art closure it drags in.

    Not just hulls. A drone, fighter, structure or MTU carries a `graphicids`
    row structurally identical to a ship's -- `sofHullName`, `sofFactionName`,
    `sofRaceName`, `sofMaterialSetID` and an `iconInfo.folder` -- and every SOF
    root derived from one resolves in the Serenity index exactly as a hull's
    does. So they all take the same path: closure walk, ResFile staging, native
    SOF merge and a `BuildFromDNA` render proof.

    `category_id` is what keeps that separate from the three server documents
    EveJS reads for category 6 alone. See `DataMigrationPlan.ship_type_ids`.
    """

    source_type_id: int
    category_id: int
    name: str
    group_id: int
    group_name: str
    market_group_id: int | None
    graphic_id: int
    sof_hull_name: str
    sof_faction_name: str
    sof_race_name: str
    sof_material_set_id: int | None
    published: bool
    # The client's own English blurb, resolved from `descriptionID` through the
    # same localization the name comes from. Informational only: nothing
    # downstream reads it, and a type whose translation is a stub still audits
    # and imports exactly as one with a paragraph does.
    description: str = ""
    # The same three strings in the client's other languages, keyed by
    # localization language code -- `{"zh": {"name": ..., "groupName": ...,
    # "description": ...}}`. Display only, and English is always the
    # authority: `name`, `group_name` and `description` above are what every
    # compiler and every report reads, so a window showing a hull under its
    # Chinese name still imports the English record. A language the source
    # client does not ship is simply absent here.
    localized: dict[str, dict[str, str]] = field(default_factory=dict)
    source_only_resources: list[str] = field(default_factory=list)
    source_only_bytes: int = 0
    current_resource_conflicts: list[str] = field(default_factory=list)
    missing_source_resources: list[str] = field(default_factory=list)
    missing_target_references: dict[str, list[int]] = field(default_factory=dict)
    import_records: dict[str, list[int]] = field(default_factory=dict)
    membership_records: dict[str, list[int]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)

    @property
    def compatible(self) -> bool:
        return not self.blockers

    @property
    def dna(self) -> str:
        return ":".join(
            value
            for value in (
                self.sof_hull_name,
                self.sof_faction_name,
                self.sof_race_name,
            )
            if value
        )


@dataclass(slots=True)
class ModuleAudit:
    """A Serenity-only module in scope, and how it got there.

    Two paths reach one record. A **hull-restricted** module is reached
    backwards: nothing in a hull's own record points at it, the reference runs
    the other way from the module's ``canFitShipType``/``canFitShipGroup``
    restriction, so the plan's forward closure can never find it and a Marauder
    would arrive without its bastion. A **seeded** module is reached by rule --
    faction meta group, or one of the two precursor rig groups -- because it is
    content in its own right rather than a hull's accessory.

    `origins` is what tells them apart, and a module can carry both.

    Deliberately leaner than ``ModelledTypeAudit``: a module carries no SOF
    hull, so there is no geometry closure, no DNA and no native render gate.
    A module whose MODEL the target lacks is still refused for that reason;
    its icon is not, because `data.py` stages 2D art and proves it landed.
    """

    source_type_id: int
    name: str
    group_id: int
    group_name: str
    market_group_id: int | None
    icon_id: int | None
    graphic_id: int | None
    # Where this module's icon comes from when the target has no `iconids` row
    # for it: the logical path the plan resolves and stages. `None` means the
    # target already has the row, so nothing crosses.
    icon_resource: str | None = None
    description: str = ""
    # Display-only alternates, exactly as on `ModelledTypeAudit`.
    localized: dict[str, dict[str, str]] = field(default_factory=dict)
    fits_type_ids: list[int] = field(default_factory=list)
    restriction: str = "type"
    # "faction", "precursor-rig", "hull-restricted" -- in that order when a
    # module carries more than one. Empty is not a valid state: a module with
    # no origin was never in scope.
    origins: list[str] = field(default_factory=lambda: ["hull-restricted"])
    missing_target_references: dict[str, list[int]] = field(default_factory=dict)
    import_records: dict[str, list[int]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)

    @property
    def compatible(self) -> bool:
        return not self.blockers

    @property
    def selectable(self) -> bool:
        """Whether a partial import may name this module on its own.

        A seeded module may: it is a root, and dropping it drops nothing else.
        A purely hull-restricted one may not, because it was never a choice --
        it entered the plan through the hull it fits, and leaving it behind
        would install a `canFitShipType` pointing at a type this import no
        longer carries.
        """

        return any(origin != "hull-restricted" for origin in self.origins)


@dataclass(slots=True)
class SkinAudit:
    """A Serenity SKIN, for a hull this import installs or one the target has.

    A skin is a **follower**, never a root, and for the same reason a
    hull-restricted module is one: nothing but a hull puts it in the plan. The
    reference runs from the skin's ``types`` list to the hull, so the forward
    closure cannot find it and it has to be reached backwards -- then it leaves
    with the hull it names. There is no `selectable` here at all, because
    unlike a module a skin has no second way in: no rule seeds one.

    There are two hulls it can be reached from, and `origins` records which:

    - ``imported-hull`` -- a Serenity hull this import installs. The original
      ground, and the only one whose hulls a selection can narrow.
    - ``target-hull`` -- a hull the target already flies, for a skin the
      target has no row for at all. 150 of these exist on build 3416949 and
      not one of them also dresses a Serenity hull, but a skin can qualify on
      both and one record carries both lists.

    The second ground is off unless `ImportAudit.target_hull_liveries` is set,
    which is why the hulls are kept in their own field rather than merged into
    `ship_type_ids`: an audit measures what is available, and `skins_in_scope`
    is the single place that says what a build carries.

    Four records make a working skin, and they land in three different places,
    which is what makes this its own audit rather than a field on the hull:

    - the `skins` and `skinmaterials` rows, which EveJS reads from its
      generated ``shipCosmeticsCatalog`` root rather than from client FSD;
    - the `skinlicenses` rows, plus a category-91 `types` row per licence so
      the licence can exist as a hangar item;
    - a `graphicmaterialsets` row, which IS client FSD and rides the ordinary
      table transplant.

    The material set is colours plus up to eight names, and every one of those
    names is a `.black` file -- a faction, a pattern and six materials. They
    stage through the ordinary SOF closure, off `sof.material_set_roots`.
    `sof_faction_resolved` checks the faction specifically, because that is the
    one whose absence leaves the hull in its default livery rather than
    rendering it wrong.
    """

    skin_id: int
    internal_name: str
    skin_material_id: int | None
    material_set_id: int | None
    # The IMPORTED hulls this skin dresses, narrowed to the ones in scope. A
    # skin whose every imported hull left the selection leaves with them,
    # unless it also stands on the target-hull ground below.
    ship_type_ids: list[int] = field(default_factory=list)
    # The hulls the TARGET already has that this skin dresses. Fixed at audit
    # time and never narrowed: a selection is a set of Serenity type IDs and
    # none of these is one, so nothing a selection says can move this list.
    target_hull_type_ids: list[int] = field(default_factory=list)
    # The en-us names of `target_hull_type_ids`, read from the TARGET's own
    # localization. An imported hull has a `ModelledTypeAudit` to be named by
    # and one of the target's does not, so the name is carried here rather
    # than looked up by a window that has no table to look it up in.
    target_hull_names: dict[int, str] = field(default_factory=dict)
    # ``imported-hull``, ``target-hull``, or both.
    origins: list[str] = field(default_factory=list)
    # Straight off the source row. A structure livery installs exactly like a
    # ship one and there is no known way to wear it, so it is counted apart
    # rather than described as working content.
    is_structure_skin: bool = False
    license_type_ids: list[int] = field(default_factory=list)
    sof_faction_name: str | None = None
    sof_race_hint: str | None = None
    # False when the target already carries the `graphicmaterialsets` row, so
    # only the catalogue half crosses.
    material_set_is_new: bool = True
    # Whether `sof_faction_name` resolves in what the APPLIED target will
    # have -- the target's own art, or art this import stages. A faction the
    # target lacks is not a fallback if the source supplies it, because the
    # skin's faction root rides the ordinary SOF closure. Only a faction
    # neither build has leaves the hull in its default livery, and that is a
    # warning rather than a blocker: refusing a hull over one paint job would
    # trade a working ship for a cosmetic.
    sof_faction_resolved: bool = True
    warnings: list[str] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)

    @property
    def compatible(self) -> bool:
        return not self.blockers

    def hulls(self, *, target_hull_liveries: bool) -> list[int]:
        """Every hull this skin dresses under a given switch position.

        The union rather than either list, because one record carries both
        grounds and the catalogue, the client cache and the browse index all
        want one `types` list per skin ID. Two records for one skin would be
        two rows writing over each other.
        """

        if not target_hull_liveries:
            return list(self.ship_type_ids)
        return sorted({*self.ship_type_ids, *self.target_hull_type_ids})


@dataclass(slots=True)
class ImportAudit:
    format: str
    version: int
    source: SourceProfile
    target: TargetProfile
    modelled: list[ModelledTypeAudit]
    unpublished_ship_ids: list[int]
    shared_ship_changes: list[int]
    modules: list[ModuleAudit] = field(default_factory=list)
    # Every skin the audit MEASURED, on either ground. What a build carries is
    # `skins_in_scope`, which is not the same list.
    skins: list[SkinAudit] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    # Whether the Serenity liveries for hulls the target already has are in
    # scope. Off by default, and structurally rather than by convention: with
    # it off, `skins_in_scope` cannot see a target-hull ground at all, so a
    # build made without a selection file is the build this feature did not
    # exist for.
    target_hull_liveries: bool = False

    @property
    def compatible_count(self) -> int:
        return sum(entry.compatible for entry in self.modelled)

    @property
    def ships(self) -> list[ModelledTypeAudit]:
        """The category-6 subset -- the only one EveJS reads ship tables for."""

        return [entry for entry in self.modelled if entry.category_id == 6]

    @property
    def compatible_modules(self) -> list[ModuleAudit]:
        return [module for module in self.modules if module.compatible]

    @property
    def skins_in_scope(self) -> list[SkinAudit]:
        """The skins a build carries, each with the hulls it will dress.

        The one place the target-hull switch is read. Every compiler takes its
        skin scope from here or from `compatible_skins` below, so turning the
        switch off is not a filter applied in four places -- it is a union that
        was never formed.

        `ship_type_ids` is rewritten to that union because it is what the
        catalogue, the client cache row and the browse index all write. A skin
        left with no hull under this switch position is not in scope at all.
        """

        scoped: list[SkinAudit] = []
        for skin in self.skins:
            hulls = skin.hulls(target_hull_liveries=self.target_hull_liveries)
            if not hulls:
                continue
            scoped.append(replace(skin, ship_type_ids=hulls))
        return scoped

    @property
    def compatible_skins(self) -> list[SkinAudit]:
        return [skin for skin in self.skins_in_scope if skin.compatible]

    def restrict_to(
        self,
        type_ids: Iterable[int],
        *,
        target_hull_liveries: bool | None = None,
    ) -> "ImportAudit":
        """A copy of this audit narrowed to `type_ids` and what follows them.

        This is the one place a partial import is expressed. Every stage
        downstream -- the FSD closure, the SOF merge plan, the auxiliary and
        server documents, the market plan and the bundle -- reads its scope off
        an ``ImportAudit`` and nothing re-seeds independently, so narrowing here
        narrows all of them at once. The closure recomputes from the surviving
        roots, which is why no caller has to reason about shared graphics,
        dogma attributes, skills or market groups going unreferenced.

        Selectable are the modelled types and the seeded modules -- everything
        that is a root. A purely hull-restricted module is not named here
        because it was never a choice: it was reached from the hull it fits
        (`audit.hull_restricted_type_ids`), so it follows that hull out of the
        plan. Leaving one behind would install a `canFitShipType` pointing at a
        type this import no longer carries.

        `'The Oldest'` Fighter Support Unit is group-restricted and so fits the
        target's own carriers too. It still goes when its Serenity hull goes:
        nothing but that hull put it in the plan, and the target already has
        its own Fighter Support Units.

        A module that is BOTH -- Mordu's Legion Rapid Torpedo Launcher is
        faction and fits an imported hull -- survives on either ground. Naming
        it keeps it; naming its hull keeps it; naming neither drops it.

        Skins are named here for the same reason hull-restricted modules are
        not: no rule seeds one, so a skin is only ever reached through a hull.
        It is the one follower that gets rewritten rather than merely filtered
        -- see the note beside `skins=` below.

        `target_hull_liveries` is the second half of the scope and the only
        thing here that is not a type ID. `None` leaves it where it is, so
        narrowing an audit twice cannot silently turn it off. It is NOT folded
        into `wanted`: doing that would change what the modelled and module
        filters mean, since a target hull is exactly a type this import does
        not carry.
        """

        wanted = {int(value) for value in type_ids}
        known = {entry.source_type_id for entry in self.modelled} | {
            module.source_type_id
            for module in self.modules
            if module.selectable
        }
        unknown = sorted(wanted - known)
        if unknown:
            raise ValueError(
                "Selection names types this audit did not find: "
                + ", ".join(map(str, unknown))
            )
        return replace(
            self,
            modelled=[
                entry
                for entry in self.modelled
                if entry.source_type_id in wanted
            ],
            modules=[
                module
                for module in self.modules
                if module.source_type_id in wanted
                or any(hull in wanted for hull in module.fits_type_ids)
            ],
            # A skin follows its hulls, and is also *rewritten* to name only
            # the surviving ones. A module could keep its full `fits_type_ids`
            # because that list is a restriction the target reads by name and
            # a stale entry costs nothing; a skin's `types` list is the
            # catalogue's index of which hull can wear it, so an entry for a
            # hull this import no longer carries would put a dead type ID in
            # `shipTypesByTypeID`. Narrowing to empty drops the skin -- unless
            # it also stands on the target-hull ground, whose hulls are not
            # Serenity type IDs and so cannot be in `wanted` at all. Dropping
            # one of those here would produce an audit that carries the skin
            # and a plan that does not, which is the trap this feature had to
            # get past.
            skins=[
                replace(skin, ship_type_ids=surviving)
                for skin, surviving in (
                    (
                        skin,
                        [hull for hull in skin.ship_type_ids if hull in wanted],
                    )
                    for skin in self.skins
                )
                if surviving or skin.target_hull_type_ids
            ],
            target_hull_liveries=(
                self.target_hull_liveries
                if target_hull_liveries is None
                else target_hull_liveries
            ),
        )

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        scoped_skins = self.skins_in_scope
        counts_by_category: dict[int, int] = {}
        for entry in self.modelled:
            counts_by_category[entry.category_id] = (
                counts_by_category.get(entry.category_id, 0) + 1
            )
        value["summary"] = {
            "publishedSerenityOnlyModelledTypes": len(self.modelled),
            "modelledTypesByCategory": dict(sorted(counts_by_category.items())),
            "compatibleModelledTypes": self.compatible_count,
            "blockedModelledTypes": len(self.modelled) - self.compatible_count,
            "unpublishedSerenityOnlyShips": len(self.unpublished_ship_ids),
            "sourceOnlyResourceBytes": sum(
                entry.source_only_bytes for entry in self.modelled
            ),
            "modules": len(self.modules),
            "hullRestrictedModules": sum(
                "hull-restricted" in module.origins
                for module in self.modules
            ),
            "seededModules": sum(
                module.selectable for module in self.modules
            ),
            # Derived from what is in hand, not from a list of the origins
            # that existed when this was written -- a new seeding rule should
            # show up here without a second edit.
            "modulesByOrigin": {
                origin: sum(
                    origin in module.origins for module in self.modules
                )
                for origin in sorted(
                    {
                        origin
                        for module in self.modules
                        for origin in module.origins
                    }
                )
            },
            "compatibleModules": len(self.compatible_modules),
            # Everything below counts what this build CARRIES, so it reads
            # `skins_in_scope` rather than `skins`. The measured totals are
            # reported separately, because "150 available, 0 taken" and "no
            # such skins exist" are different answers.
            "skins": len(scoped_skins),
            "compatibleSkins": len(self.compatible_skins),
            "skinLicenceTypes": len(
                {
                    licence
                    for skin in scoped_skins
                    for licence in skin.license_type_ids
                }
            ),
            "skinMaterialSetsToInsert": len(
                {
                    skin.material_set_id
                    for skin in scoped_skins
                    if skin.material_set_is_new and skin.material_set_id
                }
            ),
            "skinsWithUnresolvedSofFaction": sum(
                not skin.sof_faction_resolved for skin in scoped_skins
            ),
            # A structure livery installs exactly like a ship one and nothing
            # in EveJS is known to read `isStructureSkin`, so it is counted
            # apart rather than described as content that works.
            "structureSkins": sum(
                skin.is_structure_skin for skin in scoped_skins
            ),
            "shipSkins": sum(
                not skin.is_structure_skin for skin in scoped_skins
            ),
            "skinsByOrigin": {
                origin: sum(origin in skin.origins for skin in scoped_skins)
                for origin in sorted(
                    {origin for skin in scoped_skins for origin in skin.origins}
                )
            },
            "targetHullLiveries": self.target_hull_liveries,
            "targetHullLiveriesAvailable": sum(
                "target-hull" in skin.origins for skin in self.skins
            ),
        }
        for entry, serialized in zip(
            self.modelled, value["modelled"], strict=True
        ):
            serialized["compatible"] = entry.compatible
            serialized["dna"] = entry.dna
        for module, serialized in zip(
            self.modules, value["modules"], strict=True
        ):
            serialized["compatible"] = module.compatible
            serialized["selectable"] = module.selectable
        return value
