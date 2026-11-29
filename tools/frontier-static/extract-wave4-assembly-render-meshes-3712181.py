"""Export indexed Stillness 3712181 LOD0 meshes for Gate, Catapult and Turret fitting."""

from assembly_render_meshes_3712181 import MeshSource, write_meshes


# Gates and Catapults share the source SOF hull by size. Their fitting bays are
# assigned separately during layout generation.
HEAVY_GATE = MeshSource(
    26510, "st_gen_02", "st_gen_02v01", "stargate_generic_01",
    "085358827989f8549074c5def61347a7281cf788f2960b95bbef9171a6f9a5e5",
    "10d7478f66af0717e1e243b3bba6b407257a755eb945852611c59e0ad57325f2",
    44, 103943, 58126, mesh_resource="res:/dx9/model/celestial/stargate/generic/st_gen_02/st_gen_02v01.cmf",
)
MINI_GATE = MeshSource(
    28064, "stargate_s_01v01", "dep_stargate_s_01v01", "deployable_generic_01",
    "e0c645a54cfd7a918ca2ac7ba51da463edc5eba30bcaf8c670431a73bba6b751",
    "be28cd7385c3a65667b6ff5baa4cccde143e0a796db1d5bfff5ee5b30191070b",
    44, 15658, 9238, collision_id="st_gen_05v01",
)
SOURCES = {
    84955: HEAVY_GATE,
    88086: MINI_GATE,
    92279: MeshSource(
        28243, "turret_s_01v01", "dep_turret_s_01v01", "deployable_generic_01",
        "7fdab52757a0fb2bbfe5ee5c0492640b1ae7cfe4e4698bcdcf0639283e6c5d8f",
        "9667efb1afe6a621cbf23c7bcc1702f444f79de9c9fc742b2103ddbc328e0d46",
        56, 26492, 15116,
    ),
    92401: MeshSource(
        28244, "turret_m_01v01", "dep_turret_m_01v01", "deployable_generic_01",
        "a86c4837c6b5f03b328440e8551ba5edd87ce14be251553fc4d13b6fbc05083a",
        "211de04b5541f621397fdef3479c1f0e718dae5217ea81659ebf2fb68af9cf40",
        56, 33620, 19556,
    ),
    92404: MeshSource(
        28245, "turret_b_01v01", "dep_turret_b_01v01", "deployable_generic_01",
        "fcd510e006b109d838dde7a1756414d3ef48f2c3ea303acfe99e48105cc57c9b",
        "e861b8afe50d57f0d2e1456a440a1b9f85ef6bda3de27361fe63778cb4b3124a",
        44, 33353, 32258,
    ),
    95627: MINI_GATE,
    95677: HEAVY_GATE,
}


if __name__ == "__main__":
    write_meshes(__doc__, SOURCES)
