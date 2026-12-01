#!/usr/bin/env python3
"""Install legacy ship Creation fitting in a verified Stillness archive."""

import argparse
import hashlib
import importlib.util
import json
import marshal
from pathlib import Path
import shutil
import sys
import types
from zipfile import BadZipFile, ZipFile

from patch_frontier_creation_transform import CreationTransformPatchError, rewrite_archive
from patch_frontier_features import FeaturePatchError


BUILD = 3712181
TARGET_BUILD = 3767371
REFLEX_TYPE_ID = 87847
CAPSULE_TYPE_ID = 670
CAPSULE_CATALOG_REVISION = 1
CATALOG_REVISION = 2
ROSTER_CATALOG_REVISION = 1
ROSTER_TYPE_IDS = frozenset((
    81609, 81611, 81808, 81904, 82424, 82425, 82426, 82430,
    87698, 87846, 87847, 87848, 91106, 91107,
))
UNPUBLISHED_CATALOG_REVISION = 1
# Unpublished category-6 rows without a retail Creation template in 3712181.
UNPUBLISHED_LEGACY_TYPE_IDS = frozenset((
    670, 1233, 9854, 9860, 11019, 24702, 71495, 72512, 72636, 72637, 72638,
    72716, 72732, 72734, 72735, 72736, 72737, 73199, 77744, 77745, 77746,
    77747, 77748, 77749, 77750, 77751, 77752, 77777, 77799, 79190, 79191,
    81809, 81810, 81895, 81905, 81906, 81907, 82427, 82428, 82429, 82431,
    82483, 83930, 84213, 84216, 84533, 84534, 84535, 84536, 85036, 85156,
    85157, 85158, 85702, 86368, 87184, 91157, 91158, 91159, 91160, 91161,
    93244, 95748,
))
NON_CONVERTIBLE_UNPUBLISHED_TYPE_IDS = frozenset((670, 95748))
CATALOG_MEMBER = "frontier/creation/common/data_loader.pyc"
INVENTORY_MEMBER = "eve/client/script/ui/shared/item.pyc"
COMMAND_MEMBER = "eve/client/script/ui/eveCommands.pyc"
SANDBOX_MEMBER = "frontier/creation/common/sandbox_dogma_location.pyc"
MESH_MEMBER = "frontier/creation/client/scene/overlay.pyc"
MENU_MEMBER = "frontier/creation/client/management/integration.pyc"
SHIP_MEMBER = "eve/client/script/environment/spaceObject/ship.pyc"
CR_CLASS_MAP_MEMBER = "frontier/crdata/common/class_maps.pyc"
CREATION_SERVICE_MEMBER = "frontier/creation/client/service.pyc"
AIM_PROFILE_MEMBER = "frontier/skillshot/profile.pyc"
AIM_HELD_BEAM_MEMBER = "frontier/skillshot/client/mode/held_beam.pyc"
AIM_GODMA_MEMBER = "eve/client/script/environment/godma.pyc"
FITTING_ADAPTER = Path(__file__).with_name("reflex_creation_3712181_adapter.py")
CATALOG_ADAPTER = Path(__file__).with_name("reflex_creation_3712181_catalog_adapter.py")
SPACE_TURRET_ADAPTER = Path(__file__).with_name("legacy_ship_turrets_3712181_adapter.py")
TURRET_AIM_ADAPTER = Path(__file__).with_name("legacy_turret_aim_3712181_adapter.py")
CATALOG_PATH = (
    Path(__file__).resolve().parents[2]
    / "server/src/services/frontier/data/reflexCreation3712181.json"
)
BOX_CATALOG_PATH = CATALOG_PATH.with_name("legacyCreationBoxes3712181.json")
ROSTER_CATALOG_PATH = CATALOG_PATH.with_name("legacyShipCreations3712181.json")
UNPUBLISHED_CATALOG_PATH = CATALOG_PATH.with_name("unpublishedLegacyShipCreations3712181.json")
CAPSULE_CATALOG_PATH = CATALOG_PATH.with_name("capsuleCreation3712181.json")
BOX_CATALOG_REVISION = 2
PREVIOUS_BOX_CATALOG_REVISION = 1
PREVIOUS_LAYOUT_SHA256 = "76db156248a838b424c52963502387d227caaa4069481bdf6861192301627f7b"
PREVIOUS_BOX_CATALOG_SHA256 = "040c4011fb42b60765aaeee71dd109e7683ec4fcf8ee04d73c9c3d3fcc468c7d"
ROSTER_RECEIPT_FORMAT = "evejs-frontier-legacy-ship-creation-fitting-v9"
AIM_ONLY_CATALOG_KEYS = (
    "legacy_mining_turret_type_ids",
    "legacy_ammoless_mining_turret_type_ids",
    "legacy_disintegrator_turret_type_ids",
)
PREVIOUS_PUBLISHED_RECEIPT = {
    "format": "evejs-frontier-legacy-ship-creation-fitting-v1",
    "layoutRevision": 2,
    "layoutSha256": PREVIOUS_LAYOUT_SHA256,
    "rosterRevision": 1,
    "rosterSha256": "4a064f9cb0a816d707297a06111e3f9a61dd334b6569d9db3629ae9c2bacae09",
    "legacyBoxRevision": PREVIOUS_BOX_CATALOG_REVISION,
    "legacyBoxSha256": PREVIOUS_BOX_CATALOG_SHA256,
}
PREVIOUS_UNPUBLISHED_RECEIPT = {
    **PREVIOUS_PUBLISHED_RECEIPT,
    "format": "evejs-frontier-legacy-ship-creation-fitting-v2",
    "unpublishedRevision": 1,
    "unpublishedSha256": "eef96b9b9ab84f556d59e709d897810c1c0a4a047e9ffb4650aea5d187210ffd",
}
PREVIOUS_CAPSULE_RECEIPT = {
    **PREVIOUS_UNPUBLISHED_RECEIPT,
    "format": "evejs-frontier-legacy-ship-creation-fitting-v3",
    "capsuleRevision": 1,
    "capsuleSha256": "acc03b79933910a03ffad893afd868230af92d2db8fb26e37744e3295a2e06bd",
}
PREVIOUS_EXTERIOR_RECEIPT = {
    **PREVIOUS_CAPSULE_RECEIPT,
    "format": "evejs-frontier-legacy-ship-creation-fitting-v5",
    "legacyBoxRevision": 2,
    "legacyBoxSha256": "9e30bc3d9440cf80523d75c880369a74f434c3a12fa6562053e82ce8986d375c",
}
PREVIOUS_ROSTER_RECEIPTS = {
    "previous-published-fitting": PREVIOUS_PUBLISHED_RECEIPT,
    "previous-unpublished-fitting": PREVIOUS_UNPUBLISHED_RECEIPT,
    "previous-capsule-fitting": PREVIOUS_CAPSULE_RECEIPT,
    "previous-interior-box-fitting": {
        **PREVIOUS_CAPSULE_RECEIPT,
        "format": "evejs-frontier-legacy-ship-creation-fitting-v4",
    },
    "previous-exterior-fitting": PREVIOUS_EXTERIOR_RECEIPT,
    "previous-unnegotiated-space-fitting": {
        **PREVIOUS_EXTERIOR_RECEIPT,
        "format": "evejs-frontier-legacy-ship-creation-fitting-v6",
    },
    "previous-space-fitting": {
        **PREVIOUS_EXTERIOR_RECEIPT,
        "format": "evejs-frontier-legacy-ship-creation-fitting-v7",
    },
    "previous-single-shot-disintegrator-fitting": {
        **PREVIOUS_EXTERIOR_RECEIPT,
        "format": "evejs-frontier-legacy-ship-creation-fitting-v8",
        "legacyBoxSha256": "e69ede0e46bafb5cd3c1c9627a804b4136bd0117d879196bf138c65585163f6e",
    },
}
MODULES = {
    CATALOG_MEMBER: (
        "d9eaa43150a5b9df575aec4dd7653bb8e06cca97f2bec0da87bf721061f260f0",
        CATALOG_ADAPTER,
        "_evejs_install_3712181_reflex_creation_catalog",
    ),
    MESH_MEMBER: (
        "e6cca50d76285aafa77800ed14936ff711f6398a30a44bdcb0240a95e1d4deb9",
        CATALOG_ADAPTER,
        "_evejs_install_3712181_legacy_creation_mesh",
    ),
    MENU_MEMBER: (
        "df85f354484de8014cb80b31fedad8072a3882138b0c0be8726f8b7921bc3085",
        CATALOG_ADAPTER,
        "_evejs_install_3712181_legacy_creation_menu",
    ),
    INVENTORY_MEMBER: (
        "453ad04d0b78027e3224c00e9776bcc162e3f2cd9c8bd63c50a7da523415c4a1",
        FITTING_ADAPTER,
        "_evejs_install_reflex_creation_preview",
    ),
    COMMAND_MEMBER: (
        "cf283c1d6db3b6671c1eb2d27f26d968c4c6a03ac3b77ca542ae626abefd6c7a",
        FITTING_ADAPTER,
        "_evejs_install_reflex_creation_preview",
    ),
    SANDBOX_MEMBER: (
        "3718de56ef7232af803e19b392fcd07515dd13bad4e094a2280ce6cfd749ecd2",
        FITTING_ADAPTER,
        "_evejs_install_reflex_creation_preview",
    ),
    SHIP_MEMBER: (
        "cf8446a12eed3c24a952ca613506e25d76657c8dfe14c4f2fcf88e9f9ab1111c",
        SPACE_TURRET_ADAPTER,
        "_evejs_install_legacy_ship_turrets",
    ),
    CR_CLASS_MAP_MEMBER: (
        "3e9b57bc93b4a561795ac272ba123abd1bb717b1e46f06e8504259ee8085e2ca",
        SPACE_TURRET_ADAPTER,
        "_evejs_install_legacy_ship_composition",
    ),
    CREATION_SERVICE_MEMBER: (
        "7b0a0252a7eee6103421282775f2dfd2426ed6aeeeed42a91de4d92c650c8416",
        SPACE_TURRET_ADAPTER,
        "_evejs_install_legacy_turret_registration",
    ),
    AIM_PROFILE_MEMBER: (
        "fa907507041786e4d57e0e80259125a337dffa85935b872440feaf26d5122d9e",
        TURRET_AIM_ADAPTER,
        "_evejs_register_legacy_turret_aim_profiles",
    ),
    AIM_HELD_BEAM_MEMBER: (
        "f34567126067fabef6d67507ae07ebdfcc5e542a880622e995dc0b8a1cfe4e30",
        TURRET_AIM_ADAPTER,
        "_evejs_handle_legacy_held_beam_charge",
    ),
    AIM_GODMA_MEMBER: (
        "561a86718ffc01267998e343b915a9f40bcd9bd28467b1a14cf88363e2edda96",
        TURRET_AIM_ADAPTER,
        "_evejs_route_legacy_turret_godma_activation",
    ),
}
# 3767371 retained the 3712181 Python payloads with distinct member headers.
TARGET_MEMBER_SHA256 = {
    CATALOG_MEMBER: "55358d137e8a7ba192e629268d97cce1f75504f941d9d9fb616ea728d20f6e2f",
    MESH_MEMBER: "9e10b953007104db804401039cb41233688b97b962d7dae46aabcdffcd75ae77",
    MENU_MEMBER: "ea3ce95dc57bc1573d4e67ef35ff482e3e3ff2dffd14c44d48b05127afe56849",
    INVENTORY_MEMBER: "1783e5480852bf6a021a2d6c5014952029afe2554fe272dfa01df6c6292858d9",
    COMMAND_MEMBER: "641e46938a6b05c7c72e9731ff5f82d7117fcc0044b716bde9f7d23afec196cd",
    SANDBOX_MEMBER: "8d1213ca3534023a0726838dc6dd2d1f4b6afe5d8071cf3714ea249ae1fba768",
    SHIP_MEMBER: "8db875c44980513cbb8b8421b5ab37e267776ae82f43cb1d40fac12779e37f32",
    CR_CLASS_MAP_MEMBER: "7b594fefc05a093f659bb4a8ba2234732210b1d37584eab85de81e10046eee5f",
    CREATION_SERVICE_MEMBER: "f4518125b06656bc1c565b692a82dc53eb9e2eae5865b1dd284c24a6f6fc2ab4",
    AIM_PROFILE_MEMBER: "6c27588ad7e0bc1a88ebdc325fcf437f814fd32ab37a897181d42581b54f8a03",
    AIM_HELD_BEAM_MEMBER: "4547108889326d12ce549c0c5fea72323defe468eed6056f469b7e13bf195c72",
    AIM_GODMA_MEMBER: "ab782879371d52e09820409ec6260ba0c715e8d55bd6d1b370af35014ec965db",
}
BUILD_MODULES = {
    BUILD: MODULES,
    TARGET_BUILD: {name: (digest, *MODULES[name][1:]) for name, digest in TARGET_MEMBER_SHA256.items()},
}
PREVIEW_ONLY_SHA256 = {
    CATALOG_MEMBER: "c1a04591aee53050ea39731d1ab5f57aaed5e1760e5081fadf3b4da7696ce358",
    INVENTORY_MEMBER: "62474809fefebfb0dfe7e6cdc6ec9231fb4af551b3e94352f7587e75de4314be",
}
PREVIOUS_FITTING_SHA256 = {
    CATALOG_MEMBER: "c1a04591aee53050ea39731d1ab5f57aaed5e1760e5081fadf3b4da7696ce358",
    INVENTORY_MEMBER: "0d8a5bd3e3c94a7d24321a3ae6190d9b5c2a5844b042b35720ef60eefc53b356",
    COMMAND_MEMBER: "9c775af82c80ae02a14e888f40005d0b1beb2610be53978f705ecb93911b5a3d",
    SANDBOX_MEMBER: "60be0ae6c5c8798d46b6c487a446dd5072c58988f553348c96246fef9cb2a1a2",
}
PREVIOUS_BOX_FITTING_SHA256 = {
    CATALOG_MEMBER: "c0c471fa31c001a63f47068fef4f16a530cc9c3f04829cedb144c81dcf88534a",
    MESH_MEMBER: "145e516afc554a28490a6617e105cf959700b9d1a5b99bdcd5e4626b175471d7",
    MENU_MEMBER: "ab655b75c6b025bff622302f3be2df38669d9f944708d38b493bd50bd9b80231",
    INVENTORY_MEMBER: "6d34d8eec12021b74ff2c2054cb9f2ed46cee239b30feddb74f516a0eb4a3fc0",
    COMMAND_MEMBER: "610e9529d917d43d89322108e12a0ca599245f2f567aa2c2e847f4d795799cd0",
    SANDBOX_MEMBER: "709242315b6a9786b6b0befbd520710ad2f2a7dc162dc3807e0119218a33b655",
}
PREVIOUS_PUBLISHED_FITTING_SHA256 = {
    CATALOG_MEMBER: "a2f4cc35bb0b2f1a0902d8a7d9e4ce765fa3f12e980a87f9f43b1229801995f3",
    MESH_MEMBER: "3d78ddbad5929ca6b21a8376c900c7f986e725560c30d05b691230ce4c5a50d8",
    MENU_MEMBER: "ed3236202dd2182e233bbdc73e6e0e5bfddfa9c33b21df0ea809913129356d32",
    INVENTORY_MEMBER: "3582c4940fc3b52df417576727120cd527efd7a06a83f4cce4b6c0823583c29e",
    COMMAND_MEMBER: "4bd8c2d96a3d957ff56c6d21b89c9f87c7ced4532be8c8a0a47297aafaf83115",
    SANDBOX_MEMBER: "d3169fa732e9a3bd3b1774912b649a1b935b0cc9fcb10b090d7b4406fc76f5b5",
}
PREVIOUS_UNPUBLISHED_FITTING_SHA256 = {
    CATALOG_MEMBER: "24794f24822e1dce49bec921d099b960df9734ff5ddb22abdb6b5c6bf81b9408",
    MESH_MEMBER: PREVIOUS_PUBLISHED_FITTING_SHA256[MESH_MEMBER],
    MENU_MEMBER: "93b87b46443031979ac2722ed0dfd9d75522d32c12bdee7496177adaf05d04cf",
    INVENTORY_MEMBER: "6543fd84cb5f326ab74943cd94692bef4fc484873d5c7f017ddf6c94ef548e87",
    COMMAND_MEMBER: "f2b832ed89b58caa09ea08991a0bb0fd8b7a44021c33a6cae2d3af4b9d138bec",
    SANDBOX_MEMBER: "dcd48a91aad1c1abef90ecdca01ce32071b21dc15c7a74325e5c286cc0376be6",
}
PREVIOUS_CAPSULE_FITTING_SHA256 = {
    CATALOG_MEMBER: "3c0410974b18b7040b5c57339952a5153b84d7bf6fcaa40021dee94dbd28a36b",
    MESH_MEMBER: "923f81de9c651147395b79693eccf7f99914536580947114b134075bcc868dc9",
    MENU_MEMBER: "3980f7cb8f1adc25f3836adc8d93df522a4bc05553396b6a4861309d24106248",
    INVENTORY_MEMBER: "69e5ca6ba1ba9e0417dc8dd6b837f4c915ce58e59545c45cb79a24c6fa8c5350",
    COMMAND_MEMBER: "cba41ebbf320824769ae38ba00f5f2c9ebd39ec29677bbf3c173e7571e77b3aa",
    SANDBOX_MEMBER: "94904ffe3f0103a7388fdc8e96373f3316fd11bfc2b68ea065385a1ba661ece8",
}
PREVIOUS_INTERIOR_BOX_FITTING_SHA256 = {
    **PREVIOUS_CAPSULE_FITTING_SHA256,
    CATALOG_MEMBER: "9f8bbae1a3717f6feb171eb384b8dc22d35682536543fcf87675056f2c34d973",
    MESH_MEMBER: "3f103d3faac565674e986ad3409ae5abc98d979a0a8ad4a2943c20fae38104b3",
    MENU_MEMBER: "b232dc563506e937b5c799adec0e266ef04290b404e788ac237677ce72d30280",
}
PREVIOUS_EXTERIOR_FITTING_SHA256 = {
    CATALOG_MEMBER: "994ac8afa94be75a23ee62a5ca1510d191c0216075848339450eecc170009d65",
    MESH_MEMBER: "dc683ece1c782bd2f26d107df90fd308c31e5e2490728b268fae852727a323ea",
    MENU_MEMBER: "b1f5f3c8f63ee6d2bbb15159f17ac7ad3da1179bc6b213537dfb1a8e942e3173",
    INVENTORY_MEMBER: "57fcabf7dec5480768791875e6fd726d161c3b7be529d802fcd24c649da90c8a",
    COMMAND_MEMBER: "cb4dd9aee9255c7c4ad59e6f4d461afda94f0be4f07e8cfda263f54851fd49e1",
    SANDBOX_MEMBER: "715d57647d5945156ad96c37292ef6dcb52cb5df08b92b7a159a887677cb0b87",
}
PREVIOUS_UNNEGOTIATED_SPACE_FITTING_SHA256 = {
    **PREVIOUS_EXTERIOR_FITTING_SHA256,
    SHIP_MEMBER: "50b53ae85712027369bb9375e97bb942855f787342195c0607289a743949c2d4",
    CR_CLASS_MAP_MEMBER: "cc1c51a02606759e3a468d8452f4f4c3fbbfe3134dc3b2c6d4f3148b6da59a07",
}
PREVIOUS_SPACE_FITTING_SHA256 = {
    **PREVIOUS_EXTERIOR_FITTING_SHA256,
    SHIP_MEMBER: "76c8680a83b3f52f59b63b1db281b5426626c974dedeab33046bfc3eb443f37a",
    CR_CLASS_MAP_MEMBER: "c22af10dafc15e8c215d9be93928a19b9550244167305738ddf994f48c301fe3",
    CREATION_SERVICE_MEMBER: "ead3cda0f4d481fbc43ce3c1f5e04ebb6ae28e8ebd3fbe04f20e0c1427ffb053",
}
PREVIOUS_SINGLE_SHOT_DISINTEGRATOR_FITTING_SHA256 = {
    **PREVIOUS_EXTERIOR_FITTING_SHA256,
    SHIP_MEMBER: "29d982ec0589d93b7cc779330d8489bc243fd5b9f7f59a9694fd3dfb90dc2d86",
    CR_CLASS_MAP_MEMBER: "799ddc186d54241e57fa2ca9eccd0dfcdd869a8028209a79ff8e0187fdfbd689",
    CREATION_SERVICE_MEMBER: "f947e30a0499a65daa880c569faad6b5a86613d2e33afa4f94a200ae916914af",
    AIM_PROFILE_MEMBER: "4c10571afd4870be485ba50bcb0d2a5f33c31ce39266279205a1800f80c51115",
    AIM_HELD_BEAM_MEMBER: "a2542b49f9ff6b03a33673d32d16554d07862149c7fa6f944883c1399e8d36ca",
    AIM_GODMA_MEMBER: "b7805647f39f000b4155fca68f4270ede08a19e6a2cbae209fae0de605890cf5",
}
PREVIOUS_MEMBER_HASHES = {
    "previous-preview": PREVIEW_ONLY_SHA256,
    "previous-fitting": PREVIOUS_FITTING_SHA256,
    "previous-box-fitting": PREVIOUS_BOX_FITTING_SHA256,
    "previous-published-fitting": PREVIOUS_PUBLISHED_FITTING_SHA256,
    "previous-unpublished-fitting": PREVIOUS_UNPUBLISHED_FITTING_SHA256,
    "previous-capsule-fitting": PREVIOUS_CAPSULE_FITTING_SHA256,
    "previous-interior-box-fitting": PREVIOUS_INTERIOR_BOX_FITTING_SHA256,
    "previous-exterior-fitting": PREVIOUS_EXTERIOR_FITTING_SHA256,
    "previous-unnegotiated-space-fitting": PREVIOUS_UNNEGOTIATED_SPACE_FITTING_SHA256,
    "previous-space-fitting": PREVIOUS_SPACE_FITTING_SHA256,
    "previous-single-shot-disintegrator-fitting": PREVIOUS_SINGLE_SHOT_DISINTEGRATOR_FITTING_SHA256,
}
SOURCE_SENTINEL = b"EVEJS_3712181_REFLEX_CREATION_ORIGINAL_V1"
ADAPTER_SENTINEL = b"EVEJS_3712181_REFLEX_CREATION_ADAPTER_V1"
CATALOG_SENTINEL = b"EVEJS_3712181_REFLEX_CREATION_CATALOG_V1"


