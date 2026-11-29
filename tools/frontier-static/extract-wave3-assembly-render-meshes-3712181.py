"""Export the indexed Stillness 3712181 LOD0 meshes used by Wave 3 assembly fitting."""

from assembly_render_meshes_3712181 import MeshSource, SMALL_WAREHOUSE, write_meshes


SOURCES = {
    77917: MeshSource(
        26307, "smart_storage_01", "dep_smart_storage_01v01", "genericbase",
        "f21e92f65edc0469540b78850162c55060560e0cb8e93eed39c8b27110799d9e",
        "d7507944ae12dd1464d9c3d5f2182c484f8a1c688689aa0b4be016a02a8ee58f",
        24, 90420, 51693,
    ),
    87160: MeshSource(
        28046, "hangar_s_01v01", "dep_hangar_s_01v01", "deployable_generic_01",
        "49e55d6ea4c4ad45854a18e0fe13fabdbb8db4d8d07c7cc54c40979b0222c3cb",
        "a596695597f459119541f5535936d403e4b963d51413858578cf797ef472aa57",
        44, 17669, 8948, collision_id="dep_smart_hangar_01",
    ),
    88082: SMALL_WAREHOUSE,
    88083: MeshSource(
        28063, "warehouse_m_01v01", "dep_warehouse_m_01v01", "deployable_generic_01",
        "a53204b6a2d80c351ab91fce3b2e31c4ac9795cd2690946e6cc729712c86629f",
        "838c4a7fccb3653fc24b078c80cd7ac5ba8d32977c2d5196f06562abe321f615",
        44, 105597, 47685,
    ),
    88092: MeshSource(
        28034, "base_core_01v01", "dep_base_core_01v01", "deployable_generic_01",
        "dd39c2d0566f8b17e21554c1dac5f08843d02f10ff72fb8950d58f4974ac8ac9",
        "eb7f6f46caf8690155805d5e7c20d15021878e83729f151e5ce050f8dd99d6b0",
        44, 75514, 38132,
    ),
    91871: MeshSource(
        29353, "clone_hangar_m_01", "dep_clone_hangar_m", "deployable_generic_01",
        "3c6c88de443e1a31e4cb12ecff519d668280dd0d88581c33bf7e284a3de87197",
        "7be29866afef383aa0d71e49b4929dcb44b8d8dc615c3fdf97b42fc548fc6521",
        44, 4603, 4196,
    ),
}


if __name__ == "__main__":
    write_meshes(__doc__, SOURCES)
