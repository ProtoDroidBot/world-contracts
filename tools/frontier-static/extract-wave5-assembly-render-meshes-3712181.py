"""Export indexed Stillness 3712181 LOD0 meshes for the Wave 5 Smart Assemblies."""

from assembly_render_meshes_3712181 import MeshSource, write_meshes


SOURCES = {
    88098: MeshSource(
        28058, "totem_s_01v01", "dep_totem_s_01v01", "deployable_generic_01",
        "6ac257610a4b71999f8461be7d794470398eccacb623942db5f98a6cde528649",
        "9511eb61cdb442f421f4dc06f5e2dfb02a438cd0937d9b961703a180ae8ad8f0",
        44, 47057, 19714,
    ),
    88099: MeshSource(
        28059, "totem_s_02v01", "dep_totem_s_02v01", "deployable_generic_01",
        "6fec200de7bb8ee38c2011403c76063de0415d7e97e50872544effb182246261",
        "ab956c37b055ddaa41b0e906425c307bc610ba289c333e6bf12305d988edf031",
        44, 18467, 7991,
    ),
    88100: MeshSource(
        28060, "wall_b_01v01", "dep_wall_b_01v01", "deployable_generic_01",
        "b04b69e2a70df65237851511da4dafbb61ee90fa417684b5793779de175ed31b",
        "1170ae3a18304d144fdd3d5733538a548a6ee6eedb4434c4bef2ac1852cda6c1",
        44, 5417, 3502,
    ),
    88101: MeshSource(
        28061, "wall_b_01v02", "dep_wall_b_01v02", "deployable_generic_01",
        "d2542db1d09240c93583087ab8a50ac37c2e2f9abf6af859d1cbf69c68a8a7ba",
        "b3d3e32ecb3bb3e2d8abdb903ddb918ec0d6cc3237dc77ab3994250e300b97fa",
        44, 5417, 3502,
    ),
    89775: MeshSource(
        28394, "totem_b_01v01", "dep_totem_b_01v01", "deployable_generic_02",
        "e931d74418dedfcfb7ac9117c8dd44a5f94429826a78b1a84306b2ee0f1cdc35",
        "48ff27dea5823e7ed2d0d8d4a46a0c0620d7a7c690faec402fb0c6bea409514a",
        44, 687369, 301336,
    ),
    89776: MeshSource(
        28395, "totem_b_01v02", "dep_totem_b_01v02", "deployable_generic_02",
        "8ad4ec932c650191a52baaca5324fc4dd5a8f838bd25d594141c26f1b94a1212",
        "2e44ad99b179755d49367131d99816d11ab600aa7d2524d0d0ffb61f5e9e81e3",
        44, 363226, 189832,
    ),
    89777: MeshSource(
        28396, "totem_b_02v01", "dep_totem_b_02v01", "deployable_generic_02",
        "a4f52438f83a3935d243da064b1da439476443860026e669946b862d97b85085",
        "e9520a82f752a1450998502e239c9f033b2139e976f91156b4e074b03a626db2",
        32, 337511, 191414,
    ),
    89778: MeshSource(
        28397, "totem_b_02v02", "dep_totem_b_02v02", "deployable_generic_02",
        "1f4ebbad3ff8f79b5290e037c58d32870da15f6dfc6367f65c8783a805de08be",
        "dc4cb26aaead7a8b5c4783ad712c99a8defabf9643e3b6b1a6ac070d81c028d1",
        32, 418510, 175087,
    ),
    89779: MeshSource(
        28398, "totem_m_01v01", "dep_totem_m_01v01", "deployable_generic_03",
        "fb6d1fd2f1159715c776565f44902b1be85b14cb3f11310e300d8f11fae9fd09",
        "8eb2a520e008c1970c88db46370ee5970be4f96006febc69ef30ec92b9f0cf17",
        32, 603225, 265064,
    ),
    89780: MeshSource(
        28399, "totem_m_01v02", "dep_totem_m_01v02", "deployable_generic_03",
        "7f335125880e17fd66a449b56a0d603ae86cff2719cc04eb95ab904749880e95",
        "4a24d5f3ab416d6636bd048bed2a4f0592dfffa7a7424724b07ca5edd2af2f8b",
        32, 662451, 272644,
    ),
}


if __name__ == "__main__":
    write_meshes(__doc__, SOURCES)
