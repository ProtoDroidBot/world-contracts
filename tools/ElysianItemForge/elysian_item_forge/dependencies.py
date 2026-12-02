from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from elysian_fsd.exports import table_export_path
from elysian_fsd.jsonlines import iter_json_values

from .catalog import ClientCatalog, CatalogItem
from .paths import RUNTIME_ROOT


CORE_CLIENT_TABLES = {"types", "typedogma", "iconids"}
CORE_SERVER_DATASETS = {"itemTypes", "typeDogma"}
TYPE_KEYED_TABLES = {
    "types",
    "typedogma",
    "requiredskillsfortypes",
    "typematerials",
    "compressibletypes",
    "spacecomponentsbytype",
    "industry_blueprints",
    "dynamicitemattributes",
}
SUPPORTED_MEMBERSHIP_TABLES = {
    "dynamicitemattributes",
    "manufacturableitems",
    "typelist",
}
# These tables mention a source type as authored content, not as part of the
# type's identity. A clone must not silently become a legacy mission/login
# reward, inherit a cosmetic-license product, or treat a numerically-equal
# type-list ID as an item membership.
OPTIONAL_AUTHORED_REFERENCE_TABLES = {
    "industry_blueprints",
    "missions",
    "seasonalcampaignsloginrewards",
    "shipcosmeticlicenses",
    "spacecomponentsbytype",
}


@dataclass(slots=True)
class DependencyReport:
    type_id: int
    identity_tables: list[str] = field(default_factory=list)
    membership_tables: list[str] = field(default_factory=list)
    structural_references: dict[str, int] = field(default_factory=dict)
    required_client_adapters: list[str] = field(default_factory=list)
    required_server_adapters: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        return not self.required_client_adapters and not self.required_server_adapters


def _contains_type_reference(value, type_id: int, field_name: str = "") -> bool:
    if isinstance(value, dict):
        for key, item in value.items():
            normalized = str(key).casefold()
            type_field = "type" in normalized and normalized != "_key"
            if type_field:
                if item == type_id:
                    return True
                if isinstance(item, list) and type_id in item:
                    return True
                if isinstance(item, dict) and (
                    type_id in item or str(type_id) in item
                ):
                    return True
            if _contains_type_reference(item, type_id, normalized):
                return True
    elif isinstance(value, list):
        if "type" in field_name and type_id in value:
            return True
        return any(_contains_type_reference(item, type_id, field_name) for item in value)
    return False


def discover_dependencies(catalog: ClientCatalog, source: CatalogItem) -> DependencyReport:
    cache_root = RUNTIME_ROOT / "dependency-cache" / str(catalog.profile.build)
    cache_root.mkdir(parents=True, exist_ok=True)
    cache_path = cache_root / f"v5-{source.type_id}.json"
    if cache_path.is_file():
        value = json.loads(cache_path.read_text("utf-8"))
        return DependencyReport(**value)

    report = DependencyReport(
        type_id=source.type_id,
        structural_references={
            "groupID": source.group_id,
            "categoryID": source.category_id,
            **({"marketGroupID": source.market_group_id} if source.market_group_id is not None else {}),
        },
    )
    for table in sorted(catalog.profile.tables.values(), key=lambda item: item.name.casefold()):
        export_path = table_export_path(catalog.export_root, table.name)
        if not export_path:
            continue
        identity = False
        membership = False
        for row in iter_json_values(export_path):
            if not isinstance(row, dict):
                continue
            if (
                table.name.casefold() in TYPE_KEYED_TABLES
                and row.get("_key") == source.type_id
            ):
                identity = True
                break
            if (
                table.name.casefold() == "manufacturableitems"
                and source.type_id in row.get("value", [])
            ):
                membership = True
            if _contains_type_reference(row, source.type_id):
                membership = True
        if identity:
            report.identity_tables.append(table.name)
        elif membership:
            report.membership_tables.append(table.name)

    # Every explicitly type-keyed identity table can use the schema-preserving generic
    # clone adapter. Specialized adapters are only needed when the root is not
    # keyed or a server/runtime collection carries additional behavior.
    report.required_client_adapters = []
    generic_tables = sorted(
        name for name in report.identity_tables if name.casefold() not in CORE_CLIENT_TABLES
    )
    if generic_tables:
        report.warnings.append(
            "Generic identity clone adapters will copy: " + ", ".join(generic_tables)
        )
    unsupported_memberships = sorted(
        name
        for name in report.membership_tables
        if (
            name.casefold() not in SUPPORTED_MEMBERSHIP_TABLES
            and name.casefold() not in OPTIONAL_AUTHORED_REFERENCE_TABLES
        )
    )
    report.required_client_adapters.extend(
        f"{name} membership adapter" for name in unsupported_memberships
    )
    optional_authored = sorted(
        name
        for name in report.membership_tables
        if name.casefold() in OPTIONAL_AUTHORED_REFERENCE_TABLES
    )
    if optional_authored:
        report.warnings.append(
            "Optional authored references are intentionally not cloned: "
            + ", ".join(optional_authored)
        )
    # These categories generally carry recipes, authored behavior, or inventory
    # relationships outside the core item/typeDogma pair.
    specialized = {
        9: "blueprint/industry adapter",
        22: "deployable runtime adapter",
        23: "starbase runtime adapter",
        40: "structure runtime adapter",
        41: "structure module runtime adapter",
        65: "structure fighter adapter",
    }
    if source.category_id in specialized:
        report.required_server_adapters.append(specialized[source.category_id])
    if report.membership_tables:
        report.warnings.append(
            "Membership references are reused unless a selected dependency explicitly needs cloning: "
            + ", ".join(report.membership_tables)
        )
    cache_path.write_text(
        json.dumps(
            {
                "type_id": report.type_id,
                "identity_tables": report.identity_tables,
                "membership_tables": report.membership_tables,
                "structural_references": report.structural_references,
                "required_client_adapters": report.required_client_adapters,
                "required_server_adapters": report.required_server_adapters,
                "warnings": report.warnings,
            },
            indent=2,
        )
        + "\n",
        "utf-8",
    )
    return report
