from tests import TerrainCase


class PlateTests(TerrainCase):
    def registration(self, **extra):
        return {"plate": "PLATE-SHORE", "title": "沉湾模型触图", "collection": "COLLECT-HILLS",
                "physical_serial": "WOOD-SHORE", "recut_ref": "CUT-SHORE", **extra}

    def section(self, **extra):
        return {"plate": "PLATE-RIDGE", "revision": 1, "section": "SEC-SHOULDER", "category": "wayfinding",
                "title": "缓坡分岔出口", "tactile_text": "路线从左边的凸点下移到中间出口。",
                "keywords": ["缓坡", "出口"], "reference_ref": "REG-SHOULDER", "bounds": [0, 0, 40, 40], **extra}

    def test_board_registers_physical_serial_and_collection(self):
        created = self.call("plate.register", self.registration())
        self.assertEqual(created["proof"]["physical_serial"], "WOOD-SHORE")
        indexed = self.call("plate.collection", {"collection": "COLLECT-HILLS"}, "viewer")
        self.assertIn("PLATE-SHORE", {row["code"] for row in indexed["current_plates"]})

    def test_role_view_hides_physical_receipt_history(self):
        item = self.call("plate.view", {"plate": "PLATE-RIDGE"}, "viewer")
        self.assertEqual(item["current_sections"], 2)
        self.assertNotIn("engraving_history", item)
        internal = self.call("plate.view", {"plate": "PLATE-RIDGE"}, "operator")
        self.assertEqual(internal["engraving_history"][0]["recut_ref"], "RECUT-RIDGE-1")

    def test_recut_invalidates_sections_and_prior_grant_bindings(self):
        result = self.recut()
        self.assertEqual(result["outdated_grants"], 1)
        state = self.call("plate.view", {"plate": "PLATE-RIDGE"})
        self.assertEqual(state["current_revision"], 2)
        self.assertEqual(state["current_sections"], 0)
        summary = self.call("permit.audit", {"grant": "GRANT-RIDGE"})
        self.assertFalse(summary["version_current"])

    def test_old_plate_not_annotated_after_recut(self):
        self.recut()
        self.deny("plate.section", self.section(), "plate_revision", "operator")
        mounted = self.call("plate.section", self.section(revision=2), "operator")
        self.assertEqual(mounted["bounds"], [0, 0, 40, 40])
        differ = self.call("plate.compare", {"plate": "PLATE-RIDGE", "from_revision": 1})
        self.assertEqual(differ["retired_sections"], ["SEC-KEY", "SEC-LINES"])
        self.assertEqual(differ["added_sections"], ["SEC-SHOULDER"])

    def test_invalid_orientation_extent_does_not_insert_material(self):
        self.deny("plate.section", self.section(bounds=[10, 10, 8, 12]), "input", "operator")
        report = self.call("plate.synopsis", {"plate": "PLATE-RIDGE"}, "viewer")
        self.assertEqual(len(report["sections"]), 2)

    def test_duplicate_normalized_keywords_rejected(self):
        self.deny("plate.section", self.section(keywords=["Fold","ＦＯＬＤ"]), "keyword_duplicate", "operator")
        accepted = self.call("plate.section", self.section(keywords=["坡脚","边缘"]), "operator")
        self.assertEqual(accepted["category"], "wayfinding")
