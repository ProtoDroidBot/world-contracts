from __future__ import annotations

import copy
import uuid
from dataclasses import dataclass, field
from typing import Any

from elysian_fsd.models import utc_now


@dataclass(slots=True)
class CustomItem:
    item_id: str
    source_type_id: int
    name: str
    description: str
    target_type_id: int | None = None
    target_icon_id: int | None = None
    native_icon_id: int | None = None
    inherit_no_icon: bool = False
    name_message_id: int | None = None
    description_message_id: int | None = None
    published: bool = True
    market_group_id: int | None = None
    market_seed_station_id: int = 60_003_760
    market_seed_price: float | None = None
    market_seed_quantity: int = 100_000
    presentation_type_id: int | None = None
    dogma_overrides: dict[int, float] = field(default_factory=dict)
    required_skills: dict[int, int] = field(default_factory=dict)
    field_overrides: dict[str, Any] = field(default_factory=dict)
    translations: dict[str, dict[str, str]] = field(default_factory=dict)
    cloned_dependencies: list[str] = field(default_factory=list)
    icon_master: str | None = None

    @property
    def effective_icon_id(self) -> int | None:
        """Existing client icon ID, or the allocated ID for an imported icon."""
        return self.native_icon_id if self.native_icon_id is not None else self.target_icon_id

    @classmethod
    def create(cls, source_type_id: int, source_name: str) -> "CustomItem":
        return cls(
            item_id=str(uuid.uuid4()),
            source_type_id=source_type_id,
            name=f"{source_name} — Custom",
            description=f"A custom variant of {source_name}.",
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "itemId": self.item_id,
            "sourceTypeId": self.source_type_id,
            "name": self.name,
            "description": self.description,
            "targetTypeId": self.target_type_id,
            "targetIconId": self.target_icon_id,
            "nativeIconId": self.native_icon_id,
            "inheritNoIcon": self.inherit_no_icon,
            "nameMessageId": self.name_message_id,
            "descriptionMessageId": self.description_message_id,
            "published": self.published,
            "marketGroupId": self.market_group_id,
            "marketSeedStationId": self.market_seed_station_id,
            "marketSeedPrice": self.market_seed_price,
            "marketSeedQuantity": self.market_seed_quantity,
            "presentationTypeId": self.presentation_type_id,
            "dogmaOverrides": {str(key): value for key, value in sorted(self.dogma_overrides.items())},
            "requiredSkills": {
                str(key): value for key, value in sorted(self.required_skills.items())
            },
            "fieldOverrides": self.field_overrides,
            "translations": self.translations,
            "clonedDependencies": self.cloned_dependencies,
            "iconMaster": self.icon_master,
        }

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "CustomItem":
        return cls(
            item_id=str(value["itemId"]),
            source_type_id=int(value["sourceTypeId"]),
            name=str(value["name"]),
            description=str(value.get("description", "")),
            target_type_id=int(value["targetTypeId"]) if value.get("targetTypeId") is not None else None,
            target_icon_id=int(value["targetIconId"]) if value.get("targetIconId") is not None else None,
            native_icon_id=(
                int(value["nativeIconId"])
                if value.get("nativeIconId") is not None
                else None
            ),
            inherit_no_icon=bool(value.get("inheritNoIcon", False)),
            name_message_id=int(value["nameMessageId"]) if value.get("nameMessageId") is not None else None,
            description_message_id=(
                int(value["descriptionMessageId"]) if value.get("descriptionMessageId") is not None else None
            ),
            published=bool(value.get("published", True)),
            market_group_id=(
                int(value["marketGroupId"]) if value.get("marketGroupId") is not None else None
            ),
            market_seed_station_id=int(
                value.get("marketSeedStationId", 60_003_760)
            ),
            market_seed_price=(
                float(value["marketSeedPrice"])
                if value.get("marketSeedPrice") is not None
                else None
            ),
            market_seed_quantity=int(value.get("marketSeedQuantity", 100_000)),
            presentation_type_id=(
                int(value["presentationTypeId"])
                if value.get("presentationTypeId") is not None
                else None
            ),
            dogma_overrides={
                int(key): float(item) for key, item in dict(value.get("dogmaOverrides", {})).items()
            },
            required_skills={
                int(key): int(item)
                for key, item in dict(value.get("requiredSkills", {})).items()
            },
            field_overrides=copy.deepcopy(value.get("fieldOverrides", {})),
            translations=copy.deepcopy(value.get("translations", {})),
            cloned_dependencies=list(value.get("clonedDependencies", [])),
            icon_master=value.get("iconMaster"),
        )


@dataclass(slots=True)
class ItemPack:
    project_id: str
    name: str
    build: int = 3444265
    items: list[CustomItem] = field(default_factory=list)
    notes: str = ""
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)

    @classmethod
    def create(cls, name: str, build: int = 3444265) -> "ItemPack":
        return cls(project_id=str(uuid.uuid4()), name=name, build=int(build))

    def to_manifest(self) -> dict[str, Any]:
        return {
            "format": "elysian-item-pack",
            "version": 1,
            "projectId": self.project_id,
            "name": self.name,
            "build": self.build,
            "notes": self.notes,
            "createdAt": self.created_at,
            "updatedAt": self.updated_at,
            "items": [item.to_dict() for item in self.items],
        }
