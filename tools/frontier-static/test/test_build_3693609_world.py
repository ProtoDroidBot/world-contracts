import copy
import importlib.util
import math
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location("world369", Path(__file__).resolve().parents[1] / "build-3693609-world.py")
world369 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(world369)


def fixture():
    regions = {10000001: {"_key": 10000001, "regionID": 10000001, "center": [0, 0, 0], "name": "Region"}}
    constellations = {20000001: {"_key": 20000001, "constellationID": 20000001, "regionID": 10000001, "center": [0, 0, 0]}}
    sid, pid = 30000001, 42000001
    systems = {sid: {"_key": sid, "solarSystemID": sid, "name": "Source", "regionID": 10000001,
        "constellationID": 20000001, "center": [0, 0, 0], "planetItemIDs": [pid], "neighbours": []}}
    points = [([90, 0, 0]), ([110, 0, 0]), ([-100, 0, 0]), ([50, math.sqrt(7500), 0]), ([50, -math.sqrt(7500), 0])]
    content = [{"_key": sid, "solarSystemID": sid, "center": [0, 0, 0], "radius": 1000,
        "habitableZone": [1, 2], "star": {"id": 40000001, "typeID": 45031, "radius": 10, "statistics": {"mass": {"$float": "inf"}}},
        "planets": {str(pid): {"solarSystemID": sid, "typeID": 2016, "radius": 1, "position": [100, 0, 0], "celestialIndex": 1,
            "moons": {"48000001": {"typeID": 14, "radius": .1, "position": [101, 0, 0], "orbitID": pid}},
            "lagrangePoints": {str(pid+360000000+i*10000000): pos for i,pos in enumerate(points,1)},
            "npcStations": {"64000001": {"orbitID": pid, "solarSystemID": sid, "typeID": 85226, "position": [90, 0, 0],
                "lagrangePoint": 412000001, "stationName": "Authored station", "ownerID": 1000442, "operationID": 51}}}}, "stargates": {}}]
    return regions, constellations, systems, content


def lookup(tid):
    group = 6 if tid == 45031 else 7 if tid == 2016 else 8 if tid == 14 else 15 if tid == 85226 else 4870
    return {"sourceGroupID": group, "targetGroupID": group, "targetRadius": 33811, "targetGraphicID": 1}


class World3693609Tests(unittest.TestCase):
    def test_declared_missing_metadata_conversion_preserves_authored_geometry_and_stations(self):
        data = fixture()
        world, counts, _ = world369.convert(*data, {}, lookup, [30000001])
        system, station = world["systems"][0], world["stations"][0]
        self.assertEqual(system["sun"]["position"], {"x": 0, "y": 0, "z": 0})
        self.assertEqual(system["planets"][0]["hostCelestialId"], 40000001)
        self.assertEqual(system["planets"][0]["position"], {"x": 100, "y": 0, "z": 0})
        self.assertEqual(system["planets"][0]["moons"][0]["orbitIndex"], 1)
        self.assertEqual([p["typeId"] for p in system["planets"][0]["lagrangePoints"]], list(range(88163, 88168)))
        self.assertEqual(station["name"], "Authored station")
        self.assertEqual(station["radius"], 33811)
        self.assertEqual(counts["stations"], 1)
        self.assertEqual(counts["primaryOriginConversions"], 1)
        self.assertNotIn("mass", system["sun"])
        self.assertEqual(data[3][0]["star"]["statistics"]["mass"], {"$float": "inf"})

    def test_unknown_hosts_lagrange_identity_geometry_and_type_crosswalk_fail(self):
        for change in [
            lambda d: d[3][0]["planets"]["42000001"].update(hostCelestialID=999),
            lambda d: d[3][0]["planets"]["42000001"]["lagrangePoints"].update({"999": [1, 2, 3]}),
            lambda d: d[3][0]["planets"]["42000001"]["lagrangePoints"].update({"412000001": [-100, 0, 0]}),
            lambda d: d[3][0]["planets"]["42000001"]["moons"]["48000001"].update(orbitID=999),
        ]:
            data=fixture();change(data)
            with self.assertRaises(ValueError):world369.convert(*data,{},lookup,[])
        def invalid_type(tid): return {**lookup(tid), "targetGroupID": 999}
        with self.assertRaisesRegex(ValueError,"Incompatible"):world369.convert(*fixture(),{},invalid_type,[])

    def test_absent_position_is_not_a_generic_fallback_for_companions_or_planets(self):
        data=fixture();primary=data[3][0]["star"]
        data[3][0]["stellarObjects"]={"40000001":primary,"40000002":{"id":40000002,"typeID":45031,"radius":10}}
        with self.assertRaisesRegex(ValueError,"multi-star position"):world369.convert(*data,{},lookup,[])
        data=fixture();del data[3][0]["planets"]["42000001"]["position"]
        with self.assertRaises(KeyError):world369.convert(*data,{},lookup,[])


if __name__ == "__main__":unittest.main()
