"""Offline checks for authenticated record and team tag operations."""

from io import BytesIO
import json
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

import elabapi_python as ep
from urllib3.response import HTTPResponse

from elablink import Client, Experiment, InvalidTag, Resource


class TagManagementTests(unittest.TestCase):
    def setUp(self):
        config = ep.Configuration()
        config.host = "https://fixture.invalid/api/v2"
        config.api_key = {"Authorization": "fixture-tag-key"}
        sdk = ep.ApiClient(config)
        self.addCleanup(sdk.pool.join)
        self.addCleanup(sdk.pool.close)
        self.api = Client.__new__(Client)
        self.api._team_id = 4
        self.api.tags = ep.TagsApi(sdk)
        self.api.team_tags = ep.TeamTagsApi(sdk)
        transport = patch.object(sdk.rest_client.pool_manager, "request", side_effect=self.request)
        transport.start()
        self.addCleanup(transport.stop)
        self.team = {1: "Control", 2: "2026", 3: "Other", 4: "Échantillon"}
        self.members = {"experiments": [1, 3], "items": [2, 3]}
        self.failing = {}
        self.tag_receipt = 5
        self.writes = []

    def request(self, method, url, **options):
        self.assertEqual(options["headers"]["Authorization"], "fixture-tag-key")
        path = urlsplit(url).path.removeprefix("/api/v2/")
        entity, parent, endpoint, *target = path.split("/")
        self.assertEqual(endpoint, "tags")
        self.assertEqual(parent, "4" if entity == "teams" else "17")
        status, result = 200, {}
        if method != "GET":
            body = json.loads(options["body"] or "{}")
            self.writes.append((method, path, body))
        if (method, path) in self.failing:
            status, result = self.failing[(method, path)]
        elif entity == "teams":
            if method == "POST":
                self.team[5] = body["tag"]
                status = 201
            elif method == "PATCH":
                self.assertEqual(body["action"], "updatetag")
                self.team[int(target[0])] = body["tag"]
            elif method == "DELETE":
                del self.team[int(target[0])]
                status = 204
            else:
                self.assertEqual(method, "GET")
            if status == 200:
                result = [{"id": i, "team": 4, "tag": name, "item_count": 2}
                          for i, name in self.team.items()]
        elif entity not in self.members:
            status, result = 404, {"code": 404, "message": "Missing"}
        elif method == "GET":
            result = [{"tag_id": i, "tag": self.team[i]} for i in self.members[entity]]
        elif method == "PATCH":
            self.assertEqual(body, {"action": "unreference"})
            # 6.1.2 affects every entity of this numeric ID. Preflight must catch conflicts.
            for ids in self.members.values():
                if int(target[0]) in ids:
                    ids.remove(int(target[0]))
            result = {"id": 17, "title": "Fixture"}
        else:
            self.assertEqual(method, "POST")
            tag_id = {name: i for i, name in self.team.items()}[body["tag"]]
            self.members[entity].append(tag_id)
            status = 201
        headers = {"Content-Type": "application/json"}
        if method == "POST" and entity == "teams":
            headers["Location"] = f"/api/v2/teams/4/tags/{self.tag_receipt}"
        return HTTPResponse(
            body=BytesIO(json.dumps(result).encode()), status=status,
            headers=headers,
            preload_content=options.get("preload_content", True),
        )

    def test_create_rename_and_delete_by_id_are_verified_and_retryable(self):
        self.assertEqual(self.api.list_team_tags()[0], {"id": 1, "tag": "Control", "item_count": 2})
        self.assertTrue(self.api.create_tag("Laser")["created"])
        self.assertFalse(self.api.create_tag("Laser")["created"])
        saved = self.api.rename_tag(5, "Laser UV", expected_tag="Laser")
        self.assertEqual((saved["id"], saved["tag"], saved["previous_tag"]), (5, "Laser UV", "Laser"))
        self.assertFalse(self.api.rename_tag(5, "Laser UV")["renamed"])
        self.assertTrue(self.api.delete_tag(5, expected_tag="Laser UV")["deleted"])
        self.assertFalse(self.api.delete_tag(5, expected_tag="Laser UV")["deleted"])
        self.assertEqual(self.writes, [
            ("POST", "teams/4/tags", {"tag": "Laser"}),
            ("PATCH", "teams/4/tags/5", {"action": "updatetag", "tag": "Laser UV"}),
            ("DELETE", "teams/4/tags/5", {}),
        ])

    def test_tag_creation_receipt_is_checked_against_the_fresh_catalog(self):
        self.tag_receipt = 0
        self.assertFalse(self.api.create_tag("Concurrent")["created"])
        self.tag_receipt = 99
        with self.assertRaisesRegex(RuntimeError, "verify tag creation"):
            self.api.create_tag("Mismatch")

    def test_avoid_accidental_merges_or_stale_writes(self):
        for invalid in ("", " ", " Control", "a|b", "a\\b", "control", "ECHANTILLON"):
            with self.subTest(tag=invalid), self.assertRaises(ValueError):
                self.api.create_tag(invalid)
        with self.assertRaises(ValueError):
            self.api.rename_tag(1, "échantillon")
        with self.assertRaises(ValueError):
            self.api.rename_tag(1, "Other")
        with self.assertRaises(ValueError):
            self.api.rename_tag(1, "Next", expected_tag="Wrong")
        with self.assertRaises(ValueError):
            self.api.delete_tag(1, expected_tag="Wrong")
        with self.assertRaises(ValueError):
            self.api.delete_tag(True, expected_tag="Control")
        self.assertFalse(self.writes)

    def test_record_tag_id_supports_single_removal(self):
        for record, tag_id in ((Experiment(self.api, 17), 1), (Resource(self.api, 17), 2)):
            tag = self.team[tag_id]
            self.assertEqual(record.list_tags()[0], {"id": tag_id, "tag": tag})
            self.assertTrue(record.remove_tag(tag)["removed"])
            self.assertFalse(record.remove_tag(tag)["removed"])
            self.assertEqual(self.members[record.entity_type], [3])
            self.assertIn(tag_id, self.team)
        self.assertEqual([path for _, path, _ in self.writes],
                         ["experiments/17/tags/1", "items/17/tags/2"])

    def test_complete_plan_preflight_includes_sibling_ids_and_templates(self):
        record = Experiment(self.api, 17)
        for args in (
            {"add": ["2026"], "remove": ["Other"]},
            {"add": ["2026"], "remove": ["Unknown"]},
            {"add": ["2026"], "remove": ["2026"]},
            {"add": ["2026", "2026"]},
            {"add": "2026"}, {},
        ):
            with self.subTest(args=args), self.assertRaises((ValueError, InvalidTag)):
                record.update_tags(**args)
        for template in ("items_types", "experiments_templates"):
            self.members[template] = [1]
            with self.assertRaisesRegex(ValueError, "same numeric ID"):
                record.update_tags(add=["2026"], remove=["Control"])
            del self.members[template]
        self.assertFalse(self.writes)

    def test_no_removal_on_forbidden_or_unverifiable_sibling(self):
        for error in ((403, {"code": 403}), (404, {}), (503, {"error": "sensitive"})):
            self.failing[("GET", "items_types/17/tags")] = error
            with self.assertRaisesRegex(RuntimeError, "Cannot rule out"):
                Experiment(self.api, 17).remove_tag("Control")
        self.assertFalse(self.writes)

    def test_bulk_partial_error_then_retry_keeps_unrelated_tags(self):
        record = Resource(self.api, 17)
        self.failing[("PATCH", "items/17/tags/2")] = 403, {"error": "sensitive"}
        plan = dict(add=["Échantillon"], remove=["2026"])
        result = record.update_tags(**plan)
        self.assertEqual(result["status"], "partial")
        self.assertIn("403", result["results"][1]["error"])
        self.assertNotIn("sensitive", str(result))
        self.failing.clear()
        result = record.update_tags(**plan)
        self.assertEqual(result["status"], "completed")
        self.assertEqual([x["status"] for x in result["results"]], ["unchanged", "applied"])
        self.assertEqual(self.members, {"experiments": [1, 3], "items": [3, 4]})
        self.assertEqual([m for m, _, _ in self.writes], ["POST", "PATCH", "PATCH"])
