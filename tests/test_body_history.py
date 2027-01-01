"""Offline checks for authenticated revision reads, body diff and retry safety."""

from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

import elabapi_python as ep
from urllib3.response import HTTPResponse

from elablink import Client, Experiment, Resource


ORIGINAL = "<h2>Run</h2><p>Time 45 s</p>"
APPEND = '<details class="mce-accordion"><summary>Simulation</summary><p>Ready</p></details>'


class BodyHistoryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        config = ep.Configuration()
        config.host = "https://fixture.invalid/api/v2"
        config.api_key = {"Authorization": "offline-history-key"}
        sdk = ep.ApiClient(config)
        self.addCleanup(sdk.pool.join)
        self.addCleanup(sdk.pool.close)
        self.api = Client.__new__(Client)
        self.api.api_client = sdk
        self.api.body_history_dir = Path(directory.name) / "journal"
        self.api.experiments = ep.ExperimentsApi(sdk)
        self.api.items = ep.ItemsApi(sdk)
        self.api.comments = ep.CommentsApi(sdk)
        self.row = {"id": 17, "body": ORIGINAL, "content_type": 1, "modified_at": "2026-01-02",
                    "uploads": [{"id": 1, "state": 1}, {"id": 2, "state": 3}]}
        self.record = Experiment(self.api, 17)
        self.revision = {"id": 31, "item_id": 17, "content_type": 1,
                         "body": "<p>Prior {{upload:4834}}</p>"}
        self.revision_status = 200
        self.writes = []
        transport = patch.object(sdk.rest_client.pool_manager, "request", side_effect=self.request)
        transport.start()
        self.addCleanup(transport.stop)

    def request(self, method, url, **options):
        self.assertEqual(options["headers"]["Authorization"], "offline-history-key")
        path = urlsplit(url).path.removeprefix("/api/v2/")
        route, ident, *rest = path.split("/")
        self.assertIn(route, {"experiments", "items"})
        self.assertEqual(ident, "17")
        status, response = 200, self.row
        if method != "GET":
            payload = json.loads(options["body"])
            self.writes.append((method, path, payload))
            if rest == ["comments"]:
                self.assertEqual(method, "POST")
                status, response = 201, {}
            else:
                self.assertEqual(method, "PATCH")
                if "bodyappend" in payload:
                    self.assertEqual(set(payload), {"bodyappend"})
                    self.row["body"] += payload["bodyappend"]
                else:
                    self.assertEqual(set(payload), {"body"})
                    self.row.update(payload)
        elif rest == ["revisions"]:
            status = self.revision_status
            response = [self.revision] if status == 200 else {}
        elif rest == ["revisions", "31"]:
            response = self.revision
        else:
            self.assertEqual(rest, [])
        return HTTPResponse(body=BytesIO(json.dumps(response).encode()), status=status,
                            headers={"Content-Type": "application/json"},
                            preload_content=options.get("preload_content", True))

    def test_external_writer_blocks_stale_edit_and_diff_finds_accordion(self):
        state = self.record.get_record_state()
        self.assertEqual(state["attachment_count"], 1)
        self.assertEqual(state["body_length"], len(ORIGINAL))
        self.assertNotIn("body", state)
        self.row["body"] += APPEND
        fresh = Experiment(self.api, 17)
        with self.assertRaisesRegex(ValueError, "version_mismatch"):
            fresh.replace_record_body("bad", expected_version=state["version"])
        self.assertFalse(self.writes)
        with self.assertRaisesRegex(ValueError, "version_mismatch"):
            fresh.diff_record_body(from_version=state["version"], expected_version=state["version"])
        diff = fresh.diff_record_body(from_version=state["version"])
        self.assertTrue(any("Simulation" in item["after"] and item["change"] == "added"
                            for item in diff["changes"]))
        result = fresh.replace_text("p1", "45 s", "50 s", expected_version=diff["version"])
        self.assertTrue(result["stored_equals_sent"])
        self.assertEqual(self.row["body"], ORIGINAL.replace("45", "50") + APPEND)

    def test_server_revisions_restore_only_source_and_verify_membership(self):
        for cls in (Experiment, Resource):
            record = cls(self.api, 17)
            self.row["body"] = ORIGINAL
            history = record.list_record_revisions(limit=1)
            self.assertTrue(history["server_revisions"])
            self.assertEqual(history["next_offset"], 1)
            self.assertEqual(history["revisions"][0]["id"], 31)
            self.assertNotIn("body", history["revisions"][0])
            self.assertTrue(record.diff_record_body(revision=31)["changes"])
            args = dict(expected_version=history["version"])
            with self.assertRaisesRegex(ValueError, "revision_not_found"):
                record.restore_record_revision(99, **args)
            self.revision["item_id"] = 99
            with self.assertRaisesRegex(ValueError, "does not match"):
                record.restore_record_revision(31, **args)
            self.revision["item_id"] = 17
            plan = record.restore_record_revision(31, preview=True, **args)
            self.assertFalse(plan["applied"])
            self.assertEqual(self.row["body"], ORIGINAL)
            saved = record.restore_record_revision(31, **args)
            self.assertTrue(saved["applied"])
            self.assertEqual(self.row["body"], self.revision["body"])
            self.assertEqual(self.writes[-1][1], f"{record.entity_type}/17")
        self.assertEqual(len(self.writes), 2)

    def test_missing_endpoint_local_fallback_does_not_hide_access_errors(self):
        self.revision_status = 404
        version = self.record.list_record_revisions()["version"]
        self.row["body"] = APPEND
        listing = self.record.list_record_revisions()
        self.assertFalse(listing["server_revisions"])
        self.assertEqual(len(listing["revisions"]), 2)
        self.record.restore_record_revision(from_version=version, expected_version=listing["version"])
        self.assertEqual(self.row["body"], ORIGINAL)
        self.revision_status = 403
        with self.assertRaises(ep.rest.ApiException):
            self.record.list_record_revisions()

    def test_isolation_and_bounded_snapshots(self):
        version = self.record.get_record_state()["version"]
        self.row["body"] = APPEND
        with self.assertRaisesRegex(ValueError, "version_not_found"):
            Resource(self.api, 17).diff_record_body(from_version=version)
        with patch.dict(self.api.api_client.configuration.api_key, {"Authorization": "other"}):
            with patch.object(self.record, "refresh", return_value=self.row):
                with self.assertRaisesRegex(ValueError, "version_not_found"):
                    self.record.diff_record_body(from_version=version)
        for i in range(13):
            self.row["body"] = f"<p>{i}</p>"
            self.record.get_record_state()
        listing = self.record.list_record_revisions()
        self.assertEqual(sum(r["source"] == "local" for r in listing["revisions"]), 12)
        with self.assertRaisesRegex(ValueError, "version_not_found"):
            self.record.diff_record_body(from_version=version)
        for file in self.api.body_history_dir.iterdir():
            self.assertNotIn(b"offline-history-key", file.read_bytes())

    def test_preview_makes_no_receipts_and_retries_do_not_duplicate(self):
        from elablink._body import _snapshot
        version = _snapshot(self.record, self.row)[2]
        args = dict(idempotency_key="run-1", expected_version=version)
        self.record.append_record_body(APPEND, preview=True, **args)
        self.record.add_record_comment("Hello", preview=True, **args)
        self.assertFalse(self.api.body_history_dir.exists())
        self.assertFalse(self.writes)
        saved = self.record.append_record_body(APPEND, **args)
        self.assertTrue(saved["applied"])
        replay = Experiment(self.api, 17).append_record_body(APPEND, **args)
        self.assertTrue(replay["replayed"])
        self.assertFalse(replay["applied"])
        self.assertEqual(self.row["body"], ORIGINAL + APPEND)
        with self.assertRaisesRegex(ValueError, "idempotency_conflict"):
            self.record.append_record_body("Other", **args)
        args.update(expected_version=saved["version"])
        self.record.add_record_comment("Hello", **args)
        self.assertTrue(self.record.add_record_comment("Hello", **args)["replayed"])
        self.assertEqual(len(self.writes), 2)

    def test_failed_or_concurrent_request_cannot_be_replayed_blindly(self):
        with patch.object(self.record, "add_comment", side_effect=TimeoutError()):
            with self.assertRaises(TimeoutError):
                self.record.add_record_comment("Hello", idempotency_key="timeout")
        with self.assertRaisesRegex(RuntimeError, "idempotency_uncertain"):
            self.record.add_record_comment("Hello", idempotency_key="timeout")
        self.assertFalse(self.writes)

    def test_consent_rechecks_the_proposed_version(self):
        def confirm(plan):
            self.assertTrue(plan["preview"])
            self.row["body"] += APPEND

        with self.assertRaisesRegex(ValueError, "version_mismatch"):
            self.record.replace_record_body("changed", confirm=confirm)
        self.assertEqual(self.row["body"], ORIGINAL + APPEND)
        self.assertFalse(self.writes)

    def test_denial_creates_no_receipt_but_timeout_blocks_retries(self):
        args = dict(idempotency_key="test-append")

        def decline(plan):
            raise PermissionError("cancelled")

        with self.assertRaises(PermissionError):
            self.record.append_record_body(APPEND, confirm=decline, **args)
        self.assertFalse(self.api.body_history_dir.exists())
        with patch.object(self.record, "_sync", side_effect=TimeoutError()) as send:
            with self.assertRaisesRegex(RuntimeError, "Body save unconfirmed"):
                self.record.append_record_body(APPEND, **args)
            send.assert_called_once()
        with self.assertRaisesRegex(RuntimeError, "idempotency_uncertain"):
            self.record.append_record_body(APPEND, confirm=decline, **args)
        self.assertFalse(self.writes)

    def test_nested_retry_while_confirming_does_not_repeat_the_write(self):
        args = dict(idempotency_key="pending-approval")

        def allow_and_retry(plan):
            self.assertTrue(plan["preview"])
            first = Experiment(self.api, 17).append_record_body(APPEND, **args)
            self.assertTrue(first["applied"])

        result = self.record.append_record_body(APPEND, confirm=allow_and_retry, **args)
        self.assertTrue(result["replayed"])
        self.assertEqual(len(self.writes), 1)
        self.assertEqual(self.row["body"], ORIGINAL + APPEND)

    def test_confirmed_upload_urls_are_never_resolved_again(self):
        self.api.configuration = self.api.api_client.configuration
        token = '<a href="{{upload:1}}">Log</a>'
        for operation, payload in ((self.record.append_record_body, "bodyappend"),
                                   (self.record.replace_record_body, "body")):
            self.row["uploads"][0]["long_name"] = "approved"
            reviewed = []

            def confirm(plan):
                reviewed.append(plan["after"])
                self.row["uploads"][0]["long_name"] = "changed"

            result = operation(token, confirm=confirm)
            self.assertTrue(result["applied"])
            self.assertEqual(reviewed, [self.writes[-1][2][payload]])
            self.assertIn("f=approved", reviewed[0])

    def test_receipt_error_returns_confirmation_and_keeps_retry_blocked(self):
        from elablink import _body_history

        location = _body_history._location
        for operation, text in ((self.record.append_record_body, APPEND),
                                (self.record.add_record_comment, "Note")):
            before = len(self.writes)

            def deny_after_write(record, *, receipt=False):
                if receipt and len(self.writes) > before:
                    raise PermissionError("fixture path")
                return location(record, receipt=receipt)

            with patch.object(_body_history, "_location", side_effect=deny_after_write):
                result = operation(text, idempotency_key="disk-full")
            self.assertTrue(result["applied"])
            self.assertFalse(result["receipt_recorded"])
            self.assertIn("Do not retry", result["warning"])
            self.assertNotIn("fixture path", result["warning"])
            with self.assertRaisesRegex(RuntimeError, "idempotency_uncertain"):
                operation(text, idempotency_key="disk-full")
            self.assertEqual(len(self.writes), before + 1)
