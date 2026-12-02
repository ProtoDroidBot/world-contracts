from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterator


def iter_json_values(path: Path) -> Iterator[Any]:
    """Read JSONL, tolerating legacy exports containing literal newlines in strings."""
    decoder = json.JSONDecoder()
    buffer = ""
    with path.open("r", encoding="utf-8", errors="replace", newline="") as stream:
        while True:
            chunk = stream.read(1024 * 1024)
            if chunk:
                buffer += chunk
            if not chunk and not buffer.strip():
                return
            position = 0
            length = len(buffer)
            while position < length:
                while position < length and buffer[position].isspace():
                    position += 1
                if position >= length:
                    buffer = ""
                    break
                try:
                    value, end = decoder.raw_decode(buffer, position)
                except json.JSONDecodeError:
                    if chunk:
                        buffer = buffer[position:]
                        break
                    raise
                yield value
                position = end
            else:
                buffer = ""
            if not chunk:
                if buffer.strip():
                    value, end = decoder.raw_decode(buffer)
                    yield value
                    if buffer[end:].strip():
                        raise ValueError(f"Trailing JSON data in {path}")
                return


def load_jsonl_table(path: Path) -> dict[Any, Any] | list[Any]:
    keyed: dict[Any, Any] = {}
    indexed: list[Any] = []
    mode: str | None = None
    for row in iter_json_values(path):
        if isinstance(row, dict) and "_key" in row:
            if mode not in {None, "keyed"}:
                raise ValueError(f"Mixed JSONL root modes in {path}")
            mode = "keyed"
            normalized = dict(row)
            key = normalized.pop("_key")
            if set(normalized) == {"_value"}:
                normalized = normalized["_value"]
            keyed[key] = normalized
        elif isinstance(row, dict) and "_index" in row:
            if mode not in {None, "indexed"}:
                raise ValueError(f"Mixed JSONL root modes in {path}")
            mode = "indexed"
            normalized = dict(row)
            index = int(normalized.pop("_index"))
            value = normalized["_value"] if set(normalized) == {"_value"} else normalized
            while len(indexed) <= index:
                indexed.append(None)
            indexed[index] = value
        else:
            if mode not in {None, "indexed"}:
                raise ValueError(f"Mixed JSONL root modes in {path}")
            mode = "indexed"
            indexed.append(row)
    return keyed if mode == "keyed" else indexed


def write_jsonl_table(path: Path, records: dict[Any, Any] | list[Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as stream:
        if isinstance(records, dict):
            for key in sorted(records, key=lambda item: (str(type(item)), str(item))):
                value = records[key]
                row = {"_key": key}
                if isinstance(value, dict):
                    row.update(value)
                else:
                    row["_value"] = value
                stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
        else:
            for index, value in enumerate(records):
                row = {"_index": index}
                if isinstance(value, dict):
                    row.update(value)
                else:
                    row["_value"] = value
                stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    temporary.replace(path)

