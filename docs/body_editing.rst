Edit part of the main text
==========================

Since version 1.3, eLabLink can read and change individual
sections, paragraphs and tables on both experiments and resources. These methods
are available on the Python record object. The Attachment Browser is unchanged.

See :doc:`body_workflows` for rich content,
compact reads, batches and concurrent edits.

For a lab logbook, use **HTML with LaTeX equations**. This gives you native
headings, collapsible sections, inline images and editable tables. In eLabFTW,
use ``$f_0$`` for an inline expression or ``$$Q = \frac{f_0}{\Delta f}$$`` for a
display equation. Use Python raw strings for backslashes. eLabFTW renders the
formulas through MathJax. See the
`eLabFTW equation guide <https://doc.elabftw.net/docs/usage/user-guide/experiments/#using-latex>`_.

Read the outline and select a block
-----------------------------------

.. code-block:: python

   from elablink import Client

   client = Client()
   record = client.load_experiment(ID=301)  # or client.load_resource(ID=...)
   outline = record.body_outline()
   print(outline["format"])
   for block in outline["blocks"]:
       print(block["id"], block["parent"], block["type"], block["text"])

The ordered outline contains section IDs such as ``s1``, paragraphs such as
``p1`` and tables such as ``t1``. For a repeated heading, use its parent and
position to select the right occurrence. Check ``level`` and ``accordion`` on
sections. The IDs are local to this version of this record. Read a fresh
outline after saving, or use the ID mapping returned in version 1.4.
Only the selected block needs to be shown to an assistant.

.. code-block:: python

   version = outline["version"]
   section = record.get_body_block("s1", expected_version=version)
   print(section[outline["format"]])  # heading and all descendants

Preview a precise edit
----------------------

The following examples are independent. Substitute IDs from your own outline.
They use ``preview=True`` to avoid writing. The default is to **save immediately**.

.. code-block:: python

   change = dict(block_id="p1", old="45 s", new="50 s", expected_version=version)
   plan = record.replace_text(**change, preview=True)
   print(plan["before"], plan["after"])
   # After checking the preview, run the following line to save.
   # saved = record.replace_text(**change)

``replace_text`` requires an exact, unique match inside one text run. It
preserves the surrounding formatting, including links, images and attributes.
If the selection crosses a formatting boundary, narrow the selection. For a
change to the whole paragraph use ``replace_paragraph`` and include all inline
markup you want to keep. In HTML, pass the **inner HTML** without the outer
``<p>``. Plain text arguments are escaped automatically.

.. code-block:: python

   record.replace_paragraph("p1", html=r"Resonance at <strong>$f_0$</strong>.",
                            expected_version=version, preview=True)
   record.insert_paragraph("p1", "Repeat after cooling.", position="after",
                           expected_version=version, preview=True)

Headings and accordions
-----------------------

A heading starts a section up to the next heading of equal or higher rank
in the same container. An HTML ``details`` element with a ``summary`` is a
self-contained section. Renaming a title keeps its level and contents.
Replacing a section keeps its title and replaces the introduction before
the first subsection or accordion. Set ``include_subsections=True`` to
replace all contents while preserving the heading or accordion wrapper.

.. code-block:: python

   record.rename_heading("s1", "Etching", expected_version=version, preview=True)
   record.replace_section("s1", html="<p>Mask B, 50 s.</p>",
                          expected_version=version, preview=True)
   record.insert_section("end", title="Resonance fit", level=2, accordion=True,
                         html=r"<p>$$Q = \frac{f_0}{\Delta f}$$</p>",
                         expected_version=version, preview=True)

Use ``accordion=False`` for an ordinary heading. Replace ``"end"`` with an
existing block ID and set ``position="before"`` or ``"after"`` to place a
new section. The following heading levels determine the resulting hierarchy.
A paragraph inserted just before the next heading belongs to the preceding
section. Inspect the new outline before another edit.

``record.delete_body_block("s1", expected_version=version, preview=True)``
previews removal of the **whole section**, including its heading and descendants.
Use a paragraph or table ID to remove just that block. Removing a reference in
the body leaves the uploaded file on the server.

Edit a table
------------

Read the table before choosing coordinates. Count rows and columns **from 1**
in stored order, including header rows. A sorted display can show another order.

.. code-block:: python

   table = record.get_body_block("t1", expected_version=version)
   print(table["cells"])  # e.g. [["Sample", "Status"], ["A", "Active"]]
   record.update_table_cell("t1", row=2, column=2, text="Complete",
                            expected_version=version, preview=True)
   record.add_table_row("t1", ["B", "Ready"], expected_version=version, preview=True)

Use rectangular tables without merged cells or nested tables. For plain rows,
supply one string per column. For a phrase within a complex cell, use a unique
text replacement. Version 1.4 adds explicit HTML cells and rows.

Markdown records
----------------

The editor reads the stored format and never switches it. For existing Markdown
records, pass ``markdown=`` in place of ``html=`` when supplying a fragment.
For example, use ``record.replace_section("s1", markdown="Mask **B**",
expected_version=version, preview=True)``. The Markdown parser supports
top-level headings starting with ``#``, paragraphs and simple pipe tables.
It does not offer accordion insertion or individual edits inside lists,
quotes, raw HTML and code fences. Replacing a whole section still replaces
all content in the selected span, including code. In eLabFTW 6.1.2 the
`editor switch <https://github.com/elabftw/elabftw/blob/6.1.2/src/templates/edit.html#L67-L80>`_
requires empty main text. Leave populated pages in their original format.

What is saved
-------------

* Each preview returns ``before``, ``after``, ``changed`` and ``applied``.
  If ``truncated`` is true the excerpts are abbreviated. Inspect the original
  block and the full replacement before saving. A preview or an unchanged
  proposal sends no write.
* eLabFTW stores the body as a single field. eLabLink edits the selected source
  range locally and sends only the resulting ``body`` field for block edits.
  Supplying an optional reason in version 1.4 requests a separate comment.
* A fresh read before saving rejects a changed version. This is not an atomic
  lock. Avoid concurrent edits in the web editor. eLabLink reads back the result
  and reports unexpected changes, including server filtering. If a timeout or
  verification error occurs, inspect the saved body before retrying.
