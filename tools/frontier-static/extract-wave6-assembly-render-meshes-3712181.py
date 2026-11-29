"""Export indexed Stillness 3712181 LOD0 meshes for the Wave 6 Smart Assemblies."""

from assembly_render_meshes_3712181 import MeshSource, write_meshes


SOURCES = {
    87161: MeshSource(
        28053, "refinery_s_01v01", "dep_refinery_s_01v01", "deployable_generic_01",
        "63dfea2df74cba4dfacd20f516fdd41fdf807c4602c23f2042ec9778877fb7d1",
        "1f1d0a3d83090b969fdcfb1cb05b4c62dc14479df63b5cbddccda2fd9ee9601a",
        56, 69600, 39561,
    ),
    87162: MeshSource(
        28050, "printer_s_01v01", "dep_printer_s_01v01", "deployable_generic_01",
        "76d1688372dcb74e93944a19c800371a694313fe9a91edf7f298e90e28fde156",
        "88b0f227d5824a60b53c11dd006cc8503e98ad175072842c344080f66347983d",
        56, 52429, 30987,
    ),
    88068: MeshSource(
        28033, "assembly_line_s_01v01", "dep_assembly_line_s_01v01", "deployable_generic_01",
        "9ca764035fa9ed37c8baaa8f368cbe605491307a30d09102aee17b8e12a1b759",
        "3397f6754c405e4e5fd11702962b4fc04875ba15fa7e23ad8b3928d8fbb5eb05",
        44, 16158, 13200,
    ),
    88069: MeshSource(
        28056, "shipyard_s_01v01", "dep_shipyard_s_01v01", "deployable_generic_01",
        "7c17baeaf0efb7c657c5f44a9afa0e61d6705ef927cb2012d63c22e76150ae75",
        "ee6e5b284994f6b1c852e438e737a2824a64e0ef7c2cc67528ea1e1304732581",
        56, 128307, 72706,
    ),
    88070: MeshSource(
        28055, "shipyard_m_01v01", "dep_shipyard_m_01v01", "deployable_generic_01",
        "3b7fb548a81618db5780e3037a536af4525305c3853422ef4191344a51db64c9",
        "73f1d52c747c8919ebcd402965dab8a21eb0739a0f63ad44dfc371a1841bde5c",
        44, 12029, 12472,
    ),
    88071: MeshSource(
        28054, "shipyard_b_01v01", "dep_shipyard_b_01v01", "deployable_generic_01",
        "05574e1b41930c4b971bfb624beb2a1e41c48b0011b8348ef3837a0b4a737726",
        "8949522047b4fc8a0014f7ed4fdaec009079dc35112b463e285bd9687277de69",
        44, 40673, 33346,
    ),
    88093: MeshSource(
        28045, "hangar_m_01v01", "dep_hangar_m_01v01", "deployable_generic_01",
        "d6e012bc4056f0d3bf509ff83748faf6e7c3aa8854076d0e549557d9766a5327",
        "73ae8eba0f499e4539840e6a17e61740d22cb2797181261941c76c17da7ac9b8",
        44, 7010, 3452,
    ),
    88094: MeshSource(
        28044, "hangar_b_01v01", "dep_hangar_b_01v01", "deployable_generic_01",
        "1fb395c67f9c1ae2794077d0c120e3547b70bd5a588a8f59fdba1ae1ac5e5b7a",
        "bf6b2fb9b499e49f677f66d386de4e241a56d30a3f3fa1e10055c3b5fedabb6f",
        44, 28115, 13892,
    ),
    91978: MeshSource(
        29354, "clone_facility_m_01", "dep_clone_facility_m", "deployable_generic_01",
        "a1c3ac54a0380a1ea430de7200ff96ef6a38aa68fb3a3070e24ec7df8997f537",
        "c28c2bee4a04eed0d0b5c975f5bddee0128475e9cd4e014b2000e4c914612360",
        44, 15746, 9600,
    ),
}


if __name__ == "__main__":
    write_meshes(__doc__, SOURCES)
