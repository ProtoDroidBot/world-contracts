from __future__ import annotations

import pickle
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .models import BuildProfile
from .resource_index import ResourceIndex, ResourceRecord


_LOCALIZATION_PATH = re.compile(
    r"^res:/localizationfsd/localization_fsd_([^/]+)\.pickle$",
    re.IGNORECASE,
)


def _english_locale_rank(record: ResourceRecord) -> tuple[int, str] | None:
    match = _LOCALIZATION_PATH.match(record.logical_path)
    if not match:
        return None
    locale = match.group(1).casefold().replace("_", "-")
    if locale == "en-us":
        return (0, record.logical_path.casefold())
    if locale == "en":
        return (1, record.logical_path.casefold())
    if locale.startswith("en-"):
        return (2, record.logical_path.casefold())
    return None


@dataclass(slots=True)
class NameIdResolver:
    """Resolve FSD localization message IDs from an English client catalog."""

    source_path: Path
    language: str = "en-us"
    _messages: dict[int, Any] | None = field(default=None, init=False, repr=False)

    @classmethod
    def from_profile(cls, profile: BuildProfile) -> "NameIdResolver":
        return cls.from_client(profile.tq_root)

    @classmethod
    def from_client(cls, client_root: Path) -> "NameIdResolver":
        index = ResourceIndex.load(client_root)
        candidates = [
            (rank, record)
            for record in index.records
            if (rank := _english_locale_rank(record)) is not None
        ]
        if not candidates:
            raise FileNotFoundError(
                "No English localization_fsd_en-us/en_us resource is present"
            )
        _rank, record = min(candidates, key=lambda item: item[0])
        locale_match = _LOCALIZATION_PATH.match(record.logical_path)
        locale = (
            locale_match.group(1).casefold().replace("_", "-")
            if locale_match
            else "en-us"
        )
        resolver = cls(index.physical_path(record), locale)
        resolver.load()
        return resolver

    def load(self) -> None:
        with self.source_path.open("rb") as stream:
            payload = pickle.load(stream)
        if (
            not isinstance(payload, tuple)
            or len(payload) != 2
            or not isinstance(payload[1], dict)
        ):
            raise TypeError(
                f"Unexpected localization payload in {self.source_path}"
            )
        language, messages = payload
        normalized_language = str(language).casefold().replace("_", "-")
        if not normalized_language.startswith("en"):
            raise ValueError(
                f"Selected localization catalog is not English: {language!r}"
            )
        self.language = normalized_language
        self._messages = messages

    def resolve(self, message_id: Any) -> str | None:
        if message_id is None or isinstance(message_id, bool):
            return None
        if isinstance(message_id, float) and not message_id.is_integer():
            return None
        try:
            normalized_id = int(message_id)
        except (TypeError, ValueError, OverflowError):
            return None
        if self._messages is None:
            self.load()
        assert self._messages is not None
        entry = self._messages.get(normalized_id)
        if isinstance(entry, (tuple, list)) and entry:
            entry = entry[0]
        if isinstance(entry, bytes):
            entry = entry.decode("utf-8", errors="replace")
        return entry if isinstance(entry, str) and entry else None
