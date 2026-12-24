"""Verify the team to-do list and directed unlink requests without a server."""

from io import BytesIO
import json
import unittest
from unittest.mock import patch
from urllib.parse import parse_qsl, urlsplit

import elabapi_python as ep
from urllib3.response import HTTPResponse

from elablink import Client, Experiment, Resource


class UnfinishedAndUnlinkTests(unittest.TestCase):
    def setUp(self):
        config = ep.Configuration()
        config.host = "https://fixture.invalid/api/v2"
        config.api_key = {"Authorization": "fixture"}
        sdk = ep.ApiClient(config)
        self.addCleanup(sdk.pool.join)
        self.addCleanup(sdk.pool.close)
        self.api = Client.__new__(Client)
        self.api.api_client = sdk
        self.api.experiment_links = ep.LinksToExperimentsApi(sdk)
        self.api.item_links = ep.LinksToItemsApi(sdk)
        self.links = {
            f"{source}/{source_id}/{target}_links": [{"entityid": str(i)} for i in [3, 5, 9]]
            for source in ("experiments", "items")
            for target in ("experiments", "items")
            for source_id in [3, 5]
        }
        self.unfinished = {
            "experiments": [{"id": 5, "title": "Run", "steps": [["7", "Align"], ["8", "Align"]]}],
            "items": [{"id": 5, "title": "Laser", "steps": [["7", "A | B, µ"]]}],
        }
        self.calls = []
        self.status = 204
        self.keep_link = False
        transport = patch.object(sdk.rest_client.pool_manager, "request", side_effect=self.request)
        transport.start()
        self.addCleanup(transport.stop)

    def request(self, method, url, **options):
        self.assertEqual(options["headers"]["Authorization"], "fixture")
        path = urlsplit(url).path.removeprefix("/api/v2/")
        query = dict(parse_qsl(urlsplit(url).query))
        query.update(options.get("fields") or [])
        self.calls.append((method, path, query))
        status = 200
        if path == "unfinished_steps":
            self.assertEqual(method, "GET")
            body = self.unfinished
        elif method == "GET":
            body = self.links[path]
        else:
            self.assertEqual(method, "DELETE")
            collection, target = path.rsplit("/", 1)
            if not self.keep_link:
                self.links[collection].remove({"entityid": target})
            status, body = self.status, None
        return HTTPResponse(
            body=BytesIO(json.dumps(body).encode() if status != 204 else b""),
            status=status,
            headers={"Content-Type": "application/json"},
            preload_content=options.get("preload_content", True),
        )

    def test_scoped_steps_keep_record_kind_and_distinct_duplicate_titles(self):
        first = {"kind": "experiment", "record_id": 5, "title": "Run", "step_id": 7, "text": "Align"}
        item = {"kind": "resource", "record_id": 5, "title": "Laser", "step_id": 7, "text": "A | B, µ"}
        self.assertEqual(self.api.list_unfinished_steps(), [first, {**first, "step_id": 8}, item])
        self.assertEqual(self.api.list_unfinished_steps(scope="team", kind="resource"), [item])
        self.assertEqual(self.calls, [
            ("GET", "unfinished_steps", {"scope": "user"}),
            ("GET", "unfinished_steps", {"scope": "team"}),
        ])
        self.unfinished = {"experiments": [], "items": []}
        self.assertEqual(self.api.list_unfinished_steps(), [])

    def test_invalid_query_or_response_is_not_a_valid_empty_list(self):
        for kwargs in ({"scope": "all"}, {"kind": "items"}):
            with self.assertRaises(ValueError):
                self.api.list_unfinished_steps(**kwargs)
        self.assertFalse(self.calls)
        for invalid in ("ambiguous", ["0", "Align"], [True, "Align"], ["7", None]):
            self.unfinished["items"][0]["steps"] = [invalid]
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.api.list_unfinished_steps()

    def test_unlink_all_four_directions_keeps_reverse_and_other_links(self):
        for record in (Experiment(self.api, 3), Resource(self.api, 3)):
            for target, unlink in (("experiments", record.unlink_experiment), ("items", record.unlink_resource)):
                self.calls.clear()
                path = f"{record.entity_type}/3/{target}_links"
                record._cache = {"title": "Stale"}
                self.assertTrue(unlink(5))
                self.assertIsNone(record._cache)
                self.assertFalse(unlink(5))
                self.assertEqual(self.calls, [
                    ("GET", path, {}), ("DELETE", path + "/5", {}),
                    ("GET", path, {}), ("GET", path, {}),
                ])
                self.assertEqual(self.links[path], [{"entityid": "3"}, {"entityid": "9"}])
                reverse = f"{target}/5/{record.entity_type}_links"
                self.assertIn({"entityid": "3"}, self.links[reverse])

    def test_unlink_rejects_bad_ids_before_writing(self):
        record = Experiment(self.api, 3)
        for bad in (True, 0, -1, 5.2, "5"):
            with self.assertRaises(ValueError):
                record.unlink_resource(bad)
        self.assertFalse(self.calls)
        for bad_row in ({"id": 5}, {"entityid": 5.2}, {"entityid": True}):
            self.links["experiments/3/items_links"] = [bad_row]
            with self.assertRaises(ValueError):
                record.unlink_resource(5)
        self.assertTrue(all(call[0] == "GET" for call in self.calls))

    def test_permissions_failures_and_unconfirmed_deletes_are_reported(self):
        record = Resource(self.api, 3)
        self.keep_link = True
        with self.assertRaisesRegex(RuntimeError, "verify removal"):
            record.unlink_experiment(5)
        for status in (403, 404):
            self.status = status
            with self.assertRaises(ep.rest.ApiException) as error:
                record.unlink_experiment(5)
            self.assertEqual(error.exception.status, status)
        self.keep_link = False
        self.assertFalse(record.unlink_experiment(5))  # raced a concurrent deletion
