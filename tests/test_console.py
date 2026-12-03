import json
import subprocess
import sys

from tests import TerrainCase


class PublishingConsoleTests(TerrainCase):
    def test_reopened_cli_observes_grant_usage_and_final_packet(self):
        printed = self.finalize()
        execution = subprocess.run([sys.executable, "-m", "app", "--database", str(self.path), "call",
                                    "packet.view", "--body", json.dumps({"packet": printed["packet"]})],
                                   capture_output=True, text=True, timeout=15)
        self.assertEqual(execution.returncode, 0, execution.stderr)
        result = json.loads(execution.stdout)
        self.assertEqual(result["digest"], printed["digest"])
        self.assertEqual(result["copies"], 12)
        self.assertEqual(result["sections"], ["contour", "legend"])

    def test_cli_read_after_recut_explicitly_reports_historical_packet(self):
        printed = self.finalize()
        self.recut()
        execution = subprocess.run([sys.executable, "-m", "app", "--database", str(self.path), "call",
                                    "packet.status", "--body", json.dumps({"packet": printed["packet"]})],
                                   capture_output=True, text=True, timeout=15)
        self.assertEqual(execution.returncode, 0, execution.stderr)
        result = json.loads(execution.stdout)
        self.assertEqual(result["status"], "historical")
        self.assertTrue(result["reuse_requires_permission"])
