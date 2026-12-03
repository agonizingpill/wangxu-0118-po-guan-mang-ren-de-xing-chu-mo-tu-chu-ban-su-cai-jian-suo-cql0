from tests import TerrainCase
from domain import rights
from runtime import storage


class RightsTests(TerrainCase):
    def check(self, **extra):
        return {"grant": "GRANT-RIDGE", "audience": "school", "copies": 12, "bounds": [0,0,40,40], **extra}

    def test_limit_is_two_dimensional_crop_not_only_area(self):
        allowed = self.call("permit.check", self.check())
        self.assertTrue(allowed["allowed"])
        moved = self.call("permit.check", self.check(bounds=[55,0,75,20]))
        self.assertEqual(moved["failure"], "copy_area")
        self.assertFalse(moved["allowed"])
        self.assertEqual(moved["permission_bounds"], [0,0,65,65])

    def test_edition_rights_must_cover_exact_target_audience(self):
        nonmatching = self.call("permit.check", self.check(audience="public_exhibit"))
        self.assertEqual(nonmatching["failure"], "audience_mismatch")
        list_ = self.call("permit.available", {"plate": "PLATE-RIDGE", "audience": "school"}, "operator")
        self.assertEqual(list_["current"][0]["available_copies"], 40)

    def test_expired_permit_is_unusable_even_with_current_plate(self):
        data = self.permit(starts_at=self.time-100, ends_at=self.time-5)
        self.call("permit.issue", data)
        report = self.call("permit.check", self.check(grant=data["grant"], bounds=[0,0,10,10], copies=1))
        self.assertEqual(report["failure"], "permission_inactive")

    def test_revoke_event_changes_existing_readout(self):
        key = {"grant": "GRANT-RIDGE", "event_ref": "NOTICE-LOST"}
        self.call("permit.revoke", key)
        state = self.call("permit.audit", {"grant": "GRANT-RIDGE"})
        self.assertFalse(state["active"])
        self.assertEqual(state["journal"][0]["event_ref"], "NOTICE-LOST")
        self.deny("permit.revoke", key, "permission_inactive")

    def test_copy_budget_consumed_once_for_two_sections_on_same_board(self):
        self.finalize()
        totals = self.call("permit.prints", {"grant": "GRANT-RIDGE"})
        self.assertEqual(totals["remaining"], 28)
        self.assertEqual([row["printed"] for row in totals["print_runs"]], [12])
        far = self.call("permit.check", self.check(copies=30))
        self.assertEqual(far["failure"], "copy_quota")

    def test_old_physical_version_cannot_receive_new_package_permissions(self):
        self.recut()
        self.deny("permit.issue", self.permit(), "plate_revision")
        state = self.call("permit.summary", {"plate": "PLATE-RIDGE"}, "viewer")
        self.assertEqual(state["audiences"]["school"], {"permits": 1, "active": 0})

    def test_instant_boundaries_ensure_the_exact_expiration_second_is_denied(self):
        start = self.time + 300
        end = self.time + 600
        self.call("permit.issue", self.permit(starts_at=start, ends_at=end))
        with storage.transaction(self.path) as conn:
            registered = rights.permit(conn, "GRANT-SCHOOL-SECOND")
            region_fit = {"audience": "school", "copies": 1, "left_edge": 0, "bottom_edge": 0,
                          "right_edge": 30, "top_edge": 30}
            earlier = rights.status(conn, registered, region_fit, moment=start-1)
            begins = rights.status(conn, registered, region_fit, moment=start)
            final_second = rights.status(conn, registered, region_fit, moment=end-1)
            expires = rights.status(conn, registered, region_fit, moment=end)
        self.assertEqual(earlier["failure"], "permission_inactive")
        self.assertTrue(begins["allowed"])
        self.assertTrue(final_second["allowed"])
        self.assertEqual(expires["failure"], "permission_inactive")

    def test_area_matching_permit_is_ranked_ahead_of_earlier_narrow_permit(self):
        self.call("permit.issue", self.permit(copy_cap=50, ends_at=self.time+45))
        first = self.search()
        self.assertEqual({section["grant"] for section in first["results"]}, {"GRANT-RIDGE"})
        self.call("brief.revise", self.request(bounds=[0,0,29,29]))
        second = self.search("SEARCH-NARROW")
        self.assertEqual({section["grant"] for section in second["results"]}, {"GRANT-SCHOOL-SECOND"})
        issued = self.call("packet.sign", self.packet(search="SEARCH-NARROW"))
        self.assertEqual(issued["grant_codes"], ["GRANT-SCHOOL-SECOND"])
        self.assertEqual(self.call("permit.audit", {"grant": "GRANT-RIDGE"})["printed"], 0)
        self.assertEqual(self.call("permit.audit", {"grant": "GRANT-SCHOOL-SECOND"})["printed"], 12)