def _digest(payload):
    return hashlib.sha256(payload).hexdigest()


def _load_catalog(raw):
    try:
        catalog = json.loads(raw)
        exact_reflex = (
            catalog["build"] == BUILD
            and catalog["revision"] == CATALOG_REVISION
            and catalog["template"]["_key"] == REFLEX_TYPE_ID
            and catalog["parts"][str(REFLEX_TYPE_ID)]["_key"] == REFLEX_TYPE_ID
        )
    except (ValueError, TypeError, KeyError) as error:
        raise CreationTransformPatchError("Invalid Reflex Creation catalog") from error
    if not exact_reflex:
        raise CreationTransformPatchError("Catalog does not describe Reflex on build 3712181")
    return catalog


def _load_roster_catalog(raw):
    try:
        catalog = json.loads(raw)
        ships = catalog["ships"]
        expected = {str(type_id) for type_id in ROSTER_TYPE_IDS - {REFLEX_TYPE_ID}}
        if (catalog["build"] != BUILD or catalog["revision"] != ROSTER_CATALOG_REVISION
                or set(ships) != expected):
            raise ValueError("Unexpected standard legacy ship roster")
        for type_key, ship in ships.items():
            _validate_ship_root(type_key, ship)
    except (ValueError, TypeError, KeyError) as error:
        raise CreationTransformPatchError("Invalid 3712181 standard legacy Creation catalog") from error
    return catalog


