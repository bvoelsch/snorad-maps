import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import build  # noqa: E402

ABASIN = (39.6102675, -105.8913495, 39.6456202, -105.8574222)
# Matches the app's OverpassQueriesTest (expanded bbox 39.60128,-105.90302,39.65460,-105.84576).
EXPECTED = ('[out:json][timeout:60];(way["piste:type"~"^(downhill|nordic|skitour)$"](39.60128,-105.90302,39.65460,-105.84576);'
            'relation["piste:type"~"^(downhill|nordic|skitour)$"](39.60128,-105.90302,39.65460,-105.84576);'
            'way["aerialway"](39.60128,-105.90302,39.65460,-105.84576);'
            'relation["route"="piste"](39.60128,-105.90302,39.65460,-105.84576);'
            'way["highway"](39.60128,-105.90302,39.65460,-105.84576);'
            'way(461239598););out geom;')


class BuildTest(unittest.TestCase):
    def test_bbox_expansion(self):
        e = build.expand_bbox(*ABASIN)
        for got, want in zip(e, (39.60128, -105.90302, 39.65460, -105.84576)):
            self.assertAlmostEqual(got, want, places=5)

    def test_pack_query_matches_app(self):
        self.assertEqual(build.pack_query(*ABASIN, "osm-way-461239598"), EXPECTED)

    def test_pack_query_relation_and_no_id(self):
        self.assertIn("relation(5););out geom;", build.pack_query(*ABASIN, "osm-relation-5"))
        self.assertTrue(build.pack_query(*ABASIN, "bogus").endswith(");out geom;"))
        self.assertNotIn("way(461239598)", build.pack_query(*ABASIN))

    def test_classifier(self):
        c = build.classify_response
        self.assertEqual(c(200, '{"elements":[]}')[0], True)
        for s in (429, 502, 503, 504, None):
            self.assertEqual(c(s, "")[:2], (False, True))
        self.assertEqual(c(200, "<html>busy</html>")[:2], (False, True))
        self.assertEqual(c(200, '<?xml version="1.0"?><osm>')[:2], (False, True))
        self.assertEqual(c(200, '{"remark":"runtime error: Query timed out","elements":[]}')[:2], (False, True))
        self.assertEqual(c(200, '{"remark":"note","elements":[]}')[0], True)
        self.assertEqual(c(400, "bad")[:2], (False, False))

    def test_index_entry_shape(self):
        r = {"id": "osm-way-1", "name": "X", "south": 1.0, "west": 2.0, "north": 3.0, "east": 4.0}
        e = build.index_entry(r, "osm-way-1.overpass.json.gz", b"abc", "2026-01-01T00:00:00Z")
        self.assertEqual(set(e), {"id", "name", "bbox", "centroid", "file", "bytes", "sha256", "dataTimestamp"})
        self.assertEqual(e["centroid"], {"lat": 2.0, "lon": 3.0})
        self.assertEqual(e["bytes"], 3)
        self.assertEqual(e["sha256"], "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")

    def test_element_to_resort(self):
        el = {"type": "way", "id": 7, "tags": {"name": "N"},
              "bounds": {"minlat": 1, "minlon": 2, "maxlat": 3, "maxlon": 4}}
        self.assertEqual(build.element_to_resort(el)["id"], "osm-way-7")
        self.assertIsNone(build.element_to_resort({"type": "way", "id": 8, "tags": {"name": "N"}}))


if __name__ == "__main__":
    unittest.main()
