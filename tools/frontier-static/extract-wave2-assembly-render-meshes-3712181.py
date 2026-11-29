"""Export the indexed Stillness 3712181 LOD0 meshes used by Wave 2 assembly fitting."""

from assembly_render_meshes_3712181 import MeshSource, SMALL_WAREHOUSE, write_meshes


# These types resolve to the following graphic and SOF hull rows in the target
# catalog. Each hull asset references the high-detail CMF at mesh_path.
SOURCES = {
    87120: MeshSource(
        28048, "printer_b_01v01", "dep_printer_b_01v01", "deployable_generic_01",
        "34a5c524fc4e10797830e4e812646b8cde4d9e6779f6b8187ca68fad46a13fa8",
        "e31c37a07d80f686a075fb4abbdd64253771f81d51e66cab464402d1e7bd1849",
        44, 1152, 1296,
    ),
    87566: SMALL_WAREHOUSE,
    88063: MeshSource(
        28052, "refinery_m_01v01", "dep_refinery_m_01v01", "deployable_generic_01",
        "32c2bd8e22f79be4b54bb50655f1ca8eaa585f0ed511d8314e46dfc7eed8c658",
        "81b3e0af14b2bb13e6e8f4948e231119c234e80ec337c16e8f87f36cd2bdee8b",
        44, 382, 432,
    ),
    88064: MeshSource(
        28051, "refinery_b_01v01", "dep_refinery_b_01v01", "deployable_generic_01",
        "2e8a23bdaaa66414ab3ef081edd2d8f9979b988d1f9098699645065ba5e5792c",
        "f4e657f310240bfb620eed82d6fa90cdbbd2269698b4e6fed578029689a86b9e",
        44, 480, 540,
    ),
    88067: MeshSource(
        28049, "printer_m_01v01", "dep_printer_m_01v01", "deployable_generic_01",
        "fbb1e4a19faa88259827df9c6a2ce7eb0c16ec5c74be09f41c767383583d545b",
        "0607b41d0ae4f832720a88306368adb787f33204ae4f1bc90bd5e9cc83f77e73",
        44, 864, 972,
    ),
    90184: MeshSource(
        28941, "terminal_s_01v01", "dep_terminal_s_01v01", "structure_generic_01",
        "c262a6540693b6069c66c605024a14032a362e8d757c19998736ffdedd99fcfc",
        "0e815f836e1664b2f771d4483e1fb86a36ae8a2c445fd9144ac5e5a7ff478293",
        56, 62289, 57564,
    ),
}


if __name__ == "__main__":
    write_meshes(__doc__, SOURCES)
