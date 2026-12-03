"""Printed-copy quota is reserved by search, consumed by signature, released by invalidation."""
from concurrent.futures import ThreadPoolExecutor

from runtime import storage
from tests import TerrainCase


class ReservationTests(TerrainCase):
    def held(self, label):
        return self.call("search.view", {"search": label}, "operator")["reservation"]

    def test_search_holds_one_best_section_per_required_kind(self):
        result = self.search()
        hold = result["reservation"]
        self.assertEqual(hold["state"], "held")
        self.assertEqual(hold["copies"], 12)
        self.assertEqual(hold["grants"], ["GRANT-RIDGE"])
        self.assertEqual([item["category"] for item in hold["sections"]], ["contour", "legend"])
        self.assertEqual(hold["sections"], [
            {"plate": "PLATE-RIDGE", "revision": 1, "section": "SEC-LINES", "category": "contour", "score": 0.41938},
            {"plate": "PLATE-RIDGE", "revision": 1, "section": "SEC-KEY", "category": "legend", "score": 0.378732},
        ])
        self.assertEqual(self.held("SEARCH-FIRST"), {**hold, "settled_at": None})
        self.assertEqual(self.held("SEARCH-FIRST"), {**result["reservation"], "settled_at": None})

    def test_incomplete_combination_leaves_print_budget_untouched(self):
        self.call("permit.revoke", {"grant": "GRANT-RIDGE", "event_ref": "NO-SCHOOL-PERMIT"})
        self.call("permit.issue", self.permit(copy_cap=20))
        blocked = self.search()
        self.assertEqual(blocked["reservation"]["state"], "unavailable")
        self.assertEqual(blocked["reservation"]["reason"], "section_coverage")
        self.assertEqual(blocked["reservation"]["missing_sections"], ["contour", "legend"])
        self.deny("packet.sign", self.packet(), "section_coverage")
        self.assertEqual(self.call("permit.audit", {"grant": "GRANT-SCHOOL-SECOND"})["printed"], 0)

    def test_quota_shortfall_is_reported_as_a_reservation_reason(self):
        self.call("brief.open", self.request(request="REQ-LARGE", copies=41))
        result = self.search("SEARCH-LARGE", request="REQ-LARGE")
        self.assertEqual(result["results"], [])
        self.assertEqual(result["reservation"]["state"], "unavailable")
        self.assertEqual(result["reservation"]["reason"], "copy_quota")
        self.assertEqual(self.call("permit.audit", {"grant": "GRANT-RIDGE"})["remaining"], 40)

    def test_signing_consumes_the_reserved_group_exactly_once(self):
        first = self.search()
        signed = self.call("packet.sign", self.packet())
        self.assertEqual(signed["grant_codes"], first["reservation"]["grants"])
        after = self.call("search.view", {"search": "SEARCH-FIRST"}, "operator")
        self.assertEqual(after["reservation"]["state"], "signed")
        self.assertEqual(self.call("permit.audit", {"grant": "GRANT-RIDGE"})["printed"], 12)
        self.call("brief.open", self.request(request="REQ-RETRY", copies=29))
        reused = self.search("SEARCH-RETRY", request="REQ-RETRY")
        self.assertEqual(reused["results"], [])
        self.assertEqual(reused["excluded"], {"copy_quota": 2, "section_category": 1})

    def test_retried_signature_after_success_cannot_double_consume(self):
        self.finalize()
        self.deny("packet.sign", self.packet(name="PACKET-RETRY"), "brief_fixed")
        self.assertEqual(self.call("permit.audit", {"grant": "GRANT-RIDGE"})["printed"], 12)
        self.assertEqual(self.call("permit.prints", {"grant": "GRANT-RIDGE"})["remaining"], 28)

    def test_recut_invalidates_the_whole_group_and_releases_quota(self):
        self.search()
        released = self.recut()
        self.assertEqual(released["released_holds"], 12)
        state = self.held("SEARCH-FIRST")
        self.assertEqual(state["state"], "released")
        self.assertEqual(state["reason"], "plate_recut")
        self.assertEqual(state["grants"], ["GRANT-RIDGE"])
        self.assertEqual(self.call("permit.audit", {"grant": "GRANT-RIDGE"})["printed"], 0)
        self.deny("packet.sign", self.packet(), "plate_recut")

    def test_withdrawal_invalidates_the_group_and_releases_quota(self):
        self.search()
        revoked = self.call("permit.revoke", {"grant": "GRANT-RIDGE", "event_ref": "WITHDRAWN"})
        self.assertEqual(revoked["released_holds"], 12)
        state = self.held("SEARCH-FIRST")
        self.assertEqual(state["reason"], "permission_inactive")
        self.deny("packet.sign", self.packet(), "permission_inactive")

    def test_expired_permit_is_released_before_it_can_be_signed(self):
        early = self.call("permit.audit", {"grant": "GRANT-RIDGE"})
        self.assertEqual(early["remaining"], 40)
        self.search()
        with storage.transaction(self.path) as conn:
            conn.execute("UPDATE copy_grants SET ends_at=? WHERE code='GRANT-RIDGE'", (self.time - 1,))
        state = self.held("SEARCH-FIRST")
        self.assertEqual(state["state"], "released")
        self.assertEqual(state["reason"], "permission_inactive")
        self.deny("packet.sign", self.packet(), "permission_inactive")
        self.assertEqual(self.call("permit.audit", {"grant": "GRANT-RIDGE"})["printed"], 0)

    def test_brief_revision_invalidates_the_group_and_releases_quota(self):
        self.search()
        revised = self.call("brief.revise", self.request(bounds=[0,0,55,55]))
        self.assertEqual(revised["released_holds"], 12)
        state = self.call("search.digest", {"search": "SEARCH-FIRST"}, "operator")["reservation"]
        self.assertEqual(state["state"], "released")
        self.assertEqual(state["reason"], "brief_revised")
        self.assertEqual(state["grants"], ["GRANT-RIDGE"])
        fresh = self.search("SEARCH-REVISED")
        self.assertEqual(fresh["request_revision"], 2)
        self.assertEqual(fresh["reservation"]["state"], "held")
        self.assertEqual(fresh["reservation"]["copies"], 12)
        self.assertEqual(self.call("permit.audit", {"grant": "GRANT-RIDGE"})["printed"], 0)

    def test_a_signed_group_stays_signed_after_later_invalidation(self):
        signed = self.finalize()
        self.recut()
        self.assertEqual(self.held("SEARCH-FIRST")["state"], "signed")
        self.assertEqual(self.call("permit.audit", {"grant": "GRANT-RIDGE"})["printed"], 12)
        status = self.call("packet.status", {"packet": signed["packet"]})
        self.assertEqual(status["status"], "historical")

    def test_concurrent_reservations_cannot_oversubscribe_one_permit(self):
        self.call("brief.open", self.request(request="REQ-A", copies=21))
        self.call("brief.open", self.request(request="REQ-B", copies=21))

        def reserve(label):
            return self.search(f"SEARCH-{label}", request=f"REQ-{label}")["reservation"]["state"]

        with ThreadPoolExecutor(max_workers=2) as executor:
            states = list(executor.map(reserve, "AB"))
        self.assertCountEqual(states, ["held", "unavailable"])
        printed = self.call("permit.audit", {"grant": "GRANT-RIDGE"})
        self.assertEqual(printed["printed"], 0)
        usable = self.call("permit.available", {"plate": "PLATE-RIDGE", "audience": "school"}, "operator")
        self.assertEqual(usable["current"][0]["held_copies"], 21)
        self.assertEqual(usable["current"][0]["available_copies"], 19)

    def test_selection_outside_reserved_group_cannot_be_signed(self):
        self.call("plate.section", {"plate": "PLATE-RIDGE", "revision": 1, "section": "SEC-RIM",
                                    "category": "contour", "title": "外缘等高线", "tactile_text": "外缘凸线摸读平缓。",
                                    "keywords": ["缓坡"], "reference_ref": "REG-RIM", "bounds": [0,0,40,40]}, "operator")
        ranked = self.search()
        reserved = {(item["plate"], item["section"]) for item in ranked["reservation"]["sections"]}
        spare = next({"plate": item["plate"], "section": item["section"]} for item in ranked["results"]
                     if item["category"] == "contour" and (item["plate"], item["section"]) not in reserved)
        legend = next({"plate": item["plate"], "section": item["section"]} for item in ranked["results"]
                      if item["category"] == "legend")
        self.deny("packet.sign", self.packet(selected=[spare, legend]), "reservation_selection")
        self.assertEqual(self.call("permit.audit", {"grant": "GRANT-RIDGE"})["printed"], 0)
        self.assertEqual(self.held("SEARCH-FIRST")["state"], "held")

    def test_preflight_reports_reservation_mismatch_as_not_ready(self):
        self.search()
        legend = {"plate": "PLATE-RIDGE", "section": "SEC-KEY"}
        other = {"plate": "PLATE-RIDGE", "section": "SEC-LINES"}
        self.call("plate.section", {"plate": "PLATE-RIDGE", "revision": 1, "section": "SEC-EDGE",
                                    "category": "contour", "title": "坡肩外沿", "tactile_text": "外沿凸线衔接坡肩。",
                                    "keywords": ["缓坡"], "reference_ref": "REG-EDGE", "bounds": [0,0,100,100]}, "operator")
        ranked = self.search("SEARCH-EDGE")
        spare = next({"plate": item["plate"], "section": item["section"]} for item in ranked["results"]
                     if item["category"] == "contour" and (item["plate"], item["section"]) != ("PLATE-RIDGE", "SEC-LINES"))
        slight = self.call("packet.preflight", {"search": "SEARCH-EDGE", "selected": [spare, legend]}, "operator")
        self.assertEqual(slight["reservation"]["state"], "held")
        self.assertFalse(slight["matches_reserved"])
        self.assertFalse(slight["ready"])
        honest = self.call("packet.preflight", {"search": "SEARCH-EDGE",
                                               "selected": [other, legend]}, "operator")
        self.assertTrue(honest["matches_reserved"])
        self.assertTrue(honest["ready"])

    def test_search_reference_cannot_be_reused_for_a_second_snapshot(self):
        self.search()
        self.deny("search.rank", {"request": "REQ-SCHOOL", "search": "SEARCH-FIRST", "query": "缓坡"}, "search_repeat", "operator")
        self.assertEqual(self.held("SEARCH-FIRST")["state"], "held")

    def test_reservation_prefers_the_permit_that_fits_the_narrow_crop(self):
        self.call("permit.issue", self.permit(copy_cap=13))
        self.call("brief.open", self.request(request="REQ-NARROW", bounds=[0,0,29,29], copies=12))
        narrow = self.search("SEARCH-NARROW", request="REQ-NARROW")
        self.assertEqual(narrow["reservation"]["state"], "held")
        self.assertEqual(narrow["reservation"]["grants"], ["GRANT-SCHOOL-SECOND"])
        self.assertEqual(narrow["reservation"]["copies"], 12)
        digest = self.call("search.digest", {"search": "SEARCH-NARROW"}, "operator")
        self.assertTrue(digest["matches_digest"])
