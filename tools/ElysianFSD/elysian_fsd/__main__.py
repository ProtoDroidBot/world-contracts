from __future__ import annotations

from .paths import ensure_local_directories


def main() -> int:
    ensure_local_directories()
    from .ui.app import run

    return run()


if __name__ == "__main__":
    raise SystemExit(main())

