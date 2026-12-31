"""Source-level Markdown checks without a server or any laboratory data."""

import unittest

from elablink._body_markdown import MarkdownDocument


TABLE = "| Sample | State |\n| :--- | ---: |\n| A | Alive |"
BODY = "## Run ##\n\nTime **45 s**.\n\n### Samples\n\n" + TABLE + "\n\n## Run\n\nNext"


def edit(source, operation, block, **args):
    a, b, text = MarkdownDocument(source).edit(operation, block, **args)
    result = source[:a] + text + source[b:]
    MarkdownDocument(result)
    return result


class MarkdownTests(unittest.TestCase):
    def test_outline_uses_source_offsets_and_stable_heading_boundaries(self):
        source = BODY.replace("\n", "\r\n")
        doc = MarkdownDocument(source)
        outline = doc.outline()
        self.assertEqual([x["id"] for x in outline], ["s1", "p1", "s2", "t1", "s3", "p2"])
        self.assertEqual([x["parent"] for x in outline], [None, "s1", "s1", "s2", None, "s3"])
        self.assertEqual([x["text"] for x in outline if x["type"] == "section"], ["Run", "Samples", "Run"])
        self.assertFalse(outline[0]["accordion"])
        self.assertEqual(doc.read("s3")["markdown"], "## Run\r\n\r\nNext")
        self.assertEqual(doc.read("t1")["cells"], [["Sample", "State"], ["A", "Alive"]])

    def test_rename_section_replace_and_delete(self):
        renamed = edit(BODY, "rename_heading", "s1", text="New µ")
        self.assertEqual(renamed, BODY.replace("Run", "New µ", 1))
        intro = edit(BODY, "replace_section", "s1", content="Note", include_subsections=False)
        self.assertEqual(intro, BODY.replace("Time **45 s**.", "Note"))
        whole = edit(BODY, "replace_section", "s1", content="Note", include_subsections=True)
        self.assertEqual(whole, "## Run ##\n\nNote\n\n## Run\n\nNext")
        self.assertEqual(edit(BODY, "delete_body_block", "s1"), "## Run\n\nNext")

    def test_section_and_paragraph_insertions(self):
        source = edit("", "insert_section", "end", title="Run", content="New",
                      level=2, accordion=False, position="after")
        self.assertEqual(source, "## Run\n\nNew")
        added = edit(source, "insert_paragraph", "p1", text="A * B", position="before")
        self.assertEqual(MarkdownDocument(added).read("p1")["text"], "A * B")
        updated = edit(added, "replace_paragraph", "p2", content="**Done**")
        self.assertTrue(updated.endswith("\n\n**Done**"))
        with self.assertRaises(ValueError):
            edit(source, "insert_section", "end", title="Run", content="", level=1,
                 accordion=True, position="after")

    def test_exact_text_preserves_format_and_refuses_markup_targets(self):
        source = "## Run\n\nTime **45 s**. [report](https://lab.invalid) and `code`."
        changed = edit(source, "replace_text", "s1", old="45 s", new="12 s")
        self.assertEqual(changed, source.replace("45 s", "12 s"))
        for old in ("missing", "https://lab.invalid", "code", "Time **45", "*"):
            with self.subTest(old=old), self.assertRaises(ValueError):
                edit(source, "replace_text", "p1", old=old, new="new")
        with self.assertRaises(ValueError):
            edit("Echo Echo", "replace_text", "p1", old="Echo", new="changed")

    def test_pipe_table_header_alignment_and_escaping(self):
        updated = edit(BODY, "update_table_cell", "t1", row=2, column=2, text="Dead")
        self.assertEqual(updated, BODY.replace("Alive", "Dead"))
        added = edit(updated, "add_table_row", "t1", values=["B|C", "Check"])
        self.assertEqual(MarkdownDocument(added).read("t1")["cells"][-1], ["B|C", "Check"])
        self.assertTrue(added.endswith("\n\n## Run\n\nNext"))
        for r, c in ((True, 1), (2, 0), (1, 3)):
            with self.assertRaises(ValueError):
                edit(BODY, "update_table_cell", "t1", row=r, column=c, text="No")
        with self.assertRaises(ValueError):
            edit(BODY, "add_table_row", "t1", values=["A"])
        for bad in (TABLE.replace("Alive", "**Alive**"), TABLE.replace("| Alive |", "|")):
            with self.assertRaises(ValueError):
                edit(bad, "update_table_cell", "t1", row=2, column=2, text="Dead")

    def test_preserve_adjacent_cells_and_reference_links(self):
        simple = "|A|B|\n|-|-|\n| | |"
        filled = edit(simple, "update_table_cell", "t1", row=2, column=1, text="A|B")
        self.assertEqual(MarkdownDocument(filled).read("t1")["cells"][1], ["A|B", ""])
        with self.assertRaises(ValueError):
            edit("A|B\n-| -\nx|y", "update_table_cell", "t1", row=2, column=1, text="")
        linked = "| A | B |\n|---|---|\n| [run][id] | ok |\n\n[id]: https://lab.invalid"
        with self.assertRaises(ValueError):
            edit(linked, "update_table_cell", "t1", row=2, column=1, text="x")

    def test_protect_code_blocks_lists_quotes_and_raw_html(self):
        source = ("# Run\n\n```\n## Hidden\n```\n\n- nested\n\n> quote\n\n"
                  "<div>\n## secret\n</div>\n\nPlain")
        self.assertEqual([b["id"] for b in MarkdownDocument(source).outline()], ["s1", "p1"])
        for old in ("Hidden", "nested", "quote", "secret"):
            with self.subTest(old=old), self.assertRaises(ValueError):
                edit(source, "replace_text", "s1", old=old, new="Changed")
        for value in ("# Heading", "- list", "<b>raw</b>", "one\n\ntwo"):
            with self.assertRaises(ValueError):
                edit(source, "replace_paragraph", "p1", content=value)
        with self.assertRaises(ValueError):
            edit(source, "replace_section", "s1", content="```\nUnclosed", include_subsections=False)
        with self.assertRaises(ValueError):
            edit("```\ncode", "insert_paragraph", "end", text="Hidden", position="after")
        with self.assertRaises(ValueError):
            MarkdownDocument("Title\n=====")
