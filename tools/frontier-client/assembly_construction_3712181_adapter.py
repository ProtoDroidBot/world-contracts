"""Resolve the visuals and material requirements for a placed construction site."""

import builtins as _evejs_construction_builtins


_EVEJS_SHARED_CONSTRUCTION_SITE = 91713
_EVEJS_SHARED_SITE_NATIVE_ASSEMBLY = 88082


def _evejs_install_construction_rendering(namespace):
    space_object = namespace["SpaceObject"]
    original = space_object.GetDNA
    graphics = namespace["gfxutils"]

    def get_dna(self):
        if self.GetTypeID() == _EVEJS_SHARED_CONSTRUCTION_SITE:
            try:
                target_type = getattr(self, "_evejs_construction_render_type", None)
                if target_type is None:
                    remote = self.sm.RemoteSvc("deploymentMgr")
                    targets = remote.get_local_construction_site_render_types([self.id])
                    reported_type = targets.get(self.id) if isinstance(targets, dict) else None
                    if type(reported_type) is int and reported_type > 0:
                        target_type = self._evejs_construction_render_type = reported_type
                if target_type and target_type != _EVEJS_SHARED_SITE_NATIVE_ASSEMBLY:
                    skin = getattr(self.typeData.get("crData"), "skinMaterialSetID", None)
                    dna = graphics.BuildSOFDNAFromTypeID(target_type, materialSetID=skin)
                    if dna:
                        return dna
            except Exception:
                # Older servers and unavailable graphics keep the native model.
                pass
        return original(self)

    space_object.GetDNA = get_dna


def _evejs_install_construction_details(namespace):
    controller = namespace["AssemblyConstructionController"]
    original_init = controller.__init__
    original_cost = controller.get_cost

    def initialize(self, item_id):
        original_init(self, item_id)
        try:
            manager = namespace.get("sm") or getattr(_evejs_construction_builtins, "sm", None)
            remote = manager.RemoteSvc("deploymentMgr")
            details = remote.get_local_construction_site_details(item_id)
        except Exception:
            return
        if not isinstance(details, dict) or details.get("construction_site_type_id") != self._cr_data.typeID:
            return
        target_type = details.get("assembly_type_id")
        cost = details.get("construction_cost")
        if (type(target_type) is not int or target_type <= 0 or not isinstance(cost, dict) or not cost
                or not all(type(type_id) is int and type_id > 0 and type(quantity) is int and quantity > 0
                           for type_id, quantity in cost.items())):
            return
        self._display_type_id = target_type
        self._evejs_construction_cost = dict(cost)

    def get_cost(self):
        cost = getattr(self, "_evejs_construction_cost", None)
        return dict(cost) if cost is not None else original_cost(self)

    controller.__init__ = initialize
    controller.get_cost = get_cost


def _evejs_install_assembly_construction(namespace, member):
    if member == "rendering":
        _evejs_install_construction_rendering(namespace)
    elif member == "details":
        _evejs_install_construction_details(namespace)
