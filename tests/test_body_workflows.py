"""Cross-cutting source selection, verification and attachment failure scenarios."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from elablink import Client, Experiment, Resource
from elablink import _body


SOURCE = (
    r'<h2>Series</h2><p>First \(f_0\)</p><p>Second</p>'
    '<h3>Limits</h3><p>Inner</p><h2>Other</h2><p>Last</p>'
    '<table><tr><td>A</td></tr><tr><td>6<br>B<sub>2</sub></td></tr></table>'
)
OLD = "app/download.php?f=old.png&amp;storage=1"


class BodyWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.api = SimpleNamespace(configuration=SimpleNamespace(host="https://lab.invalid/api/v2"))
        self.files = [
            {"id": 31, "real_name": "data.png", "long_name": "old.png", "item_id": 17},
            {"id": 32, "real_name": "plot.py", "long_name": "a+b.py", "storage": 2},
            {"id": 33, "real_name": "data.png", "long_name": "other.png"},
            {"id": 34, "real_name": "old.png", "long_name": "gone.png", "state": 3},
            {"id": 35, "real_name": "foreign.png", "long_name": "foreign.png", "item_id": 99},
        ]
        self.row = dict(content_type=1, body=SOURCE, uploads=self.files, modified_at="2026-01-02")
        self.record = self.make_record(Experiment)
        self.v = self.record.get_record_state()["version"]
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.new = Path(tmp.name) / "new.png"
        self.new.write_bytes(b"fixture")

    def make_record(self, cls):
        record = cls(self.api, 17)
        record.refresh = Mock(return_value=self.row)
        record._cache = self.row
        record._sync = Mock(side_effect=self.row.update)
        record.add_comment = Mock()
        return record

    def test_scoped_pagination_projection_and_search(self):
        first = self.record.body_outline(section_id="s1", depth=1, text_chars=3, limit=2)
        self.assertTrue(first["blocks"][0]["has_math"])
        self.assertEqual(first["blocks"][0]["text"], "Ser")
        self.assertEqual(first["next_offset"], 2)
        rest = self.record.body_outline(section_id="s1", depth=1, offset=2, expected_version=self.v)
        self.assertEqual([x["id"] for x in rest["blocks"]], ["p2", "s2"])
        first = self.record.get_body_block("t1", fields=["cells_html"], limit=1, expected_version=self.v)
        self.assertEqual(first["cells_html"], [["A"]])
        self.assertEqual(first["next_offset"], 1)
        self.assertNotIn("html", first)
        self.assertEqual(self.record.find_in_record_body("Last", section_id="s1")["total"], 0)
        hits = self.record.find_in_record_body(r"F\w+T", regex=True, section_id="s1")
        self.assertEqual([x["block_id"] for x in hits["matches"]], ["p1"])
        with self.assertRaisesRegex(ValueError, "regular expression"):
            self.record.find_in_record_body("(", regex=True)

    def test_original_selectors_follow_a_moved_subtree_and_insert(self):
        edits = [
            dict(op="move_record_block", block_id="s3", target_block_id="s1", position="before"),
            dict(op="insert_record_paragraph", block_id="p1", position="before", text="New"),
            dict(op="replace_record_text", block_id="p1", old="First", new="Start"),
            dict(op="delete_record_block", block_id="p2"),
            dict(op="replace_record_paragraph", paragraph_id="p3", html="<b>Inside</b>"),
        ]
        for invalid in [dict(op="delete_record_block", block_id="p2"),
                        dict(op="insert_record_block", block_id="p3", html="{{upload:34}}")]:
            with self.assertRaises(ValueError):
                self.record.apply_record_edits(edits + [invalid], expected_version=self.v)
            self.record._sync.assert_not_called()
        result = self.record.apply_record_edits(edits, expected_version=self.v, reason="QA & review")
        expected = (SOURCE[SOURCE.index("<h2>Other"):] + SOURCE[:SOURCE.index("<h2>Other")])
        expected = expected.replace("First", "New</p><p>Start").replace("<p>Second</p>", "")
        self.record._sync.assert_called_once_with({"body": expected.replace("Inner", "<b>Inside</b>")})
        self.assertEqual(result["renumbered"]["p1"], "p3")
        self.assertIn("p2", result["removed_block_ids"])
        self.assertEqual(result["renumbered"]["s3"], "s1")
        self.assertTrue(result["stored_exact"])
        self.record.add_comment.assert_called_once_with("Edit reason: QA &amp; review")
        with self.assertRaisesRegex(ValueError, "version_mismatch"):
            self.record.apply_record_edits(edits, expected_version=self.v)
        self.record._sync.assert_called_once()

    def test_image_and_caption_must_use_active_uploads_on_this_resource(self):
        record = self.make_record(Resource)
        version = record.get_record_state()["version"]
        for invalid in (34, 35, 0, True, 32):
            with self.assertRaises(ValueError):
                record.insert_image("p1", invalid, expected_version=version)
        record._sync.assert_not_called()
        record.insert_image("p1", 31, width=320, alt="Plot",
                            caption_html='<a href="{{upload:32}}">Model</a>', expected_version=version)
        self.assertIn("a%2Bb.py&amp;storage=2", self.row["body"])
        image, = record.body_outline(types=["image"])["blocks"]
        self.assertEqual(image["upload_id"], 31)
        self.assertTrue(image["has_link"] and image["has_image"])
        self.assertEqual(record.find_in_record_body("Model")["matches"][0]["block_id"], image["id"])

    def test_audit_and_repair_only_real_attributes(self):
        untouched = f'<p><code>{OLD}</code><a href="https://other.invalid/{OLD}">Other</a></p>'
        self.row["body"] = untouched + f'<img src="{OLD}"><a href="{OLD}">Plot</a><a href="download.php?f=gone.png">old</a>'
        audit = self.record.check_record_links()
        self.assertEqual(audit["referenced_count"], 1)
        self.assertEqual(audit["attachment_count"], 3)
        self.assertCountEqual([row["type"] for row in audit["issues"]],
                              ["missing", "unreferenced", "unreferenced", "duplicate_name"])
        self.api.replace_upload = Mock(side_effect=self.swap)
        args = dict(upload_id=31, path=self.new, expected_version=audit["version"])
        plan = self.record.replace_attachment_and_links(**args, preview=True)
        self.assertEqual(plan["links"], 2)
        self.api.replace_upload.assert_not_called()
        saved = self.record.replace_attachment_and_links(**args)
        self.assertEqual(saved["links_updated"], 2)
        self.assertFalse(saved["partial"])
        self.assertTrue(self.row["body"].startswith(untouched))
        self.assertEqual(self.row["body"].count("f=new.png"), 2)
        self.record._sync.assert_called_once()

    def swap(self, *args, **kwargs):
        self.files[0] = dict(id=79, real_name="data.png", long_name="new.png", item_id=17)
        return 79

    def test_concurrent_edit_after_upload_is_reported_without_second_write(self):
        def race(*args, **kwargs):
            self.row["body"] += "<p>Other writer</p>"
            return self.swap()
        self.api.replace_upload = Mock(side_effect=race)
        self.row["body"] = f'<p><img src="{OLD}"></p>'
        version = self.record.get_record_state()["version"]
        result = self.record.replace_attachment_and_links(31, self.new, expected_version=version)
        self.assertTrue(result["partial"])
        self.assertIn("Do not repeat", result["warning"])
        self.assertEqual(result["upload_id"], 79)
        self.api.replace_upload.assert_called_once()
        self.record._sync.assert_not_called()

    def test_replacement_location_must_belong_to_same_record(self):
        client = Client.__new__(Client)
        client.api_client = Mock()
        for path in ("items/17/uploads/91", "experiments/2/uploads/91", "uploads/91", ""):
            client.api_client.call_api.return_value = None, 201, {"Location": path}
            with self.assertRaisesRegex(RuntimeError, "verified ID"):
                client.replace_upload("experiments", 17, 31, self.new, return_id=True)

    def test_save_verification_and_local_history_failure(self):
        def sanitize(payload):
            self.row["body"] = payload["body"].replace(' style="color:red"', "")
        self.record._sync.side_effect = sanitize
        with patch.object(_body, "_remember", side_effect=[None, OSError("full")]):
            result = self.record.replace_paragraph("p1", html='<b style="color:red">Fit</b>',
                                                  expected_version=self.v, reason="review")
        self.assertTrue(result["applied"])
        self.assertFalse(result["history_recorded"] or result["stored_equals_sent"])
        self.assertEqual(result["error_code"], "sanitiser_changed_content")
        self.assertIn("color:red", json.dumps(result["sanitiser_changes"]))
        self.record.add_comment.assert_not_called()

    def test_long_image_url_does_not_hide_rewritten_attributes(self):
        prefix = '<img src="app/download.php?f=' + "a" * 160 + '" '
        sent = prefix + 'alt="Plot" style="max-width:100%;" width="320">'
        stored = prefix + 'width="320" alt="download.php">'
        equal, changes, truncated = _body._verify(sent, stored, "html", "html")
        self.assertFalse(equal or truncated)
        self.assertEqual([x["attribute"] for x in changes], ["alt", "style"])
        self.assertEqual(changes[0]["before"], "Plot")
        self.assertEqual(changes[0]["after"], "download.php")
        self.assertIsNone(changes[1]["after"])
