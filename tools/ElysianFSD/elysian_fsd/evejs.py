from __future__ import annotations

import json
import os
import re
from pathlib import Path


def repository_root(start: Path) -> Path:
    """Find the EveJS repository that owns an installed Elysian tool."""
    start = Path(start).resolve()
    for candidate in (start, *start.parents):
        if (
            (candidate / "tools").is_dir()
            and (candidate / "server").is_dir()
            and (
                (candidate / "package.json").is_file()
                or (candidate / "StartServer.bat").is_file()
                or (candidate / "Play.bat").is_file()
            )
        ):
            return candidate
    # Source checkouts and tests do not all ship the public launch scripts.
    for candidate in (start, *start.parents):
        if (candidate / "tools").is_dir() and (candidate / "server").is_dir():
            return candidate
    raise FileNotFoundError(f"{start} is not inside an EveJS repository")


def suite_root(repo_root: Path) -> Path:
    return Path(repo_root).resolve() / "tools" / ".elysian-suite"


def suite_config_path(repo_root: Path) -> Path:
    return suite_root(repo_root) / "config.json"


def load_suite_config(repo_root: Path) -> dict:
    path = suite_config_path(repo_root)
    if not path.is_file():
        return {}
    try:
        value = json.loads(path.read_text("utf-8"))
        return dict(value) if isinstance(value, dict) else {}
    except (OSError, TypeError, ValueError):
        return {}


def save_suite_config(repo_root: Path, values: dict) -> Path:
    path = suite_config_path(repo_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    current = load_suite_config(repo_root)
    current.update(values)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(current, indent=2, ensure_ascii=False) + "\n", "utf-8"
    )
    os.replace(temporary, path)
    return path


def _configured_client_from_batch(repo_root: Path) -> Path | None:
    candidates = (
        repo_root / "tools" / "ClientSETUP" / "scripts" / "EvEJSConfig.bat",
        repo_root / "tools" / "ClientSETUP" / "EvEJSConfig.bat",
    )
    pattern = re.compile(
        r'^\s*set\s+"?EVEJS_CLIENT_PATH=([^"\r\n]+)"?\s*$',
        re.IGNORECASE,
    )
    for path in candidates:
        if not path.is_file():
            continue
        for line in path.read_text("utf-8", errors="replace").splitlines():
            match = pattern.match(line)
            if not match:
                continue
            value = match.group(1).strip()
            value = re.sub(
                r"%EVEJS_REPO_ROOT%",
                lambda _match: str(repo_root),
                value,
                flags=re.IGNORECASE,
            )
            value = os.path.expandvars(value)
            candidate = Path(value)
            if not candidate.is_absolute():
                candidate = repo_root / candidate
            return candidate.resolve()
    return None


def normalize_client_root(path: Path) -> Path:
    """Accept a shared cache, installation parent, or client channel folder."""
    from .resource_index import normalize_client_root as normalize_resource_root

    path = Path(path).expanduser().resolve()
    try:
        return normalize_resource_root(path)[1]
    except FileNotFoundError:
        return path


def configured_client_root(repo_root: Path) -> Path:
    repo_root = Path(repo_root).resolve()
    values = load_suite_config(repo_root)
    configured = (
        os.environ.get("EVEJS_CLIENT_PATH")
        or values.get("clientPath")
    )
    if configured:
        return normalize_client_root(Path(str(configured)))
    batch_value = _configured_client_from_batch(repo_root)
    if batch_value is not None:
        return normalize_client_root(batch_value)
    # Frontier workspaces keep downloaded clients beside the repository.
    # Explicit environment/config/Client Setup choices above remain authoritative.
    client_pool = repo_root.parent / "clients"
    if client_pool.is_dir():
        builds = sorted(
            (item for item in client_pool.iterdir() if item.is_dir() and item.name.isdigit()),
            key=lambda item: int(item.name), reverse=True,
        )
        for build in builds:
            channel = normalize_client_root(build / "EVE Frontier")
            if (channel / "start.ini").is_file() and (channel / "resfileindex.txt").is_file():
                return channel
    return normalize_client_root(repo_root / "client" / "EVE")


def configured_serenity_root(repo_root: Path) -> Path | None:
    configured = (
        os.environ.get("EVEJS_SERENITY_CLIENT_PATH")
        or load_suite_config(repo_root).get("serenityClientPath")
    )
    return Path(str(configured)).expanduser().resolve() if configured else None


def server_data_root(server_or_repo_root: Path) -> Path:
    """Resolve the active public EveJS gameStore data authority.

    Public EveJS prefers `_local/gameStore/data` when present. Elysian
    development checkouts use `server/src/newDatabase/data`; an untouched
    public checkout falls back to `server/src/gameStore/data`.
    """
    value = Path(server_or_repo_root).resolve()
    repo_root = value.parent if value.name.casefold() == "server" else value
    configured = os.environ.get("EVEJS_GAMESTORE_DATA_DIR")
    candidates = [
        Path(configured).resolve() if configured else None,
        repo_root / "_local" / "gameStore" / "data",
        repo_root / "server" / "src" / "newDatabase" / "data",
        repo_root / "server" / "src" / "gameStore" / "data",
    ]
    for candidate in candidates:
        if candidate is not None and (
            (candidate / "itemTypes" / "data.json").is_file()
            or (candidate / "typeDogma" / "data.json").is_file()
        ):
            return candidate
    # The local overlay is the least surprising writable destination for the
    # public release, even before its first Setup run has populated it.
    return repo_root / "_local" / "gameStore" / "data"


def runtime_database(repo_root: Path) -> Path:
    configured = os.environ.get("EVEJS_GAMESTORE_DB")
    if configured:
        return Path(configured).expanduser().resolve()
    return Path(repo_root).resolve() / "_local" / "gameStore" / "gamestore.sqlite"


def market_database(repo_root: Path) -> Path:
    configured = os.environ.get("EVEJS_MARKET_DATABASE")
    if configured:
        return Path(configured).expanduser().resolve()
    return (
        Path(repo_root).resolve()
        / "externalservices"
        / "market-server"
        / "data"
        / "generated"
        / "market.sqlite"
    )


def local_export_root(repo_root: Path, build: int) -> Path:
    return (
        suite_root(repo_root)
        / "runtime"
        / "exports"
        / f"eve-online-client-static-data-{int(build)}-jsonl"
    )


def client_code_root(repo_root: Path) -> Path:
    return Path(repo_root).resolve() / "tools" / "ClientCodeGrabber" / "Latest"
