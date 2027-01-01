eLabLink release notes
=====================

1.4.0 (2027-01-01)
------------------

* Search and page through sections, nested lists, images and rich tables
  on experiments and resources. Read individual fields and raw HTML cells.
* Insert figures and attachment links by upload ID. Move complete subtrees,
  edit rich cells and rows, audit links and optionally repair references
  when replacing an attachment.
* Preview up to 50 operations against one outline, then save them with one
  body update. Results include selector changes and read-back verification.
* Inspect compact state, compare server revisions or observed versions,
  restore main text and guard retries of appends and comments. An optional
  edit reason is recorded as a separate comment.
* HTML outlines now classify image-only paragraphs as images. Refresh old
  selectors after upgrading. See the body workflows guide for API limits.

1.3.0 (2026-12-31)
------------------

* Preview and edit sections, headings, accordions, paragraphs and tables
  on experiments and resources. The editor checks the body version before
  saving and verifies the returned content.
* Preserve each record's original HTML or Markdown format. Markdown support
  uses markdown-it-py to locate headings, paragraphs and pipe tables.

1.2.0 (2026-12-24)
------------------

* List, create and rename team tags. Deleting a team tag requires its ID
  and current name. Use ``remove_tag()`` to detach a tag from one record or
  ``update_tags()`` to add and remove several tags. On eLabFTW 6.1.2, a
  record and a template can share the same numeric ID. eLabLink blocks
  removal when it cannot rule out removing the same tag elsewhere.
* Create categories and statuses for experiments and resources. Clear a
  record's category or status while keeping the team's shared choices.
  Resource category lookup now reads the team's category list. Python
  code using the low-level template API should use
  ``client.resource_templates.read_items_types()``.
* List unfinished steps across your own records or the team's readable
  records. Filter by experiment or resource and use the returned step IDs.
* Remove an outgoing link with ``unlink_experiment()`` or
  ``unlink_resource()``. Both records and any reverse link remain intact.

1.1.0 (2026-12-17)
------------------

* Edit, check, delete and reorder experiment and resource steps by server ID.
  Native reordering within groups requires eLabFTW 6.1 or later.
* Validate a whole step batch before writing and resume interrupted batches
  from a local receipt with the same request ID.

1.0.0 (2026-12-05)
------------------

* The stable Python wrapper supports experiments and resources, including
  their steps, metadata, attachments and native eLabFTW links. Use
  ``record.link_graph()`` to follow incoming and outgoing links from Python.
* The Attachment Browser is now stable. Its optional installation adds record search,
  attachment previews and a graphical view of linked records. Guided
  installers for Windows, macOS and Linux include the wrapper and browser.
* The version reported by ``elablink.__version__`` now matches the wheel.

1.0.0rc3 (release candidate)
----------------------------

* The new macOS and Linux installer sets up the Python wrapper and Attachment
  Browser together. It can reuse your eLabFTW configuration or create a
  private one, then adds a Finder app or Linux applications-menu entry.
* The release includes the Python wheel, Windows x64 setup ZIP, and
  macOS/Linux setup archive as direct downloads.

1.0.0rc2 (release candidate)
----------------------------

* Click an experiment or resource in the browser search results to see its
  relationship graph. Click an attachment to preview it, then click the
  same record again to return to the graph.

1.0.0rc1 (release candidate)
----------------------------

* Install the Python wrapper on its own or add the experimental desktop
  Attachment Browser. The same wheel supports both installations. The
  Windows x64 setup ZIP installs the wrapper and browser together.
* Select **Show record links** to see a record’s incoming and outgoing
  eLabFTW links. Expand a linked experiment or resource to explore its
  neighbours, or double-click it to open its attachments.
* Use ``record.link_graph(depth=1)`` in scripts to read visible links and
  ``record.browse_relationships()`` to open the diagram directly from Python
  or Spyder. Both methods work for experiments and resources.
* Apply the Windows directory-junction check to acquisition files and
  source metadata on Python versions before 3.12. The Windows installer
  also reliably selects its PowerShell modules when setting permissions on
  a new configuration file.

0.3.0a3 (prerelease)
--------------------

* A Windows x64 setup ZIP installs the Python wrapper and experimental
  Attachment Browser together in a dedicated environment, checks Qt and
  PDF support, and creates an **eLabLink Attachment Browser** desktop
  shortcut. It supports standard Python and Conda and can reuse the
  configuration from a previous browser shortcut.
