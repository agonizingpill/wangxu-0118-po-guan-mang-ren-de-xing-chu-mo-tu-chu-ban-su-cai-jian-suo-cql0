"""Reset a synthetic tactile workshop for each test across SQLite connections."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from domain.inputs import now
from domain.seed import seed
from runtime import dispatch, storage
from runtime.errors import BusinessError


class TerrainCase(unittest.TestCase):
    def setUp(self):
        area = TemporaryDirectory()
        self.addCleanup(area.cleanup)
        self.path = Path(area.name) / "tactile.sqlite3"
        with storage.transaction(self.path) as conn:
            seed(conn)
            self.time = now(conn)

    def call(self, name, body, role="admin", key=None):
        return dispatch.invoke(name, body, role, self.path, key)

    def deny(self, name, body, reason, role="admin"):
        with self.assertRaises(BusinessError) as actual:
            self.call(name, body, role)
        self.assertEqual(actual.exception.code, reason)

    def search(self, label="SEARCH-FIRST", query="缓坡", request="REQ-SCHOOL"):
        return self.call("search.rank", {"request": request, "search": label, "query": query}, "operator")

    def request(self, **additional):
        return {"request": "REQ-SCHOOL", "title": "南丘坡面学校触读", "audience": "school", "copies": 12,
                "expected_revision": 1, "required_sections": ["contour", "legend"], "bounds": [0,0,40,40],
                "proof_ref": "BRIEF-NEW", **additional}

    def permit(self, **additional):
        return {"grant": "GRANT-SCHOOL-SECOND", "plate":"PLATE-RIDGE", "revision": 1,
                "audience": "school", "permit_ref": "RIGHT-SECOND", "starts_at": self.time - 5,
                "ends_at": self.time + 3600, "copy_cap": 5, "bounds": [0,0,30,30], **additional}

    def recut(self):
        return self.call("plate.recut", {"plate": "PLATE-RIDGE", "expected_revision": 1,
                                         "physical_serial": "WOOD-RIDGE-NEW", "recut_ref": "RECUT-RIDGE-NEW"})

    def candidate(self):
        return [{"plate": "PLATE-RIDGE", "section": "SEC-LINES"},
                {"plate": "PLATE-RIDGE", "section": "SEC-KEY"}]

    def packet(self, name="PACKET-ORDER", search="SEARCH-FIRST", **additional):
        return {"packet": name, "search": search, "selected": self.candidate(), **additional}

    def finalize(self):
        self.search()
        return self.call("packet.sign", self.packet())
