from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .hashing import md5_bytes


@dataclass(frozen=True, slots=True)
class ResourceRecord:
    logical_path: str
    hashed_path: str
    md5: str
    uncompressed_size: int
    compressed_size: int

    @classmethod
    def parse(cls, line: str) -> "ResourceRecord":
        parts = line.rstrip("\r\n").split(",")
        if len(parts) != 5:
            raise ValueError(f"Malformed resource index row: {line[:120]!r}")
        return cls(
            logical_path=parts[0],
            hashed_path=parts[1],
            md5=parts[2].lower(),
            uncompressed_size=int(parts[3]),
            compressed_size=int(parts[4]),
        )

    def render(self) -> str:
        return ",".join(
            (
                self.logical_path,
                self.hashed_path,
                self.md5,
                str(self.uncompressed_size),
                str(self.compressed_size),
            )
        )


CLIENT_CHANNELS = ("stillness", "tq", "utopia", "nebula", "nova")
CLIENT_CONTAINERS = (
    "",
    "EVE Frontier",
    "EVE",
    "Project Awakening",
    "EVE Frontier P4",
    "client/EVE",
    "client/EVE Frontier",
    "client/Project Awakening",
)


def normalize_client_root(path: Path) -> tuple[Path, Path]:
    """Return the shared-cache root and the selected client channel directory.

    Frontier builds use ``stillness``, ``utopia``, ``nebula``, or ``nova``
    where EVE Online uses ``tq``. Historical Project Awakening installations
    commonly use ``Project Awakening/nebula`` below a build folder. A staged
    client can instead have its index and ResFiles in the same folder. Prefer
    the channel order declared in ``CLIENT_CHANNELS`` when the caller supplies
    a shared-cache or product-container root.
    """
    candidate = Path(path).expanduser().resolve()
    candidates = [candidate]
    for relative in CLIENT_CONTAINERS:
        root = candidate / relative
        candidates.extend(root / channel for channel in CLIENT_CHANNELS)
        candidates.append(root)
    for channel in dict.fromkeys(candidates):
        if not (channel / "resfileindex.txt").is_file():
            continue
        for shared in (channel, channel.parent, channel.parent.parent):
            if (shared / "ResFiles").is_dir():
                return shared, channel
        # Keep a useful location for incomplete installations; discovery will
        # report the missing resource files individually.
        return channel.parent, channel
    raise FileNotFoundError(
        f"Could not find resfileindex.txt in {candidate} or its "
        f"{', '.join(CLIENT_CHANNELS)} client directories"
    )


class ResourceIndex:
    def __init__(self, client_root: Path, tq_root: Path, records: list[ResourceRecord]) -> None:
        self.client_root = client_root
        self.tq_root = tq_root
        self.records = records
        self.by_logical = {record.logical_path.casefold(): record for record in records}

    @classmethod
    def load(cls, path: Path) -> "ResourceIndex":
        client_root, tq_root = normalize_client_root(path)
        index_path = tq_root / "resfileindex.txt"
        records = [
            ResourceRecord.parse(line)
            for line in index_path.read_text("utf-8", errors="replace").splitlines()
            if line.strip()
        ]
        return cls(client_root, tq_root, records)

    def get(self, logical_path: str) -> ResourceRecord | None:
        return self.by_logical.get(logical_path.casefold())

    def require(self, logical_path: str) -> ResourceRecord:
        record = self.get(logical_path)
        if record is None:
            raise KeyError(logical_path)
        return record

    def physical_path(self, record_or_path: ResourceRecord | str) -> Path:
        record = (
            record_or_path
            if isinstance(record_or_path, ResourceRecord)
            else self.require(record_or_path)
        )
        return self.client_root / "ResFiles" / Path(record.hashed_path)

    def read(self, record_or_path: ResourceRecord | str, *, verify: bool = True) -> bytes:
        record = (
            record_or_path
            if isinstance(record_or_path, ResourceRecord)
            else self.require(record_or_path)
        )
        payload = self.physical_path(record).read_bytes()
        if verify:
            if len(payload) != record.uncompressed_size:
                raise ValueError(f"Size mismatch for {record.logical_path}")
            if md5_bytes(payload) != record.md5:
                raise ValueError(f"MD5 mismatch for {record.logical_path}")
        return payload

    def fsd_records(self) -> list[ResourceRecord]:
        return sorted(
            (
                record
                for record in self.records
                if record.logical_path.casefold().startswith("res:/staticdata/")
                and record.logical_path.casefold().endswith(".fsdbinary")
            ),
            key=lambda item: item.logical_path.casefold(),
        )

    def render_updated(self, replacements: dict[str, ResourceRecord]) -> bytes:
        normalized = {key.casefold(): value for key, value in replacements.items()}
        lines = [
            normalized.get(record.logical_path.casefold(), record).render()
            for record in self.records
        ]
        return ("\n".join(lines) + "\n").encode("utf-8")

    def render_updated_files(
        self,
        replacements: dict[str, ResourceRecord],
        *,
        append_new_to_primary: bool = True,
    ) -> dict[Path, bytes]:
        normalized = {key.casefold(): value for key, value in replacements.items()}
        outputs: dict[Path, bytes] = {}
        for filename in ("resfileindex.txt", "resfileindex_prefetch.txt"):
            path = self.tq_root / filename
            if not path.is_file():
                continue
            lines = path.read_text("utf-8", errors="replace").splitlines()
            positions: dict[str, int] = {}
            for index, line in enumerate(lines):
                logical = line.split(",", 1)[0].casefold()
                positions[logical] = index
            for logical, record in normalized.items():
                if logical in positions:
                    lines[positions[logical]] = record.render()
                elif filename == "resfileindex.txt" and append_new_to_primary:
                    lines.append(record.render())
            outputs[path] = ("\n".join(lines) + "\n").encode("utf-8")
        return outputs