* The installation guides open with two choices: the stable Python wrapper
  for scripts and notebooks, or the wrapper and experimental browser
  together. The macOS and Linux guide covers installation from the wheel
  and setting up a desktop launcher.

0.3.0a2 (prerelease)
--------------------

* Record search stays open on the left, including when the browser opens
  directly on an experiment or resource. Drag the divider to resize it.
* The **Clear cache** button shows the total size of local cached attachments
  and can clear downloads across all records. **Cached downloads…** still
  clears a single record. Both actions preserve attachments on eLabFTW and
  files saved to a working folder or with **Save as…**.

0.3.0a1 (prerelease)
--------------------

The optional desktop attachment browser is experimental and has received less
testing than the core eLabLink Python interface.

* Find experiments and resources using the server's categories, statuses and
  tags. Single-click a result to view its attachments.
* Preview, download, upload and manage files, or open the browser for an
  existing record with ``browse_files()``.
* Install the ``browser`` extra to enable the Qt desktop interface and PDF
  previews. See ``docs/attachment_browser.rst`` for Windows, macOS and Linux
  installation and shortcut instructions.

0.2.0 (2026-11-25)
------------------

* Transfer experiments and resources to an existing eLabFTW user and verify the
  new owner and team. Experiment creation, including creation from templates,
  accepts an optional owner. If a transfer fails after creation, its exception
  includes the created experiment ID.
* Report all matching record IDs when a title lookup is ambiguous.
* Fetch current metadata before updating extra fields and retain existing field
  settings, including units and choices. Verify checkbox updates against the
  server and report conflicting edits.
* Remember the original experiment for an H5 acquisition opened from another
  analysis project. New uploads write a portable association beside the H5 file.
  Older files can use the original data directory's index. A captured checkpoint
  can finish uploading when Labmate replaces the original local H5 file.
* Configure background file upload timeouts independently of other API requests.
  Protect acquisition snapshots against linked files and keep sensitive HTTP
  response details out of background error reports. On macOS, acquisitions can
  use the standard ``/tmp`` and ``/var`` directories while checks still reject
  linked acquisition files and directories.
* Stream attachment downloads to a temporary file and replace the destination
  only when the transfer completes.
* Accept both naming conventions for category and status APIs in supported
  elabapi-python 6 versions. Read the original metadata and team from the server
  when loading a record so SDK conversion preserves custom-field settings and
  ownership transfers can be verified.
* Require HTTPS unless the configuration explicitly enables plain HTTP with
  ``ALLOW_INSECURE_HTTP=true``. Certificate verification settings accept
  ``true`` or ``false``.

0.1.1
-----

* Fix compatibility with elabapi-python 6.x, including renamed API classes and
  the argument order used to update experiments and resources.
* Align API-key authentication with the generated client's Authorization settings.
* Require ``elabapi-python>=6.0.1,<7`` and add regression tests exercising the
  installed SDK's request handling.

0.1.0
-----

* Create and edit eLabFTW experiments and resources: notes, steps, comments,
  tags, custom fields, categories, statuses, links and attachments.
* Save Labmate acquisitions and figures locally, then upload data and code in
  the background. Explicit metadata reads fetch current server values.
* Reopen eLabFTW measurements for analysis, reuse existing local files and
  download missing copies. Later saves return to the original experiment.
* Replace changed attachments while archiving the previous version; skip
  unchanged contents when the server supplies a compatible hash.
* Include three examples for the direct interface, Python acquisition scripts
  and Jupyter notebooks. Resource categories and statuses are optional.
* Describe the optional h5viewer application for browsing local Labmate HDF5
  files and rerunning saved analyses.

Compatibility and limits
~~~~~~~~~~~~~~~~~~~~~~~~

Requires Python 3.10 or newer and Labmate 0.10.10 or newer for acquisition and
analysis. Live tests used
eLabFTW 6.0.9 and elabapi-python 5.1.0. Creation from an experiment template was
tested offline; no accessible template was available for the live test.

Call ``aqm.close()`` before stopping the kernel to finish pending work. Failed
upload snapshots are retained locally, but there is no automatic retry or
recovery after a process crash. Explicit remote reads wait for the server.
