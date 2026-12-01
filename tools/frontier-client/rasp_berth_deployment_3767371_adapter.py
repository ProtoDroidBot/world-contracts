"""Expose the server-authorized regular Berth in the 3767371 build menu."""

from types import FunctionType as _evejs_berth_function
from types import SimpleNamespace as _evejs_berth_namespace


def _evejs_install_rasp_berth_deployment(namespace):
    try:
        browse = namespace["BrowseViewMode"]
        original = browse._initialize_build_entries
        native_types = namespace["evetypes"]
        native_cost = namespace["get_construction_cost"]
    except (AttributeError, KeyError):
        return

    berth_type = 88070
    site_type = 91706
    scoped_types = _evejs_berth_namespace(
        IsPublished=lambda type_id: type_id == berth_type or native_types.IsPublished(type_id),
    )
    try:
        with_berth = _evejs_berth_function(
            original.__code__, dict(original.__globals__, evetypes=scoped_types),
            original.__name__, original.__defaults__, original.__closure__,
        )
    except (AttributeError, TypeError):
        return

    def initialize(self):
        if self._build_entries:
            return original(self)
        try:
            session = self._session
            character_id = session.charid
            rows = None
            if character_id:
                deployment = self._service_manager.RemoteSvc("deploymentMgr")
                rows = deployment.get_local_smart_assembly_build_catalog()
        except Exception:
            return original(self)

        if self._session is session and session.charid == character_id and isinstance(rows, (list, tuple)):
            for row in rows:
                if (isinstance(row, dict) and row.get("type_id") == berth_type
                        and row.get("build_enabled") is True
                        and row.get("construction_site_type_id") == site_type):
                    try:
                        cost = native_cost(site_type)
                    except Exception:
                        continue
                    if cost and row.get("construction_cost") == cost:
                        return with_berth(self)
        return original(self)

    browse._initialize_build_entries = initialize