def _validate_ship_root(type_key, ship):
    type_id = int(type_key)
    template, parts = ship["template"], ship["parts"]
    root = template["parts"]["0"]
    if (template["_key"] != type_id or set(template["parts"]) != {"0"}
            or root["type_id"] != type_id or tuple(root["position"]) != (0, 0, 0)
            or tuple(root["rotation"]) != (0, 0, 0, 1) or root.get("mirrored")
            or set(parts) != {type_key} or parts[type_key]["_key"] != type_id):
        raise ValueError(f"Unexpected root layout for legacy ship {type_id}")


def _read_unpublished_catalog(boxes):
    raw = UNPUBLISHED_CATALOG_PATH.read_bytes()
    try:
        catalog = json.loads(raw)
        ships, excluded = catalog["ships"], catalog["excluded"]
        expected = {str(type_id) for type_id in UNPUBLISHED_LEGACY_TYPE_IDS}
        if (catalog["build"] != BUILD or type(catalog["revision"]) is not int
                or catalog["revision"] != UNPUBLISHED_CATALOG_REVISION
                or not isinstance(ships, dict) or not ships or not isinstance(excluded, dict)
                or ships.keys() & excluded.keys() or (ships.keys() | excluded.keys()) != expected
                or any(str(type_id) in ships for type_id in
                       NON_CONVERTIBLE_UNPUBLISHED_TYPE_IDS.union(boxes["legacy_box_type_ids"]))):
            raise ValueError("Unexpected unpublished legacy ship roster")
        for type_key, ship in ships.items():
            _validate_ship_root(type_key, ship)
        if any(not isinstance(row, dict) or not isinstance(row.get("reason"), str) or not row["reason"]
               for row in excluded.values()):
            raise ValueError("Incomplete unpublished legacy ship exclusion")
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        raise CreationTransformPatchError("Invalid 3712181 unpublished legacy Creation catalog") from error
    return raw, catalog


