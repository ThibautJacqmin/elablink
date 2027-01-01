"""Offline source-splice tests for lists, rich cells, image summaries and moves."""

import unittest

from elablink._body_html import HTMLDocument, equivalent


def splice(source, operation, block_id, **kwargs):
    """Model the exact source substitution performed by the transport."""
    left, right, value = HTMLDocument(source).edit(operation, block_id, **kwargs)
    return source[:left] + value + source[right:]


LIST = ('<ul class="settings"><li title="one">Phase <b>one</b> &amp; final.</li>'
        '<li>Phase two<ol><li>Hold</li></ol></li></ul>')
TABLE = ('<table class="data"><thead><tr><th>Label</th><th>Count</th></tr></thead><tbody>'
         '<tr style="color: red"><td class="symbol">sigma<sub>0</sub></td>'
         '<td style="width: 55%;">6<br>6</td></tr></tbody></table>')


class RichBlockTests(unittest.TestCase):
    def test_normalization_preserves_significant_whitespace(self):
        source = "<p>A  &amp; B </p>\r\n<p>Next</p>"
        self.assertTrue(equivalent(source, "<p>A &#38; B</p><p>Next</p>"))
        for value in ("<pre><b>A  B</b></pre>", "<p><code>A  B</code></p>",
                      '<span style="white-space:pre-wrap">A  B</span>',
                      r"<p>\(A  B\)</p>", r"<p>\[A  B\]</p>",
                      "<p>$$A  B$$</p>", "<p>$A  B$</p>"):
            with self.subTest(value=value):
                self.assertFalse(equivalent(value, value.replace("  ", " ")))
        self.assertFalse(equivalent("<p>A&nbsp;B</p>", "<p>A B</p>"))
        self.assertFalse(equivalent("<p>A <b>B</b></p>", "<p>A<b>B</b></p>"))

    def test_merged_table_exposes_physical_cells_and_embedded_lists(self):
        source = '<table><tr><td colspan="2">' + LIST + '</td></tr></table><p>Other</p>'
        doc = HTMLDocument(source)
        grid = doc.read("t1")
        self.assertIn("table_warning", grid)
        self.assertEqual(grid["cells_html"], [[LIST]])
        self.assertEqual(doc.read("l1")["parent"], "t1")
        self.assertEqual(doc.read("p1")["html"], "<p>Other</p>")
        self.assertEqual(splice(source, "replace_text", "i3", old="Hold", new="Pause"),
                         source.replace("Hold", "Pause"))
        with self.assertRaises(ValueError):
            splice(source, "update_table_cell", "t1", row=1, column=1, html="<b>Lost</b>")

    def test_lists_and_items_have_independent_source_boundaries(self):
        source = "<h2>Protocol</h2>" + LIST + "<p>Elsewhere</p>"
        doc = HTMLDocument(source)
        self.assertEqual([(b["id"], b["parent"]) for b in doc.outline()],
                         [("s1", None), ("l1", "s1"), ("i1", "l1"), ("i2", "l1"),
                          ("l2", "i2"), ("i3", "l2"), ("p1", "s1")])
        self.assertEqual(doc.read("i3")["html"], "<li>Hold</li>")
        self.assertEqual(doc.read("i2")["index"], 2)
        self.assertEqual(doc.read("l1")["items"], 2)
        self.assertTrue(doc.read("l2")["ordered"])
        new = splice(source, "replace_text", "i1", old=" & final.", new=" & initial.")
        self.assertEqual(new, source.replace("final.", "initial."))
        changed = splice(source, "replace_list_item", "i2", html="<strong>Wait</strong>")
        self.assertEqual(changed, source.replace("Phase two", "<strong>Wait</strong>"))
        inserted = splice(source, "insert_list_item", "l1", index=2, text="x < y")
        self.assertEqual(inserted, source.replace("<li>Phase two", "<li>x &lt; y</li><li>Phase two"))
        self.assertEqual(splice(inserted, "delete_list_item", "i2"), source)
        swapped = splice(source, "replace_list", "l2", html="<ul><li>Heat</li></ul>")
        self.assertEqual(swapped, source.replace("<ol><li>Hold</li></ol>", "<ul><li>Heat</li></ul>"))

    def test_table_markup_and_attributes_are_not_flattened(self):
        block = HTMLDocument(TABLE).read("t1")
        self.assertEqual(block["cells"][1], ["sigma0", "6\n6"])
        self.assertEqual(block["cells_html"][1], ["sigma<sub>0</sub>", "6<br>6"])
        replacement = r'6<br><em>sigma<sub>2</sub></em> \(f_0\)'
        changed = splice(TABLE, "update_table_cell", "t1", row=2, column=2, html=replacement)
        self.assertEqual(changed, TABLE.replace("6<br>6", replacement))
        new = splice(TABLE, "add_table_row", "t1", values_html=["a<sup>2</sup>", "3<br/>3"])
        row = ('<tr style="color: red"><td class="symbol">a<sup>2</sup></td>'
               '<td style="width: 55%;">3<br/>3</td></tr>')
        self.assertEqual(new, TABLE.replace("</tbody>", row + "</tbody>"))
        middle = splice(new, "insert_table_row", "t1", index=3, values=["B < C", "7"])
        self.assertEqual(middle, new.replace(row, row.replace("a<sup>2</sup>", "B &lt; C")
                                             .replace("3<br/>3", "7") + row))
        self.assertEqual(splice(middle, "delete_table_row", "t1", index=3), new)
        self.assertEqual(splice(middle, "replace_table", "t1", html=TABLE), TABLE)

    def test_row_inherits_formatting_without_duplicating_ids_or_links(self):
        source = ("<table><tr id='r' class='row'><td id='c' style='color: red'>"
                  "<a href='/old'>old</a></td></tr></table>")
        new = splice(source, "add_table_row", "t1", values=["current"])
        self.assertEqual(new.count("id="), 2)
        self.assertEqual(new.count("/old"), 1)
        self.assertEqual(new.count("color: red"), 2)
        self.assertEqual(HTMLDocument(new).read("t1")["cells"], [["old"], ["current"]])

    def test_images_and_section_flags_with_and_without_caption(self):
        source = (r'<h1>Review</h1><p>Display \[x\], inline \(a\)</p>'
                  '<p>&nbsp;<a href="/info"><img src="pic" width="600" alt="A &amp; B" '
                  'style="width: 240px; height:auto"></a><br></p><p>After</p>')
        doc = HTMLDocument(source)
        section, formula, image, after = doc.outline()
        self.assertEqual(section["source_length"], len(source))
        self.assertTrue(all(section[k] for k in ("has_math", "has_image", "has_link")))
        self.assertTrue(formula["has_math"])
        self.assertEqual([image[k] for k in ("id", "type", "src", "alt", "width")],
                         ["p2", "image", "pic", "A & B", 240])
        self.assertEqual(after["id"], "p3")
        self.assertFalse(after["has_image"] or after["has_link"] or after["has_math"])
        figure = ('<figure><img src="new" width="45%"><figcaption>'
                  '<a href="/code">Script</a></figcaption></figure>')
        new = splice(source, "insert_block", "p2", position="after", html=figure)
        self.assertEqual(new, source.replace("<p>After", figure + "<p>After"))
        pic = HTMLDocument(new).read("g1")
        self.assertEqual((pic["type"], pic["width"], pic["html"]), ("image", "45%", figure))

    def test_rich_paragraph_and_whole_fragment_insertions(self):
        label = r'<strong>Loop</strong> <a href="/src">file</a> A<sub>0</sub> $a$'
        source = "<p>A</p>"
        new = splice(source, "insert_paragraph", "p1", position="before", html=label)
        self.assertEqual(new, "<p>" + label + "</p>" + source)
        self.assertEqual(splice(source, "insert_block", "end", position="after", html=TABLE + LIST),
                         source + TABLE + LIST)

    def test_section_movement_rotates_original_source(self):
        first = '<h2>A</h2><p>&amp; α</p>\r\n'
        second = ('<h2>B</h2><h3>Nested</h3>' + TABLE +
                  '<details class="mce-accordion"><summary>Config</summary><p><code>a</code></p></details>')
        last = '<h2>C</h2><p>Protected</p>'
        source = first + second + last
        self.assertEqual(splice(source, "move_block", "s2", target_block_id="s1", position="before"),
                         second + first + last)
        self.assertEqual(splice(source, "move_block", "s2", target_block_id="s5", position="after"),
                         first + last + second)
        self.assertEqual(splice(TABLE + first, "move_block", "t1", target_block_id="p1",
                                position="after"), first.rstrip() + TABLE + "\r\n")
        self.assertEqual(splice(first + TABLE, "move_block", "p1", target_block_id="t1",
                                position="after"), "<h2>A</h2>\r\n" + TABLE + "<p>&amp; α</p>")
        with self.assertRaises(ValueError):
            splice(source, "move_block", "s2", target_block_id="s4", position="before")

    def test_invalid_or_ambiguous_targets_are_refused(self):
        for operation, key, args in (
            ("insert_list_item", "l1", dict(index=0, text="oops")),
            ("replace_list_item", "i2", dict(text="x", html="y")),
            ("replace_list", "l1", dict(html="<ol><li>X</li></ol><p>Extra</p>")),
            ("add_table_row", "t1", dict(values_html=["<script>x</script>", "1"])),
            ("insert_table_row", "t1", dict(index=True, values=["x", "y"])),
            ("delete_table_row", "t1", dict(index=0)),
            ("replace_table", "t1", dict(html=LIST)),
            ("update_table_cell", "t1", dict(row=1, column=1, text="x", html="y")),
            ("insert_paragraph", "l1", dict(position="after", html="<p>nested</p>")),
            ("insert_block", "i2", dict(position="before", html=TABLE)),
        ):
            with self.subTest(operation=operation), self.assertRaises(ValueError):
                splice(LIST + TABLE, operation, key, **args)
        with self.assertRaisesRegex(ValueError, "block_not_found"):
            HTMLDocument(LIST).read("i9")
        with self.assertRaisesRegex(ValueError, "match_not_unique"):
            splice(LIST, "replace_text", "l1", old="Phase", new="Step")
        with self.assertRaisesRegex(ValueError, "match_spans_formatting"):
            splice(LIST, "replace_text", "i1", old="Phase one", new="Step 1")
