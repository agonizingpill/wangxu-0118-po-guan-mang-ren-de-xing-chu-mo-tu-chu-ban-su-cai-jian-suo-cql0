from tests import TerrainCase
from runtime import storage


class PublicationTests(TerrainCase):
    def test_actual_release_requires_all_categorical_sections(self):
        self.search()
        form = self.packet(selected=self.candidate()[:1])
        preflight = self.call("packet.preflight", form, "operator")
        self.assertFalse(preflight["ready"])
        self.assertEqual(preflight["uncovered_sections"], ["legend"])
        self.deny("packet.sign", form, "section_coverage")
        signed = self.call("packet.sign", self.packet())
        self.assertEqual({row["category"] for row in signed["evidence"]}, {"contour", "legend"})

    def test_recut_rejects_signing_saved_publisher_snapshot(self):
        self.search()
        self.recut()
        self.deny("packet.sign", self.packet(), "plate_recut")
        result = self.call("packet.preflight", self.packet(), "operator")
        self.assertFalse(result["ready"])
        self.assertEqual({entry["status"] for entry in result["checked"]}, {"plate_recut"})

    def test_copy_withdrawal_after_search_forbids_printing(self):
        self.search()
        self.call("permit.revoke", {"grant": "GRANT-RIDGE", "event_ref": "INVALIDATE-PAPER"})
        self.deny("packet.sign", self.packet(), "permission_inactive")
        self.assertEqual(self.call("permit.audit", {"grant": "GRANT-RIDGE"})["printed"], 0)

    def test_packet_keeps_historical_provenance_but_does_not_extend_rights(self):
        signed = self.finalize()
        self.recut()
        current = self.call("packet.status", {"packet": signed["packet"]})
        self.assertEqual(current["status"], "historical")
        self.assertTrue(current["reuse_requires_permission"])
        follow = self.call("packet.reprint_rights", {"packet": signed["packet"]})
        self.assertTrue(follow["would_require_permission_renewal"])

    def test_cannot_substitute_non_ranked_source_even_same_brief(self):
        self.search()
        edited = self.packet(selected=[{"plate":"PLATE-POND","section":"SEC-POND"}, *self.candidate()])
        self.deny("packet.sign", edited, "not_ranked")
        self.assertEqual(self.call("permit.audit", {"grant": "GRANT-RIDGE"})["printed"], 0)

    def test_public_packet_hides_sources_and_internal_one_reconciles(self):
        signed = self.finalize()
        public = self.call("packet.view", {"packet": signed["packet"]}, "viewer")
        self.assertNotIn("grant_codes", public)
        self.assertNotIn("evidence", public)
        reconciled = self.call("packet.copies", {"packet": signed["packet"]}, "operator")
        self.assertTrue(reconciled["reconciled"])
        annotation = self.call("packet.evidence", {"packet": signed["packet"], "plate": "PLATE-RIDGE",
                                                     "section": "SEC-KEY", "reference": "REG-KEY-1"}, "operator")
        self.assertTrue(annotation["valid_archive_reference"])

    def test_cumulative_quota_exhaustion_marks_new_search_without_candidates(self):
        first = self.finalize()
        self.call("brief.open", self.request(request="REQ-SECOND", copies=28))
        second_search = self.search("SEARCH-SECOND", request="REQ-SECOND")
        second = self.call("packet.sign", self.packet(name="PACKET-SECOND", search=second_search["search"]))
        self.assertEqual(second["copies"], 28)
        self.call("brief.open", self.request(request="REQ-THIRD", copies=1))
        third = self.search("SEARCH-THIRD", request="REQ-THIRD")
        self.assertEqual(third["results"], [])
        self.assertEqual(third["excluded"], {"copy_quota": 2, "section_category": 1})
        consumption = self.call("permit.prints", {"grant": "GRANT-RIDGE"})
        self.assertEqual(consumption["remaining"], 0)
        self.assertEqual({row["request"]: row["printed"] for row in consumption["print_runs"]},
                         {"REQ-SCHOOL": 12, "REQ-SECOND": 28})
        reprint = self.call("packet.reprint_rights", {"packet": first["packet"]})
        self.assertTrue(reprint["would_require_permission_renewal"])
        self.assertEqual(reprint["grant_checks"][0]["failure"], "copy_quota")

    def test_published_audit_preserves_copy_count_after_permission_withdrawal(self):
        packet = self.finalize()["packet"]
        self.call("permit.revoke", {"grant": "GRANT-RIDGE", "event_ref": "PUBLISHER-CLOSED"})
        status = self.call("packet.status", {"packet": packet})
        self.assertEqual(status["status"], "as_printed")
        self.assertTrue(status["reuse_requires_permission"])
        audit = self.call("permit.audit", {"grant": "GRANT-RIDGE"})
        self.assertEqual(audit["printed"], 12)
        self.assertEqual(audit["journal"][0]["event_ref"], "PUBLISHER-CLOSED")
        reprint = self.call("packet.reprint_rights", {"packet": packet})
        self.assertEqual(reprint["grant_checks"][0]["failure"], "permission_inactive")

    def test_modified_search_data_cannot_sign_a_publication(self):
        ranked = self.search()
        with storage.transaction(self.path) as conn:
            conn.execute("UPDATE material_searches SET query=? WHERE code=?", ("改选坡面", ranked["search"]))
        checked = self.call("search.digest", {"search": ranked["search"]}, "operator")
        self.assertFalse(checked["matches_digest"])
        self.deny("packet.sign", self.packet(), "search_integrity")
        self.assertEqual(self.call("permit.audit", {"grant": "GRANT-RIDGE"})["printed"], 0)

    def test_citation_from_wrong_panel_fails_even_when_print_packet_is_valid(self):
        packet = self.finalize()["packet"]
        current = {"packet": packet, "plate": "PLATE-RIDGE", "section": "SEC-KEY", "reference": "REG-RIDGE-1"}
        compared = self.call("packet.evidence", current)
        self.assertFalse(compared["valid_archive_reference"])
        self.assertTrue(compared["current_plate"])
        self.deny("packet.evidence", {**current, "plate": "PLATE-POND", "section": "SEC-POND"}, "citation_missing")
        self.deny("packet.sign", self.packet(name="PACKET-DUPLICATE"), "brief_fixed")
        self.assertEqual(self.call("permit.audit", {"grant": "GRANT-RIDGE"})["printed"], 12)