def legacy_ship_publication_type_ids():
    boxes = _load_box_catalog(BOX_CATALOG_PATH.read_bytes())
    _, catalog = _read_unpublished_catalog(boxes)
    return tuple(sorted(map(int, catalog["ships"])))


def _read_capsule_catalog():
    raw = CAPSULE_CATALOG_PATH.read_bytes()
    try:
        catalog = json.loads(raw)
        type_key = str(CAPSULE_TYPE_ID)
        _validate_ship_root(type_key, catalog)
        part = catalog["parts"][type_key]
        template = catalog["template"]
        if (catalog["build"] != BUILD or catalog["revision"] != CAPSULE_CATALOG_REVISION
                or catalog["allowedModuleTypeIDs"] != [95679, 95767]
                or len(part["cells"]) != 2 or part["hardpoints"] or part.get("connectors")
                or template["interior_modules"] or template.get("connections")):
            raise ValueError("Unexpected Capsule fitting limits")
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        raise CreationTransformPatchError("Invalid 3712181 Capsule Creation catalog") from error
    return raw, catalog


def _load_box_catalog(raw):
    try:
        catalog = json.loads(raw)
        boxes = catalog["legacy_box_type_ids"]
        turrets = catalog["legacy_turret_type_ids"]
        mining = catalog["legacy_mining_turret_type_ids"]
        ammoless = catalog["legacy_ammoless_mining_turret_type_ids"]
        disintegrators = catalog["legacy_disintegrator_turret_type_ids"]
        if (catalog["build"] != BUILD or catalog["revision"] != BOX_CATALOG_REVISION
                or catalog["mesh_type_id"] != 95325 or catalog["graphic_id"] != 35839):
            raise ValueError("Unexpected legacy Creation module catalog")
        for type_ids in (boxes, turrets, mining, ammoless, disintegrators):
            if (not isinstance(type_ids, list) or not type_ids
                    or any(type(type_id) is not int or type_id <= 0 for type_id in type_ids)
                    or type_ids != sorted(set(type_ids))):
                raise ValueError("Unexpected legacy Creation module type IDs")
        if (set(boxes).intersection(turrets) or (set(boxes) | set(turrets)).intersection(
                ROSTER_TYPE_IDS | UNPUBLISHED_LEGACY_TYPE_IDS | {catalog["mesh_type_id"], 95317})):
            raise ValueError("Legacy Creation module type IDs must be disjoint from each other and the donor types")
        if not set(ammoless) < set(mining) < set(turrets):
            raise ValueError("Legacy manual-aim mining types must be a subset of legacy turrets")
        if set(disintegrators).intersection(mining) or not set(disintegrators) < set(turrets):
            raise ValueError("Legacy combat held beam types must be non-mining legacy turrets")
    except (ValueError, TypeError, KeyError) as error:
        raise CreationTransformPatchError("Invalid 3712181 legacy Creation box catalog") from error
    return catalog


