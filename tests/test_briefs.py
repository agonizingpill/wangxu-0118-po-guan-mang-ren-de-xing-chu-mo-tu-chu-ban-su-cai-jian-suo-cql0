from tests import TerrainCase


class BriefTests(TerrainCase):
    def test_brief_requires_distinct_categorical_coverage(self):
        form = self.request(request="REQ-OTHER", required_sections=["water", "water"])
        self.deny("brief.open", form, "section_repeat", "operator")
        ok = self.call("brief.open", {**form, "required_sections": ["water"]}, "operator")
        self.assertEqual(ok["required_sections"], ["water"])
        self.assertEqual(ok["revision"], 1)

    def test_changed_area_invalidates_preexisting_search_even_same_keywords(self):
        first = self.search()
        self.assertEqual(first["request_revision"], 1)
        changed = self.call("brief.revise", self.request(bounds=[0,0,55,55]))
        self.assertEqual(changed["revision"], 2)
        self.deny("search.view", {"search": first["search"]}, "brief_stale")
        regions = self.call("brief.diff", {"request": "REQ-SCHOOL", "revision": 1})
        self.assertEqual(regions["differences"]["bounds"]["current"], [0,0,55,55])

    def test_identical_request_is_not_an_artificial_revision(self):
        request = self.request()
        self.deny("brief.revise", request, "brief_same")
        record = self.call("brief.history", {"request": "REQ-SCHOOL"})
        self.assertEqual(len(record["revisions"]), 1)

    def test_frozen_print_brief_does_not_get_recomputed(self):
        final = self.finalize()
        self.deny("brief.revise", self.request(copies=14), "brief_fixed")
        result = self.call("brief.view", {"request": "REQ-SCHOOL"})
        self.assertEqual(result["packet"], final["packet"])
        self.assertEqual(result["state"], "published")

    def test_missing_geometry_detected_before_rights_are_counted(self):
        body = self.request(request="REQ-EAST", bounds=[0,0,65,65], required_sections=["contour","legend"])
        self.call("brief.open", body)
        coverage = self.call("brief.section_map", {"request": "REQ-EAST"}, "viewer")
        self.assertEqual(coverage["available_geometry"], {"contour":0, "legend":1})
        self.assertEqual(coverage["structural_gaps"], ["contour"])

    def test_quantity_estimate_changes_no_actual_reservation(self):
        delta = self.call("brief.estimate_revision", self.request(copies=18))
        self.assertEqual(delta["copy_delta"], 6)
        self.assertTrue(delta["needs_new_request_revision"])
        self.assertEqual(self.call("brief.view", {"request": "REQ-SCHOOL"})["copies"], 12)
        self.assertEqual(len(self.call("brief.outstanding", {"audience": "school", "limit": 5})["open_requests"]), 1)
