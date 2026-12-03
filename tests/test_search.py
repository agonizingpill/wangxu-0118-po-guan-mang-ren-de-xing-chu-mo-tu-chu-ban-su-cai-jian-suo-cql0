from domain.search import tokens
from tests import TerrainCase


class SearchTests(TerrainCase):
    def test_rank_requires_actual_text_relevance_and_pinned_sources(self):
        result = self.search()
        selected = result["results"]
        self.assertEqual([item["category"] for item in selected], ["contour", "legend"])
        self.assertGreater(selected[0]["score"], selected[1]["score"])
        self.assertEqual(selected[0]["matched"], ["缓坡"])
        self.assertEqual(selected[0]["reference"], "REG-RIDGE-1")
        self.assertTrue(self.call("search.digest", {"search": result["search"]})["matches_digest"])

    def test_unfamiliar_query_is_empty_instead_of_assuming_other_topics(self):
        results = self.search(query="檀木果盘")
        self.assertEqual(results["results"], [])
        no = self.call("search.coverage", {"search": results["search"]})
        self.assertEqual(no["without_current_candidates"], ["contour", "legend"])

    def test_outside_crop_yields_no_license_backed_ranking(self):
        self.call("permit.revoke", {"grant": "GRANT-RIDGE", "event_ref": "PERMISSION-RETIRED"})
        self.call("permit.issue", self.permit(copy_cap=20))
        blocked = self.search()
        self.assertEqual(blocked["results"], [])
        self.assertEqual(blocked["excluded"]["copy_area"], 2)

    def test_recutter_invalidates_preexisting_ranked_candidate(self):
        first = self.search()
        self.recut()
        new = self.call("search.view", {"search": first["search"]})
        self.assertEqual(new["original_count"], 2)
        self.assertEqual(new["available"], [])
        self.assertEqual(new["invalidated"], {"plate_recut": 2})

    def test_large_region_retrieves_only_full_coverage_sections(self):
        self.call("brief.open", self.request(request="REQ-FULL", bounds=[0,0,65,65]))
        result = self.search(request="REQ-FULL")
        self.assertEqual([item["category"] for item in result["results"]], ["legend"])
        self.assertEqual(result["excluded"]["partial_panel"], 1)

    def test_search_read_rejects_expanding_quantity_after_snapshot(self):
        first = self.search()
        self.call("brief.revise", self.request(copies=25))
        self.deny("search.view", {"search": first["search"]}, "brief_stale")
        newer = self.search("SEARCH-NEW")
        self.assertEqual(newer["request_revision"], 2)

    def test_full_width_catalog_words_rank_identically_to_ascii_spellings(self):
        self.call("plate.section", {"plate": "PLATE-RIDGE", "revision": 1, "section": "SEC-SLOPES",
                                    "category": "contour", "title": "Slope Terrace",
                                    "tactile_text": "Slope read from the lower edge to the terrace.",
                                    "bounds": [0,0,55,55], "keywords": ["Slope", "Terrace"],
                                    "reference_ref": "REG-SLOPE-ENG"}, "operator")
        standard = self.search(query="slope terrace")
        mixed_case = self.search(label="SEARCH-WIDE", query="ＳＬＯＰＥ Ｔｅｒｒａｃｅ")
        self.assertListEqual(tokens("ＳＬＯＰＥ Ｔｅｒｒａｃｅ"), ["slope", "terrace"])
        self.assertEqual(standard["results"], mixed_case["results"])
        self.assertEqual([row["reference"] for row in mixed_case["results"]], ["REG-SLOPE-ENG"])
