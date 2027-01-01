Working on large records
========================

.. versionadded:: 1.4

These examples use **eLabLink 1.4**. They work with an experiment
or resource loaded as ``record`` in :doc:`body_editing`. Examples preview
edits. Substitute IDs from the current record before saving.

Start small
-----------

.. code-block:: python

   state = record.get_record_state()
   v = state["version"]
   print(state["modified_at"], state["body_length"], state["attachment_count"])
   hits = record.find_in_record_body("cooldown", expected_version=v)
   outline = record.body_outline(section_id="s2", text_chars=60, limit=30,
                                 expected_version=v)
   table = record.get_body_block("t1", fields=["cells_html"], expected_version=v)
   print(table["cells_html"])

Use ``types=["section"]`` for headings and accordions, or select ``paragraph``,
``table``, ``list``, ``list_item`` and ``image``. Depth zero selects the root
of the requested subtree. A row includes ``source_length`` in characters and
``has_math``, ``has_image`` and ``has_link`` hints. Search returns one short
match per block, ignoring case. Use ``regex=True`` for a pattern of up to
512 characters. Regex execution is limited to two seconds.

Python returns the full outline and block by default. To bound reads, pass
``limit`` and continue with ``offset=result["next_offset"]`` until that
value is ``None``. Reuse the same version on every page. For large blocks,
request one field. Offsets count characters for ``html``, ``markdown`` and
``text``, and rows for ``cells`` and ``cells_html``. A single oversized
row can be read in chunks via ``fields=["html"]``. Check ``omitted_fields``
if a mixed projection was too large. A compact response still involves
fetching the source from eLabFTW.

Rich HTML and attachments
-------------------------

.. code-block:: python

   record.insert_list_item("l1", 2, html="<b>Check</b> alignment",
                           expected_version=v, preview=True)
   record.update_table_cell("t1", 2, 1, html="6<br>σ<sub>0</sub>",
                            expected_version=v, preview=True)
   record.insert_table_row("t1", 3, values_html=["B", "6<br>7"],
                           expected_version=v, preview=True)
   record.insert_paragraph("p1", html=r"<b>Fit</b> \(f_0\) at 10 mK",
                           expected_version=v, preview=True)
   record.insert_image("p1", 31, width=320, alt="Fit",
                       caption_html='<a href="{{upload:42}}">Fit script</a>',
                       expected_version=v, preview=True)
   record.move_block("s3", "s1", position="before", expected_version=v, preview=True)

Indices start at one. Use ``replace_list`` with a complete ``ul`` or ``ol``,
``replace_list_item`` with a label, and ``delete_list_item`` to remove the item
and its nested content. ``replace_text`` changes only a unique text run.
HTML cells take inner markup. New rows inherit styling from a neighbouring row,
excluding IDs and event handlers. For merged or nested grids, use
``replace_table`` with a complete table. ``insert_block`` inserts an HTML
fragment at a block boundary. Moving a section includes its descendants.
The original editor format is preserved. See the Markdown limits in
:doc:`body_editing`.

Use ``{{upload:42}}`` inside HTML for an active upload on this record.
The client resolves the token before saving. ``check_record_links()`` inspects
HTML image and anchor URLs locally. It reports missing files, duplicate names
and unreferenced uploads. Unreferenced files may still be useful. No file
is deleted. External sites and literal URLs in text are left alone.

One version, one save
----------------------

.. code-block:: python

   edits = [
       {"operation": "insert_record_paragraph", "block_id": "p1",
        "position": "before", "text": "Repeat after cooling."},
       {"operation": "replace_record_text", "block_id": "p1",
        "old": "45 s", "new": "50 s"},
       {"operation": "update_table_cell", "table_id": "t1",
        "row": 2, "column": 1, "html": "σ<sub>0</sub>"},
   ]
   plan = record.apply_record_edits(edits, expected_version=v, preview=True)
   print(plan["changes"])
   # After checking, save the same edits and version.
   # saved = record.apply_record_edits(edits, expected_version=v, reason="Repeat run")

Use the operation names shown above or the corresponding body editing tool
names. Each operation takes its usual block and content arguments. Pass
the version, preview and optional reason once for the batch. All 1–50 edits
are planned in memory. Selectors refer to the **original outline**, even
after an insertion. Table coordinates and list indices refer to the evolving
content. A removed selector or invalid operation aborts the plan before any
write. Use a whole-body replacement or append separately.

After a save, use ``version`` and ``modified_at`` from the result.
``renumbered`` maps old selectors to new ones. Removed IDs refer to the
old outline. Added and changed IDs refer to the new one. Refresh the outline
if ``refresh_outline`` is set, after a whole-body change or when the version
has changed unexpectedly. ``truncated`` marks abbreviated output.
A preview sends no update and returns the original version.

Two writers and history
-----------------------

.. code-block:: python

   current = record.get_record_state()["version"]
   if v != current:
       delta = record.diff_record_body(from_version=v, expected_version=current)
       print(delta["changes"])
   history = record.list_record_revisions()
   # Review the source and current version before restoring only the main text.
   # plan = record.restore_record_revision(revision=31, expected_version=current,
   #                                       preview=True)

Use ``revision=`` with a server revision ID or ``from_version=`` with a
locally observed body version. Python keeps recent observations in memory
on the client. To retain them between sessions, set ``client.body_history_dir``
to a private directory before reading the record. The local database contains
compressed, **unencrypted** laboratory text. It keeps up to 12 versions per
record and 64 MiB of compressed bodies per server and credential. A preview
of a restoration requires the same source format as the current record.
A missing historical version cannot be reconstructed from a hash.

API limits and recovery
-----------------------

* eLabFTW stores the main text as a single field. Block IDs are local to
  one body version. A batch produces one body PATCH after a fresh version
  check. There is no atomic conditional write in this workflow. A writer
  can still intervene between that check and the PATCH. After
  ``version_mismatch``, compare, reselect and preview the revised change.
  Coordinate simultaneous edits where losing an update is unacceptable.
* Only the selected source ranges are spliced. The server may filter the
  resulting HTML. ``stored_exact`` compares the source byte for byte.
  ``stored_equals_sent`` also accepts equivalent HTML formatting.
  Inspect ``sanitiser_changes`` when ``sanitiser_changed_content`` appears.
  For instance, a server can replace image alt text, remove a CSS property
  or add link attributes. Include essential descriptions in visible captions.
  A warning after a write is not a rollback. Read back before retrying.
* The version covers the record, editor format and source. Attachment-only
  changes need a separate check. ``replace_attachment_and_links`` needs
  ``expected_version`` and accepts ``preview=True``. The server supplies
  the new upload ID only after replacement. If ``partial`` is true,
  inspect the files and repair references before attempting another upload.
  An edit reason also needs a separate comment after a verified save.
* Use ``expected_version`` with ``append_record_body`` and
  ``replace_record_body``. The legacy calls still accept its omission.
  Reuse one ``idempotency_key`` for the same append or comment retry.
  Receipts are local to the configured history directory, by default
  ``~/.elablink/body-history``. Other machines do not share these receipts.
  Inspect the server after an interrupted request before choosing a new key.
  Clearing receipts removes this protection.
