"""Exercise targeted HTML edits through the SDK with an offline eLabFTW transport."""

from io import BytesIO
import json
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

import elabapi_python as ep
from urllib3.response import HTTPResponse

from elablink import Client, Experiment, Resource


HEADING = '<h2 id="etch">Etching</h2>'
INTRO = '<p class="note">Time <strong>45 s</strong> &amp; pressure 📈.</p>'
CHILD = '<h3>Images</h3><p><img src="download.php?f=7" alt="45 s"></p>'
NEXT = '<h2>Etching</h2><p><a href="/reference">45 s</a></p>'
TABLE = (
    '<table class="samples"><thead><tr><th>Sample</th><th>Status</th></tr></thead>'
    '<tbody><tr><td>A</td><td class="ok"><strong>Alive</strong></td></tr></tbody></table>'
)
BODY = HEADING + INTRO + CHILD + NEXT + TABLE


class BodyEditingTests(unittest.TestCase):
    def setUp(self):
        config = ep.Configuration()
        config.host = "https://fixture.invalid/api/v2"
        config.api_key = {"Authorization": "offline-key"}
        sdk = ep.ApiClient(config)
        self.addCleanup(sdk.pool.join)
        self.addCleanup(sdk.pool.close)
        self.api = Client.__new__(Client)
        self.api.api_client = sdk
        self.api.experiments = ep.ExperimentsApi(sdk)
        self.api.items = ep.ItemsApi(sdk)
        transport = patch.object(sdk.rest_client.pool_manager, "request", side_effect=self.request)
        transport.start()
        self.addCleanup(transport.stop)
        self.records = tuple(cls(self.api, 17) for cls in (Experiment, Resource))
        self.rows = {
            path: {"id": int(path.split("/")[1]), "title": "Test", "body": BODY,
                   "body_html": "<p>Rendered copy</p>", "content_type": 1}
            for path in ("experiments/17", "items/17", "experiments/18")
        }
        self.writes = []
        self.ignore_patch = False

    def request(self, method, url, **options):
        self.assertEqual(options["headers"]["Authorization"], "offline-key")
        path = urlsplit(url).path.removeprefix("/api/v2/")
        row = self.rows[path]
        if method != "GET":
            self.assertEqual(method, "PATCH")
            payload = json.loads(options["body"])
            self.assertEqual(set(payload), {"body"})
            self.writes.append((path, payload["body"]))
            if not self.ignore_patch:
                row.update(payload)
        return HTTPResponse(
            body=BytesIO(json.dumps(row).encode()), status=200,
            headers={"Content-Type": "application/json"},
            preload_content=options.get("preload_content", True),
        )

    def test_outline_and_block_reads_select_duplicate_headings_by_id(self):
        for record in self.records:
            outline = record.body_outline()
            blocks = {b["id"]: b for b in outline["blocks"]}
            self.assertEqual([blocks[key]["text"] for key in ("s1", "s3")], ["Etching"] * 2)
            self.assertEqual(blocks["s2"]["parent"], "s1")
            self.assertEqual(blocks["p1"]["parent"], "s1")
            self.assertEqual(blocks["t1"]["parent"], "s3")
            first = record.get_body_block("s1", expected_version=outline["version"])
            self.assertEqual(first["html"], HEADING + INTRO + CHILD)
            self.assertEqual(first["version"], outline["version"])
            table = record.get_body_block("t1", expected_version=outline["version"])
            self.assertEqual(table["cells"], [["Sample", "Status"], ["A", "Alive"]])
        self.assertFalse(self.writes)

    def test_section_replacement_preserves_heading_and_optionally_subsections(self):
        for record in self.records:
            version = record.body_outline()["version"]
            saved = record.replace_section("s1", "<p>Cooling</p>", expected_version=version)
            self.assertEqual(record.body, HEADING + "<p>Cooling</p>" + CHILD + NEXT + TABLE)
            self.assertNotEqual(saved["version"], version)
            record.replace_section("s1", "<p>Final</p>", include_subsections=True,
                                   expected_version=saved["version"])
            self.assertEqual(record.body, HEADING + "<p>Final</p>" + NEXT + TABLE)
        self.assertEqual([path for path, _ in self.writes], ["experiments/17"] * 2 + ["items/17"] * 2)

    def test_text_preview_and_commit_change_only_one_text_node(self):
        for record in self.records:
            version = record.body_outline()["version"]
            count = len(self.writes)
            plan = record.replace_text("p1", "45 s", "<50 & µs", expected_version=version, preview=True)
            self.assertTrue(plan["preview"] and plan["changed"])
            self.assertFalse(plan["applied"])
            self.assertIn("45 s", plan["before"])
            self.assertIn("50", plan["after"])
            self.assertEqual(len(self.writes), count)
            result = record.replace_text("p1", "45 s", "<50 & µs", expected_version=version)
            self.assertTrue(result["applied"])
            self.assertEqual(result["block_id"], "p1")
            expected = BODY.replace("45 s", "&lt;50 &amp; µs", 1)
            self.assertEqual(self.writes[count:], [(record.entity_type + "/17", expected)])
            self.assertEqual(record.body, expected)
            self.assertEqual(record.body_outline()["version"], result["version"])

    def test_paragraph_edits_preserve_attributes_and_section_boundaries(self):
        record = self.records[1]
        version = record.body_outline()["version"]
        result = record.replace_paragraph("p1", "<em>New</em>", expected_version=version)
        updated = BODY.replace(INTRO, '<p class="note"><em>New</em></p>')
        self.assertEqual(record.body, updated)
        inserted = record.insert_paragraph("s1", "x < y", expected_version=result["version"])
        self.assertEqual(record.body, updated.replace(NEXT, "<p>x &lt; y</p>" + NEXT))
        deleted = record.delete_body_block("s1", expected_version=inserted["version"])
        self.assertEqual(record.body, NEXT + TABLE)
        record.insert_paragraph("t1", "Before table", position="before",
                                expected_version=deleted["version"])
        self.assertTrue(record.body.endswith("<p>Before table</p>" + TABLE))

    def test_table_coordinates_include_header_and_one_row_is_appended(self):
        for record in self.records:
            version = record.body_outline()["version"]
            saved = record.update_table_cell("t1", 2, 2, "A & B", expected_version=version)
            self.assertEqual(record.body, BODY.replace("Alive", "A &amp; B"))
            added = record.add_table_row("t1", ["B", "<lost>"], expected_version=saved["version"])
            table = record.get_body_block("t1", expected_version=added["version"])
            self.assertEqual(table["cells"], [["Sample", "Status"], ["A", "A & B"], ["B", "<lost>"]])
            self.assertIn("&lt;lost", record.body)
            self.assertTrue(record.body.startswith(HEADING + INTRO + CHILD + NEXT))
            with self.assertRaises(ValueError):
                record.add_table_row("t1", ["B", "<lost>"], expected_version=saved["version"])
        self.assertEqual(len(self.writes), 4)

    def test_invalid_targets_or_ambiguous_edits_cannot_patch(self):
        record = self.records[0]
        self.rows["experiments/17"]["body"] = "<p>A A <b>B</b></p>" + TABLE
        version = record.body_outline()["version"]
        cases = [
            (record.replace_text, ("p1", "A", "C")),
            (record.replace_text, ("p1", "A B", "C")),
            (record.replace_text, ("p1", "missing", "C")),
            (record.replace_paragraph, ("t1", "bad")),
            (record.delete_body_block, ("p99",)),
            (record.replace_section, ("p1", "<p>bad</p>")),
            (record.add_table_row, ("t1", ["one"])),
            (record.update_table_cell, ("t1", 1, 3, "new")),
        ]
        for value in (0, -1, True, 3, 1.5, "1"):
            cases.append((record.update_table_cell, ("t1", value, 1, "new")))
        for method, args in cases:
            with self.subTest(method=method.__name__, args=args), self.assertRaises(ValueError):
                method(*args, expected_version=version)
        self.assertFalse(self.writes)

    def test_mixed_cell_content_and_merged_cells_are_protected(self):
        record = self.records[1]
        for content in ('<td><a href="/id">A</a> B</td>', '<td colspan="2">A</td>'):
            with self.subTest(content=content), self.assertRaises(ValueError):
                self.rows["items/17"]["body"] = TABLE.replace("<td>A</td>", content)
                version = record.body_outline()["version"]
                record.update_table_cell("t1", 2, 1, "new", expected_version=version)
        self.assertFalse(self.writes)

    def test_version_binds_record_kind_id_and_current_body(self):
        record, resource = self.records
        version = record.body_outline()["version"]
        for other in (resource, Experiment(self.api, 18)):
            with self.assertRaises(ValueError):
                other.delete_body_block("s1", expected_version=version)
        self.rows["experiments/17"]["body"] = "<p>Concurrent change</p>" + BODY
        with self.assertRaises(ValueError):
            record.get_body_block("p1", expected_version=version)
        with self.assertRaises(ValueError):
            record.delete_body_block("p1", expected_version=version)
        self.assertFalse(self.writes)

    def test_markdown_is_never_rewritten_as_html(self):
        record = self.records[0]
        row = self.rows["experiments/17"]
        row.update(content_type=2, body="## Etching\n\n45 s")
        with self.assertRaises(ValueError):
            version = record.body_outline()["version"]
            record.replace_paragraph("p1", "Body", expected_version=version)
        self.assertFalse(self.writes)

    def test_unconfirmed_save_is_reported_without_repeating_the_write(self):
        record = self.records[0]
        self.ignore_patch = True
        version = record.body_outline()["version"]
        with self.assertRaises(RuntimeError):
            record.delete_body_block("p1", expected_version=version)
        self.assertEqual(len(self.writes), 1)
