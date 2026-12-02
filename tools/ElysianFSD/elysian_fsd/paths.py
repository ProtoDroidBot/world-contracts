from __future__ import annotations

import sys
from pathlib import Path

from .evejs import configured_client_root, repository_root


APP_ROOT = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent.parent
)
REPO_ROOT = repository_root(APP_ROOT)
RUNTIME_ROOT = APP_ROOT / "runtime"
PROJECTS_ROOT = APP_ROOT / "projects"
PROFILES_ROOT = APP_ROOT / "profiles"
SHARED_RUNTIME_ROOT = REPO_ROOT / "tools" / ".elysian" / "runtime"
SUITE_RUNTIME_ROOT = REPO_ROOT / "tools" / ".elysian-suite" / "runtime"


def ensure_local_directories() -> None:
    for path in (
        RUNTIME_ROOT,
        PROJECTS_ROOT,
        RUNTIME_ROOT / "installations",
        RUNTIME_ROOT / "transactions",
        RUNTIME_ROOT / "logs",
        RUNTIME_ROOT / "verification",
        SHARED_RUNTIME_ROOT / "installations",
        SHARED_RUNTIME_ROOT / "transactions",
        SUITE_RUNTIME_ROOT,
        SUITE_RUNTIME_ROOT / "exports",
    ):
        path.mkdir(parents=True, exist_ok=True)


def default_client_root() -> Path:
    return configured_client_root(REPO_ROOT)


def default_server_root() -> Path:
    return REPO_ROOT / "server"


def default_client_python(client_root: Path | None = None) -> Path:
    """Resolve an interpreter matching the selected client's native loaders."""
    from .client_runtime import resolve_client_python
    from .resource_index import normalize_client_root

    _shared, channel = normalize_client_root(client_root or default_client_root())
    return resolve_client_python(channel / "bin64")


def default_python27() -> Path:
    portable = (
        REPO_ROOT
        / "tools"
        / ".elysian-suite"
        / "runtime"
        / "python27"
        / "python.exe"
    )
    if portable.is_file():
        return portable
    return (
        REPO_ROOT
        / "tools"
        / "ClientCodeGrabberV2"
        / "runtime"
        / "python27"
        / "python.exe"
    )


def default_client_sde_exports() -> Path:
    return REPO_ROOT / "tools" / "ClientSDE" / "exports"