def _read_catalogs():
    sources = {
        "layout": CATALOG_PATH,
        "roster": ROSTER_CATALOG_PATH,
        "boxes": BOX_CATALOG_PATH,
    }
    raw = {name: path.read_bytes() for name, path in sources.items()}
    return raw, _load_catalog(raw["layout"]), _load_roster_catalog(raw["roster"]), _load_box_catalog(raw["boxes"])


def catalog_identity(build=BUILD):
    if build not in BUILD_MODULES:
        raise CreationTransformPatchError(f"Unsupported build for legacy ship Creation fitting: {build}")
    raw, reflex, roster, boxes = _read_catalogs()
    unpublished_raw, unpublished = _read_unpublished_catalog(boxes)
    capsule_raw, capsule = _read_capsule_catalog()
    receipt = {
        "format": ROSTER_RECEIPT_FORMAT,
        "layoutRevision": reflex["revision"],
        "layoutSha256": _digest(raw["layout"]),
        "rosterRevision": roster["revision"],
        "rosterSha256": _digest(raw["roster"]),
        "unpublishedRevision": unpublished["revision"],
        "unpublishedSha256": _digest(unpublished_raw),
        "capsuleRevision": capsule["revision"],
        "capsuleSha256": _digest(capsule_raw),
        "legacyBoxRevision": boxes["revision"],
        "legacyBoxSha256": _digest(raw["boxes"]),
    }
    if build == TARGET_BUILD:
        receipt["clientBuild"] = build
    return receipt


