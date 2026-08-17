import unittest
import sys
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

from stock_options import api


class ScannerRefreshMetadataTests(unittest.TestCase):
    def test_uses_oldest_horizon_and_ten_minute_interval(self):
        now = datetime.now(timezone.utc)
        times = [now - timedelta(minutes=4) + timedelta(seconds=index) for index in range(len(api.SCANNER_REFRESH_MATRIX))]

        with patch.object(api, "_scanner_snapshot_times", return_value=times), patch.object(api, "SCANNER_REFRESH_SECONDS", 600):
            metadata = api._scanner_refresh_metadata()

        self.assertFalse(metadata["stale"])
        self.assertEqual(metadata["interval_seconds"], 600)
        self.assertEqual(metadata["last_updated"], times[0].isoformat())

    def test_marks_snapshots_stale_after_interval(self):
        now = datetime.now(timezone.utc)
        with patch.object(api, "_scanner_snapshot_times", return_value=[now - timedelta(minutes=11)] * len(api.SCANNER_REFRESH_MATRIX)), patch.object(api, "SCANNER_REFRESH_SECONDS", 600):
            metadata = api._scanner_refresh_metadata()

        self.assertTrue(metadata["stale"])

    def test_refresh_matrix_covers_every_dashboard_tab(self):
        self.assertEqual(
            set(api.SCANNER_REFRESH_MATRIX),
            {
                ("put_sell", "v2", "standard"),
                ("put_sell", "short_term", "weekly"),
                ("put_sell", "short_term", "biweekly"),
                ("long_call", "v2", "standard"),
                ("long_call", "short_term", "weekly"),
                ("long_call", "short_term", "biweekly"),
                ("long_call", "short_term", "monthly"),
                ("long_call", "short_term", "long_term"),
                ("covered_call", "short_term", "weekly"),
                ("covered_call", "short_term", "biweekly"),
                ("covered_call", "v3", "monthly"),
            },
        )

    def test_scanner_refresh_uses_active_python_interpreter(self):
        completed = SimpleNamespace(returncode=0, stderr="", stdout="")
        with patch.object(api, "SCANNER_REFRESH_MATRIX", (("put_sell", "v2", "standard"),)), patch.object(api.subprocess, "run", return_value=completed) as run:
            api._run_scanner_refresh()

        command = run.call_args.args[0]
        self.assertEqual(command[:3], [sys.executable, "-m", "stock_options.cli"])
        self.assertEqual(command[3], "scan-matrix")
        self.assertEqual(run.call_count, 1)

    def test_monthly_covered_call_routes_to_v3_snapshot(self):
        self.assertEqual(api._scanner_variant("v3", "monthly"), "v3_monthly")
        self.assertEqual(api._scanner_variant("short_term", "weekly"), "weekly")

    def test_partial_matrix_refresh_reports_failed_horizon_after_saving_others(self):
        completed = SimpleNamespace(returncode=0, stderr="", stdout=json.dumps({
            "failed": 1,
            "results": [
                {"strategy": "put_sell", "horizon": "weekly", "status": "failed"},
                {"strategy": "put_sell", "horizon": "biweekly", "status": "saved"},
            ],
        }))
        with patch.object(api.subprocess, "run", return_value=completed):
            with self.assertRaisesRegex(RuntimeError, "put_sell/weekly"):
                api._run_scanner_refresh()


if __name__ == "__main__":
    unittest.main()
