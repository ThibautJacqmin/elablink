"""Step management through the authenticated SDK, with HTTP replaced locally."""

from io import BytesIO
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

import elabapi_python as ep
from urllib3.response import HTTPResponse

from elablink import Experiment, Resource


class StepManagementTests(unittest.TestCase):
    def setUp(self):
        config = ep.Configuration()
        config.host = "https://fixture.invalid/api/v2"
        config.api_key = {"Authorization": "fixture"}
        sdk = ep.ApiClient(config)
        self.addCleanup(sdk.pool.join)
        self.addCleanup(sdk.pool.close)
        self.api = SimpleNamespace(
            api_client=sdk, steps=ep.StepsApi(sdk),
            experiments=ep.ExperimentsApi(sdk), items=ep.ItemsApi(sdk),
        )
        transport = patch.object(sdk.rest_client.pool_manager, "request", side_effect=self.request)
        transport.start()
        self.addCleanup(transport.stop)
        self.record = Experiment(self.api, 17)
        self.rows = [
            dict(id=2, item_id=17, group_id=None, ordering=0, body="Align", finished=0),
            dict(id=3, item_id=17, group_id=None, ordering=1, body="Align", finished=1),
            dict(id=4, item_id=17, group_id=9, ordering=0, body="Calibrate", finished=1),
            dict(id=5, item_id=17, group_id=9, ordering=1, body="Measure", finished=0),
        ]
        self.writes = []
        self.version = 60102
        self.ignore_writes = False

    def request(self, method, url, **options):
        self.assertEqual(options["headers"]["Authorization"], "fixture")
        path = urlsplit(url).path.removeprefix("/api/v2/")
        base = f"{self.record.entity_type}/17"
        steps = f"{base}/steps"
        headers = {"Content-Type": "application/json"}
        status = 200
        result = self.rows
        if method == "GET":
            if path == "info":
                result = {"elabftw_version_int": self.version}
            elif path == base:
                result = {"id": 17, "steps": self.rows}
            else:
                self.assertEqual(path, steps)
        else:
            body = json.loads(options["body"])
            self.writes.append((method, path, body))
            if method == "POST":
                self.assertEqual(path, steps)
                status = 201
                headers["Location"] = f"/api/v2/{steps}/8"
            elif path == steps:
                self.assertEqual(method, "PATCH")
                if not self.ignore_writes:
                    for group in body["grouped_ordering"]:
                        for row in self.rows:
                            if row["group_id"] == group["group_id"]:
                                row["ordering"] = group["step_ids"].index(row["id"])
                    self.rows.sort(key=lambda row: (row["group_id"] or 0, row["ordering"]))
            else:
                self.assertEqual(path.rsplit("/", 1)[0], steps)
                step_id = int(path.rsplit("/", 1)[1])
                row = next(r for r in self.rows if r["id"] == step_id)
                result = row
                if not self.ignore_writes:
                    if method == "DELETE":
                        self.rows.remove(row)
                    elif body == {"action": "finish"}:
                        row["finished"] = 1 - row["finished"]
                    else:
                        row["body"] = body["body"]
        return HTTPResponse(
            body=BytesIO(json.dumps(result).encode()), status=status,
            headers=headers, preload_content=options.get("preload_content", True),
        )

    def test_edit_by_id_preserves_order_and_status_with_duplicate_labels(self):
        self.record._cache = {"steps": []}
        step = self.record.update_step(3, text="Align\r\nlaser")
        self.assertEqual((step.ID, step.text, step.status), (3, "Align laser", True))
        self.assertEqual(list(self.record.steps_by_id), [2, 3, 4, 5])
        self.assertEqual(self.record.steps_by_id[2].text, "Align")
        self.assertEqual(self.writes, [("PATCH", "experiments/17/steps/3", {"body": "Align laser"})])

    def test_resource_text_and_completion_are_independent_and_retry_safe(self):
        self.record = Resource(self.api, 17)
        self.record.update_step(4, text="Calibrate again", checked=False)
        step = self.record.update_step(4, text="Calibrate again", checked=False)
        self.assertEqual((step.ID, step.text, step.status), (4, "Calibrate again", False))
        self.assertEqual(self.writes, [
            ("PATCH", "items/17/steps/4", {"body": "Calibrate again"}),
            ("PATCH", "items/17/steps/4", {"action": "finish"}),
        ])

    def test_delete_uses_fresh_membership_and_returns_snapshot(self):
        self.record._cache = {"steps": [{"id": 99}]}
        self.assertIsNone(self.record.delete_step(99))
        step = self.record.delete_step(3)
        self.assertEqual((step.ID, step.text, step.status), (3, "Align", True))
        self.assertIsNone(self.record.delete_step(3))
        self.assertEqual(self.writes, [("DELETE", "experiments/17/steps/3", {})])

    def test_only_confirmed_concurrent_deletion_is_treated_as_absent(self):
        def deleted_elsewhere(*args):
            self.rows.pop(0)
            raise ep.rest.ApiException(status=404)

        with patch.object(self.api.steps, "delete_step", side_effect=deleted_elsewhere):
            self.assertIsNone(self.record.delete_step(2))
        for status in (403, 404):
            with patch.object(self.api.steps, "delete_step", side_effect=ep.rest.ApiException(status=status)):
                with self.assertRaises(ep.rest.ApiException):
                    self.record.delete_step(3)

    def test_reorder_only_writes_changed_groups_once(self):
        self.record = Resource(self.api, 17)
        steps = self.record.reorder_steps([2, 3, 5, 4])
        self.record.reorder_steps([2, 3, 5, 4])
        self.assertEqual([(s.ID, s.text, s.status) for s in steps], [
            (2, "Align", False), (3, "Align", True), (5, "Measure", False), (4, "Calibrate", True),
        ])
        self.assertEqual(self.writes, [("PATCH", "items/17/steps", {
            "grouped_ordering": [{"group_id": 9, "step_ids": [5, 4]}],
        })])

    def test_invalid_inputs_and_membership_errors_never_write(self):
        for ids in ([3, 2], [2, 3, 4, 4], [2, 3, 4, 99], [2, 4, 3, 5], [2, 3, 4, True]):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                self.record.reorder_steps(ids)
        for args in ({}, {"text": " "}, {"text": "x|y"}, {"text": "µ" * 32768}, {"checked": 0}):
            with self.subTest(args=list(args)), self.assertRaises((ValueError, TypeError)):
                self.record.update_step(2, **args)
        with self.assertRaises(KeyError):
            self.record.update_step(99, text="Other")
        with self.assertRaises(ValueError):
            self.record.delete_step(True)
        self.rows[0]["item_id"] = 88
        with self.assertRaisesRegex(ValueError, "another record"):
            self.record.delete_step(2)
        self.assertFalse(self.writes)

    def test_immutable_step_still_allows_completion(self):
        self.rows[0]["is_immutable"] = 1
        with self.assertRaisesRegex(ValueError, "immutable"):
            self.record.update_step(2, text="Changed", checked=True)
        with self.assertRaisesRegex(ValueError, "immutable"):
            self.record.delete_step(2)
        with self.assertRaisesRegex(ValueError, "immutable"):
            self.record.reorder_steps([3, 2, 4, 5])
        self.assertFalse(self.writes)
        self.assertTrue(self.record.update_step(2, checked=True).status)

    def test_unsupported_ordering_never_recreates_steps(self):
        self.record._require_step_ordering()
        self.version = 60010
        for row in self.rows:
            row.pop("group_id")
        with self.assertRaisesRegex(NotImplementedError, "6.1"):
            self.record._require_step_ordering()
        with self.assertRaisesRegex(NotImplementedError, "6.1"):
            self.record.reorder_steps([3, 2, 4, 5])
        self.assertFalse(self.writes)

    def test_silent_server_failure_detected_without_retrying_or_toggling(self):
        self.ignore_writes = True
        with self.assertRaisesRegex(RuntimeError, "verify"):
            self.record.update_step(3, text="Changed", checked=False)
        with self.assertRaisesRegex(RuntimeError, "verify"):
            self.record.delete_step(2)
        with self.assertRaisesRegex(RuntimeError, "verify"):
            self.record.reorder_steps([3, 2, 4, 5])
        self.assertEqual(len(self.writes), 3)

    def test_creation_receipt_requires_only_a_post(self):
        self.assertEqual(self.record._post_step("Capture"), 8)
        self.assertEqual(self.writes, [("POST", "experiments/17/steps", {"body": "Capture"})])

    def test_invalid_creation_receipts_never_trigger_a_checkbox_update(self):
        for location in ("", "items/17/steps/2", "experiments/18/steps/2", "steps/0", "steps/8"):
            with self.subTest(location=location), patch.object(
                self.api.steps, "post_step_with_http_info", return_value=(None, 201, {"Location": location})
            ):
                with self.assertRaises(RuntimeError):
                    self.record.add_step("Align", checked=True)
        self.assertFalse(self.writes)