def is_previous_receipt(state, receipt):
    if not isinstance(receipt, dict) or state not in PREVIOUS_MEMBER_HASHES:
        return False
    if state in PREVIOUS_ROSTER_RECEIPTS:
        expected = PREVIOUS_ROSTER_RECEIPTS[state]
        return (all(key in expected or key not in receipt for key in ("capsuleRevision", "capsuleSha256"))
                and all(receipt.get(key) == value for key, value in expected.items()))
    kind = "preview" if state == "previous-preview" else "fitting"
    version = 2 if state == "previous-box-fitting" else 1
    if (receipt.get("format") != f"evejs-frontier-reflex-creation-{kind}-v{version}"
            or receipt.get("layoutRevision") != CATALOG_REVISION
            or receipt.get("layoutSha256") != PREVIOUS_LAYOUT_SHA256):
        return False
    return version == 1 or (
        receipt.get("legacyBoxRevision") == PREVIOUS_BOX_CATALOG_REVISION
        and receipt.get("legacyBoxSha256") == PREVIOUS_BOX_CATALOG_SHA256
    )


def previous_roster_fitting_state(receipt):
    return next((state for state in PREVIOUS_ROSTER_RECEIPTS if is_previous_receipt(state, receipt)), None)


def _retail_member(name, member, expected, build=BUILD):
    if len(member) < 16 or member[:4] != importlib.util.MAGIC_NUMBER:
        raise CreationTransformPatchError(f"Unexpected Python bytecode header for {name}")
    if _digest(member) == expected:
        return member

    try:
        wrapper = marshal.loads(member[16:])
        if not isinstance(wrapper, types.CodeType):
            raise ValueError("Expected a Python code object")
        originals = [
            constant for constant in wrapper.co_consts
            if isinstance(constant, bytes) and _digest(constant) == expected
        ]
    except (EOFError, TypeError, ValueError) as error:
        raise CreationTransformPatchError(f"Invalid wrapped bytecode for {name}") from error
    if len(originals) != 1:
        raise CreationTransformPatchError(f"Unsupported {build} source or patch for {name}")
    return originals[0]


