"""Protect raw HTML outside the requested source range, including math and media."""

import unittest
from unittest.mock import Mock

from elablink import _body
from elablink._body_html import HTMLDocument, equivalent


def splice(source, operation, key, **params):
    start, end, value = HTMLDocument(source).edit(operation, key, **params)
    return source[:start] + value + source[end:]


class BodyStructureTests(unittest.TestCase):
    def test_summary_survives_nested_accordion_and_heading_edits(self):
        title = '<summary><h2 id="lock"><em>Protocol</em></h2></summary>'
        header = '<details class="mce-accordion" open>' + title
        nested = "<details><summary>Appendix</summary><p>A</p></details>"
        tail = "</details><h2>Next</h2><p>Unchanged</p>"
        source = header + "<p>Safety</p>" + nested + tail
        doc = HTMLDocument(source)
        self.assertEqual([x.get("accordion") for x in doc.outline() if x["type"] == "section"],
                         [True, True, False])
        self.assertEqual(doc.read("s2")["parent"], "s1")
        self.assertEqual(doc.read("s2")["html"], nested)
        renamed = splice(source, "rename_heading", "s1", text="A & B")
        self.assertEqual(renamed, source.replace("Protocol", "A &amp; B"))
        intro = splice(source, "replace_section", "s1", content="<p>B</p>", include_subsections=False)
        self.assertEqual(intro, header + "<p>B</p>" + nested + tail)
        full = splice(source, "replace_section", "s1", content="", include_subsections=True)
        self.assertEqual(full, header + tail)
        self.assertEqual(splice(source, "delete_body_block", "s1"), tail.removeprefix("</details>"))

    def test_new_section_contains_an_equation_without_converting_the_source(self):
        formula = r"<p>Inline $f_0$, display $$Q=\frac{f_0}{\Delta f}$$</p>"
        added = splice("", "insert_section", "end", title="Fit <1>", level=3, accordion=True,
                       position="after", content=formula)
        self.assertEqual(added, '<details class="mce-accordion"><summary><h3>Fit &lt;1&gt;</h3>'
                                '</summary>' + formula + '</details>')
        renamed = splice(added, "rename_heading", "s1", text="Fitted")
        self.assertEqual(renamed, added.replace("Fit &lt;1&gt;", "Fitted"))
        changed = splice(added, "replace_text", "p1", old=r"\Delta f", new=r"\delta f")
        self.assertEqual(changed, added.replace(r"\Delta f", r"\delta f"))

    def test_nested_container_stays_balanced_and_following_section_is_unchanged(self):
        source = "<h1>A</h1><p>Old</p><div><h2>B</h2><p>More</p></div><h1>C</h1>"
        self.assertEqual(splice(source, "replace_section", "s1", content="New",
                                include_subsections=False), source.replace("<p>Old</p>", "New"))
        self.assertEqual(HTMLDocument(source).read("s2")["html"], "<h2>B</h2><p>More</p>")

    def test_literal_matches_leave_entities_images_and_comments_alone(self):
        source = ('<p title="A &amp; B">\r\n&#x3b1;&nbsp; A &amp; B'
                  '<!-- A &amp; B --><img alt="A &amp; B" src="/file" /></p>')
        changed = splice(source, "replace_text", "p1", old="A & B", new="C < D")
        self.assertEqual(changed, source.replace(" A &amp; B<!--", " C &lt; D<!--"))
        for old in ("α", "A & B"):
            self.assertEqual(splice(source, "replace_text", "p1", old=old, new=old), source)
        with self.assertRaises(ValueError):
            splice("<p>aaa</p>", "replace_text", "p1", old="aa", new="b")

    def test_fail_closed_on_unbalanced_fragments_or_active_markup(self):
        for bad in ("</p><p>", "<p>extra</p>", "<em>open", '<img src="a" onload="bad()">'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                splice("<p>Original</p>", "replace_paragraph", "p1", content=bad)
        with self.assertRaises(ValueError):
            HTMLDocument("<details><p>Missing title</p></details>")
        with self.assertRaises(ValueError):
            HTMLDocument("<p>Missing close")

    def test_append_precedes_footer_and_does_not_copy_rich_markup(self):
        source = ("<table><thead><tr><th>A</th></tr></thead>"
                  "<tfoot><tr><td>Footer</td></tr></tfoot></table>")
        added = splice(source, "add_table_row", "t1", values=["<1>"])
        self.assertEqual(HTMLDocument(added).read("t1")["cells"], [["A"], ["<1>"], ["Footer"]])
        rich = '<table><tr><td><img src="curve.png"></td></tr></table>'
        with self.assertRaises(ValueError):
            splice(rich, "update_table_cell", "t1", row=1, column=1, text="x")

    def test_stale_version_between_planning_and_commit_does_not_patch(self):
        original = {"body": "<p>before</p>", "content_type": 1}
        record = Mock(entity_type="items", ID=8)
        record.refresh.side_effect = [original, original, {**original, "body": "<p>other</p>"}]
        version = _body.outline(record)["version"]
        with self.assertRaisesRegex(ValueError, "version"):
            _body.edit(record, "replace_text", "p1", version, False, old="before", new="after")
        record._sync.assert_not_called()

    def test_verification_tolerates_equivalent_html_only(self):
        markup = '<p class="a">A &#38; B<br /></p>'
        self.assertTrue(equivalent(markup, "<p class='a'>A &amp; B<br></p>"))
        self.assertFalse(equivalent(markup, markup.replace("B", "C")))
        self.assertFalse(equivalent(markup, markup.replace('class="a"', 'class="x"')))
