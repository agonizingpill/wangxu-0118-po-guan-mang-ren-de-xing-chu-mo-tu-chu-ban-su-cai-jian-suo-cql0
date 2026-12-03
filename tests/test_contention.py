from concurrent.futures import ThreadPoolExecutor

from runtime.errors import BusinessError
from tests import TerrainCase


class PrintContentionTests(TerrainCase):
    def test_two_concurrent_briefs_cannot_oversubscribe_one_copy_limit(self):
        self.call("brief.open", self.request(request="REQ-A", copies=28))
        self.call("brief.open", self.request(request="REQ-B", copies=28))
        self.search("SEARCH-A", request="REQ-A")
        self.search("SEARCH-B", request="REQ-B")

        def sign(label):
            try:
                record = self.call("packet.sign", self.packet(name=f"PACKET-{label}", search=f"SEARCH-{label}"))
                return record["copies"]
            except BusinessError as denied:
                return denied.code

        with ThreadPoolExecutor(max_workers=2) as executor:
            values = list(executor.map(sign, "AB"))
        self.assertCountEqual(values, [28, "copy_quota"])
        record = self.call("permit.audit", {"grant": "GRANT-RIDGE"})
        self.assertEqual(record["printed"], 28)
        self.assertEqual(record["remaining"], 12)