def _build_member(original, adapter_path, installer, catalog=None):
    adapter = compile(
        adapter_path.read_text(encoding="utf-8"),
        f"evejs/{adapter_path.name}",
        "exec",
        dont_inherit=True,
    )
    invocation = f"{installer}(globals())\n"
    payloads = {SOURCE_SENTINEL: original, ADAPTER_SENTINEL: marshal.dumps(adapter)}
    if catalog is not None:
        invocation = (
            "import json as _evejs_reflex_json\n"
            f"{installer}(globals(), _evejs_reflex_json.loads({CATALOG_SENTINEL!r}))\n"
        )
        payloads[CATALOG_SENTINEL] = catalog

    original_code = marshal.loads(original[16:])
    wrapper = compile(
        "import marshal as _evejs_reflex_marshal\n"
        f"exec(_evejs_reflex_marshal.loads({SOURCE_SENTINEL!r}[16:]))\n"
        f"exec(_evejs_reflex_marshal.loads({ADAPTER_SENTINEL!r}))\n"
        + invocation,
        original_code.co_filename,
        "exec",
        dont_inherit=True,
    )
    constants = tuple(
        payloads.get(constant, constant) if isinstance(constant, bytes) else constant
        for constant in wrapper.co_consts
    )
    return original[:16] + marshal.dumps(wrapper.replace(co_consts=constants))


def _archive_members(archive, build=BUILD):
    members = {}
    with ZipFile(archive) as source:
        for name in BUILD_MODULES[build]:
            entries = [entry for entry in source.infolist() if entry.filename == name]
            if len(entries) != 1:
                raise CreationTransformPatchError(f"Expected exactly one {name}")
            members[name] = source.read(entries[0])
    return members


def is_previous_archive(archive, state):
    hashes = PREVIOUS_MEMBER_HASHES[state]
    return all(_digest(member) == hashes.get(name, MODULES[name][0])
               for name, member in _archive_members(archive).items())


