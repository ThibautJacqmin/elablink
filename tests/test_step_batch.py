"""Batch validation and durable retries with a temporary home and a fake SDK."""

from copy import deepcopy
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from elablink import Experiment, Resource


class StepBatchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        home = patch.object(Path, "home", return_value=self.home)
        home.start()
        self.addCleanup(home.stop)

        self.api = Mock()
        self.api.configuration.host = "https://fixture.invalid/api/v2"
        self.api.configuration.api_key = {"Authorization": "private-fixture-key"}
        self.rows = [dict(id=4, body="Align laser", finished=0, group_id=None)]
        model = SimpleNamespace(to_dict=lambda: {"steps": deepcopy(self.rows)})
        self.api.experiments.get_experiment.return_value = model
        self.api.items.get_item.return_value = model
        self.steps = self.api.steps
        self.steps.read_steps.side_effect = lambda *args: deepcopy(self.rows)
        self.steps.post_step_with_http_info.side_effect = self.post
        self.record = Experiment(self.api, 17)
        self.create = {"op": "create", "ref": "laser", "text": "Align laser"}

    def post(self, kind, record_id, *, body):
        self.rows.append(dict(id=9, body=body["body"], finished=0, group_id=None))
        return None, 201, {"Location": f"/api/v2/{kind}/{record_id}/steps/9"}

    def assert_no_writes(self):
        self.steps.post_step_with_http_info.assert_not_called()
        self.steps.patch_step.assert_not_called()
        self.steps.delete_step.assert_not_called()
        self.api.api_client.call_api.assert_not_called()

    def test_interrupted_check_after_creation_resumes_by_id_and_replays(self):
        plan = [{**self.create, "checked": True}, {"op": "delete", "step_id": 4}]
        self.steps.patch_step.side_effect = TimeoutError("Timeout checking step")
        failed = self.record.bulk_update_steps(plan, request_id="check")
        self.assertEqual(failed["status"], "partial")
        self.assertEqual([r["status"] for r in failed["results"]], ["partial", "skipped"])
        self.assertEqual(failed["results"][0]["id"], 9)
        self.steps.delete_step.assert_not_called()

        def finish(kind, record_id, step_id, *, body):
            self.assertEqual((kind, record_id, step_id, body), ("experiments", 17, 9, {"action": "finish"}))
            self.rows[1]["finished"] = 1

        self.steps.patch_step.side_effect = finish
        self.steps.delete_step.side_effect = lambda *args: self.rows.pop(0)
        fresh = Experiment(self.api, 17)
        resumed = fresh.bulk_update_steps(plan, request_id="check")
        self.assertEqual(resumed["status"], "completed")
        self.assertEqual([r["id"] for r in resumed["results"]], [9, 4])
        self.assertEqual([(r["id"], r["finished"]) for r in self.rows], [(9, 1)])
        replay = fresh.bulk_update_steps(plan, request_id="check")
        self.assertTrue(replay["replayed"])
        self.assertEqual(replay["results"], resumed["results"])
        self.steps.post_step_with_http_info.assert_called_once()
        self.steps.delete_step.assert_called_once_with("experiments", 17, 4)
        self.assertEqual(self.steps.patch_step.call_count, 2)

        receipt, = self.home.rglob("*.json")
        saved = receipt.read_text(encoding="utf-8")
        self.assertNotIn("private-fixture-key", saved)
        self.assertNotIn("Align laser", saved)
        with self.assertRaisesRegex(ValueError, "request_id"):
            fresh.bulk_update_steps([self.create], request_id="check")
        self.api.configuration.api_key["Authorization"] = "another-key"
        with self.assertRaisesRegex(ValueError, "request_id"):
            fresh.bulk_update_steps(plan, request_id="check")

    def test_checkbox_response_lost_after_commit_never_toggles_back(self):
        def finish_then_timeout(*args, **kwargs):
            self.rows[1]["finished"] = 1
            raise TimeoutError("Lost finish response")

        self.steps.patch_step.side_effect = finish_then_timeout
        plan = [{**self.create, "checked": True}]
        record = Resource(self.api, 17)
        first = record.bulk_update_steps(plan, request_id="response")
        self.assertEqual(first["status"], "partial")
        retry = record.bulk_update_steps(plan, request_id="response")
        self.assertEqual(retry["status"], "completed")
        self.assertTrue(retry["results"][0]["checked"])
        self.steps.patch_step.assert_called_once_with("items", 17, 9, body={"action": "finish"})
        self.steps.post_step_with_http_info.assert_called_once()

    def test_partial_edit_identifies_confirmed_text_and_retries_only_the_checkbox(self):
        requests = []

        def patch_step(kind, record_id, step_id, *, body):
            requests.append(body)
            if "body" in body:
                self.rows[0]["body"] = body["body"]
            elif len(requests) == 2:
                raise TimeoutError("Checkbox request interrupted")
            else:
                self.rows[0]["finished"] = 1

        self.steps.patch_step.side_effect = patch_step
        plan = [{"op": "update", "step_id": 4, "text": "Measure", "checked": True}]
        result = self.record.bulk_update_steps(plan, request_id="edit")
        self.assertEqual(result["status"], "partial")
        self.assertTrue(result["results"][0]["text_confirmed"])
        self.assertFalse(result["results"][0]["checked_confirmed"])
        self.rows[0]["body"] = "Another operator's edit"
        interrupted = self.record.bulk_update_steps(plan, request_id="edit")
        self.assertIn("changed", interrupted["results"][0]["error"])
        self.assertEqual(len(requests), 2)
        self.assertEqual(self.rows[0]["body"], "Another operator's edit")
        self.rows[0]["body"] = "Measure"
        result = self.record.bulk_update_steps(plan, request_id="edit")
        self.assertEqual(result["status"], "completed")
        self.assertEqual(requests, [{"body": "Measure"}, {"action": "finish"}, {"action": "finish"}])

    def test_creation_receipt_for_existing_step_never_checks_it(self):
        self.steps.post_step_with_http_info.side_effect = None
        self.steps.post_step_with_http_info.return_value = (None, 201, {"Location": "steps/4"})
        plan = [{**self.create, "checked": True}]
        for _ in range(2):
            result = self.record.bulk_update_steps(plan, request_id="bad-receipt")
            self.assertEqual(result["results"][0]["status"], "uncertain")
        self.steps.patch_step.assert_not_called()
        self.steps.post_step_with_http_info.assert_called_once()

    def test_post_with_unknown_outcome_is_not_repeated(self):
        self.steps.post_step_with_http_info.side_effect = TimeoutError("Response lost")
        for _ in range(2):
            result = self.record.bulk_update_steps([self.create], request_id="lost")
            self.assertEqual(result["results"][0]["status"], "uncertain")
        self.steps.post_step_with_http_info.assert_called_once()

    def test_invalid_late_operations_never_write_or_publish_simulated_cache(self):
        self.record._cache = {"steps": deepcopy(self.rows)}
        delete = {"op": "delete", "step_id": 4}
        for tail in (
            [self.create],
            [{"op": "update", "step_id": True, "checked": True}],
            [{"op": "update", "step_id": 4, "checked": 0}],
            [{"op": "update", "step_id": 4, "text": "a|b"}],
            [{"op": "update", "step_id": 4, "extra": "field", "text": "Change"}],
            [{"op": "reorder", "step_ids": [5, 4]}],  # never accept a guessed creation ID
            [{"op": "reorder", "step_ids": ["unknown", 4]}],
            [delete, delete],
            [delete, {"op": "update", "step_id": 4, "checked": True}],
        ):
            with self.subTest(tail=tail):
                with self.assertRaises(ValueError):
                    self.record.bulk_update_steps([self.create, *tail], request_id="invalid")
                self.assertEqual(self.record._cache["steps"], self.rows)
                self.assert_no_writes()

    def test_ordering_new_steps_on_legacy_server_is_rejected_before_creation(self):
        self.rows[0].pop("group_id")
        new_steps = [
            self.create,
            {"op": "create", "ref": "capture", "text": "Capture spectrum"},
            {"op": "reorder", "step_ids": ["capture", "laser"]},
        ]
        unsupported = NotImplementedError("Native step reordering requires eLabFTW 6.1")
        with patch.object(self.record, "_require_step_ordering", side_effect=unsupported):
            for prefix in ([{"op": "delete", "step_id": 4}], []):
                with self.subTest(prefix=prefix):
                    with self.assertRaisesRegex(NotImplementedError, "6.1"):
                        self.record.bulk_update_steps(prefix + new_steps, request_id="legacy")
                    self.assert_no_writes()
                    self.rows.clear()