def _prepare_archive(archive, build=BUILD):
    if sys.version_info[:2] != (3, 12):
        raise CreationTransformPatchError("Legacy ship Creation fitting requires CPython 3.12")
    if build not in BUILD_MODULES:
        raise CreationTransformPatchError(f"Unsupported build for legacy ship Creation fitting: {build}")
    modules = BUILD_MODULES[build]
    previous_hashes = PREVIOUS_MEMBER_HASHES if build == BUILD else {}
    _, reflex, roster, boxes = _read_catalogs()
    _, unpublished = _read_unpublished_catalog(boxes)
    _, capsule = _read_capsule_catalog()
    ships = {
        key: {"template": ship["template"], "parts": ship["parts"]}
        for key, ship in {**roster["ships"], str(REFLEX_TYPE_ID): reflex, **unpublished["ships"]}.items()
    }
    revisions = dict.fromkeys(roster["ships"], roster["revision"])
    revisions[str(REFLEX_TYPE_ID)] = reflex["revision"]
    revisions.update(dict.fromkeys(unpublished["ships"], unpublished["revision"]))
    fitting_payload = {"layout_revisions": revisions, "legacy_box_revision": boxes["revision"]}
    aim = {key: boxes[key] for key in ("legacy_turret_type_ids", *AIM_ONLY_CATALOG_KEYS)}
    geometry = {key: value for key, value in boxes.items() if key not in AIM_ONLY_CATALOG_KEYS}
    # The shared local catalog keeps its 3712181 provenance. The target has the
    # same native Creation module, hull and graphics compatibility for this catalog.
    payloads = {
        CATALOG_MEMBER: {
            "build": BUILD, "ships": {**ships, str(CAPSULE_TYPE_ID): {
                "template": capsule["template"], "parts": capsule["parts"],
            }}, "legacy_boxes": geometry,
        },
        MESH_MEMBER: geometry,
        MENU_MEMBER: {
            **geometry, "ship_type_ids": sorted(map(int, ships)),
            "capsule_type_id": CAPSULE_TYPE_ID, "capsule_module_type_ids": capsule["allowedModuleTypeIDs"],
        },
        INVENTORY_MEMBER: fitting_payload,
        COMMAND_MEMBER: fitting_payload,
        SANDBOX_MEMBER: {**fitting_payload, "capsule_type_id": CAPSULE_TYPE_ID},
        CR_CLASS_MAP_MEMBER: {"ship_type_ids": sorted(map(int, ships))},
        AIM_PROFILE_MEMBER: aim,
        AIM_HELD_BEAM_MEMBER: aim,
        AIM_GODMA_MEMBER: aim,
    }
    patched = {}
    states = set()
    previous_states = set(previous_hashes)
    for name, member in _archive_members(archive, build).items():
        retail_hash, adapter, installer = modules[name]
        original = _retail_member(name, member, retail_hash, build)
        member_digest = _digest(member)
        previous_states.intersection_update(
            state for state, hashes in previous_hashes.items()
            if member_digest == hashes.get(name, retail_hash)
        )
        payload = payloads.get(name)
        encoded = json.dumps(payload, separators=(",", ":")).encode("utf-8") if payload is not None else None
        replacement = _build_member(original, adapter, installer, encoded)
        if member == original:
            states.add("source")
        elif member == replacement:
            states.add("patched")
        elif any(member_digest == hashes.get(name) for hashes in previous_hashes.values()):
            states.add("outdated")
        else:
            raise CreationTransformPatchError(f"Legacy ship Creation wrapper differs for {name}")
        patched[name] = replacement
    if states in ({"source"}, {"patched"}):
        return states.pop(), patched
    if len(previous_states) == 1:
        return previous_states.pop(), patched
    raise CreationTransformPatchError("Archive contains a partial legacy ship Creation patch")


def inspect_archive(archive, build=BUILD):
    """Return the exact source or complete patched state without writing."""
    return _prepare_archive(archive, build)[0]


def expected_member_hashes(archive, build=BUILD):
    """Calculate deterministic post-patch member hashes without writing."""
    _, members = _prepare_archive(archive, build)
    return {name: _digest(member) for name, member in members.items()}


def patch_archive(archive, *, build=BUILD, dry_run=False, backup=False):
    archive = Path(archive)
    state, members = _prepare_archive(archive, build)
    if dry_run or state == "patched":
        return state
    if backup:
        backup_path = archive.with_name(f"{archive.name}.before-reflex-creation.bak")
        with archive.open("rb") as source, backup_path.open("xb") as target:
            shutil.copyfileobj(source, target)
        shutil.copystat(archive, backup_path)
    rewrite_archive(archive, members)
    if inspect_archive(archive, build) != "patched":
        raise CreationTransformPatchError("Legacy ship Creation patch verification failed")
    return "patched"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--build", type=int, choices=BUILD_MODULES, required=True)
    parser.add_argument("--check", "--dry-run", action="store_true", dest="dry_run")
    parser.add_argument("--backup", action="store_true")
    args = parser.parse_args()
    print(patch_archive(args.archive, build=args.build, dry_run=args.dry_run, backup=args.backup))


if __name__ == "__main__":
    try:
        main()
    except (CreationTransformPatchError, FeaturePatchError, BadZipFile, OSError, SyntaxError) as error:
        print(f"[evejs-frontier] {error}", file=sys.stderr)
        raise SystemExit(1)
