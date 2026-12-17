Experiments and resources
=========================

Create and manage your eLabFTW experiments and resources directly from Python. The Experiment and Resource classes let you work with familiar notebook features: titles, main text, steps, tags, custom fields, and attachments. Changes made through these objects are saved directly to eLabFTW and can be viewed in the web interface.

Create an experiment
--------------------

.. code-block:: python

   from elablink import Experiment

   experiment = Experiment(title="Laser calibration")
   experiment.main_text = "<p>Measure the laser power.</p>"
   experiment.add_step("Align the beam")
   experiment.add_comment("The signal is stable.")
   tags = list(experiment.available_tags)
   if tags:
       experiment.add_tag(tags[0])

``Experiment()`` also works and starts with the title ``Untitled experiment``. Give each new experiment a meaningful title if unique titles are enabled in the configuration file.

``main_text`` and its alias ``body`` replace the main text.
Tags must already exist on your server; ``experiment.available_tags`` lists the choices.


Edit properties and custom fields
---------------------------------

.. code-block:: python

   experiment.title = "Blue laser calibration"
   experiment.started_on = "2026-10-25"
   experiment.set_extra_fields({"Power (mW)": 2.5, "Operator": "Thibaut"})
   experiment.add_step("Check the power", checked=True)
   experiment.steps["Align the beam"].status = True

``started_on`` (also named ``date``) is the editable date, not the creation
timestamp. ``add_step()`` creates a step; assigning its ``status`` checks or
unchecks an existing step. Repeated step names can be accessed through ``steps_by_id``.
A checkbox update raises an error if the server does not confirm the requested state.

The corresponding readable properties include:

.. code-block:: python

   print(experiment.title)
   print(experiment.steps)
   print(experiment.comments)
   print(experiment.tags)
   print(experiment.metadata)

``experiment.refresh()`` reloads record properties changed in the browser.
Category and status choices are fetched when queried. Custom fields are part of ``metadata``;
``set_extra_fields()`` fetches current metadata before merging and preserves
existing field settings, such as units and dropdown choices.

Manage steps by ID
------------------

Both experiments and resources support these methods in eLabLink 1.1.
Use the numeric IDs from ``steps_by_id`` to distinguish repeated labels.
For example, on a new record with an empty list of steps, run the following
once with ``record`` set to your experiment or resource.

.. code-block:: python

   align = record.add_step("Align", checked=True)
   acquire = record.add_step("Acquire spectrum")
   edited = record.update_step(align.ID, text="Align laser")
   assert edited.status and edited.ID == align.ID
   record.update_step(acquire.ID, checked=True)
   ordered = record.reorder_steps([acquire.ID, align.ID])
   removed = record.delete_step(align.ID)
   print(removed.ID, removed.text)

An edit preserves the position and any omitted fields. A missing step
raises an error on update and returns ``None`` on deletion. Changing a
checkbox uses eLabFTW's completion action, which clears that step's
deadline and reminder. To reorder, supply every current ID exactly once,
keeping each step in its original group. eLabFTW 6.1+ supports this
without deleting steps. Upgrade an older server to enable reordering.

To combine changes, keep the same request ID and operations until the
batch finishes. Continuing the example above, only ``acquire`` remains.

.. code-block:: python

   plan = [
       {"op": "create", "ref": "plot", "text": "Plot spectrum"},
       {"op": "update", "step_id": acquire.ID, "text": "Acquire reference"},
       {"op": "reorder", "step_ids": ["plot", acquire.ID]},
   ]
   result = record.bulk_update_steps(plan, request_id="spectrum-run-42")
   print(result["status"], result["results"])

Use ``{"op": "delete", "step_id": ...}`` to remove a step. Each update
requires ``text``, ``checked`` or both. An optional unique ``ref`` names a
new step for subsequent ordering in the same batch. Edits reject a pipe
character because eLabFTW strips it. Validation runs before any writes.

The API processes writes separately. A failure stops the batch and reports
the outcome of each operation, including skipped ones. Retry on the same
computer under the same user and API key. Keep the local receipts in
``~/.elablink/step-requests/`` for as long as a request may be retried.
These contain IDs, progress and a digest. A completed retry returns the
original receipt. If a creation has an ``uncertain`` result, refresh the
record and inspect its steps before planning any remaining work. eLabLink
will not repeat a creation whose server ID could not be confirmed.

Create a resource
-----------------

A resource can represent a sample, instrument or other inventory entry.
It has the same notes, steps, comments, tags, custom-field and file helpers:

.. code-block:: python

   from elablink import Resource

   laser = Resource(title="Blue laser")
   laser.main_text = "<p>Laser on the optics table.</p>"
   laser.set_extra_fields({"Wavelength (nm)": 405, "Location": "Table 2"})
   tags = list(laser.available_tags)
   if tags:
       laser.add_tag(tags[0])
   experiment.link_resource(laser.ID)

Resource categories and statuses are optional; ``laser.categories`` and
``laser.statuses`` are empty when disabled.
Existing links are not added twice.
``laser.link_experiment(experiment.ID)`` links in the other direction if needed.

Load a record instead of creating another
-----------------------------------------

``Client`` provides loading, templates and the available category/status names:

.. code-block:: python

   from elablink import Client

   client = Client()
   experiment = client.load_experiment(ID=123)
   laser = client.load_resource(ID=456)

Use your real record IDs. You can also load by exact ``title="..."``. The client
offers ``create_experiment(...)`` and ``create_resource(...)`` if you want to
reuse one configured connection for several records.
If several records share a title, eLabLink lists their IDs and asks you to load
one explicitly with ``ID=...``.

.. code-block:: python

   print(client.category_dict)
   print(client.status_dict)
   print(client.resource_category_dict)
   print(client.resource_status_dict)

   # Choose names that actually exist on your server:
   # experiment.category = "Measurement"
   # experiment.status = "Finished"

Category and status setters accept an existing name or
integer ID. To use an existing experiment template:

.. code-block:: python

   experiment = client.create_experiment_from_template(
       "Another calibration", template_name="Your template name"
   )

There is no resource-template helper.

Transfer ownership
------------------

Use an existing eLabFTW user ID to transfer an experiment or resource:

.. code-block:: python

   experiment.transfer_ownership(user_id=9)
   print(experiment.owner_id)

The destination defaults to the client's current team. Pass ``team_id=...``
explicitly for another destination team. The server checks membership and
your permission to transfer. A person's name without an account cannot be
used as the owner. An archived account remains an account; eligibility is
checked by the server.

You can also choose the owner when creating an experiment, including from
a template:

.. code-block:: python

   experiment = client.create_experiment("Calibration", owner_id=9)
   experiment = client.create_experiment_from_template(
       "Calibration", "Your template name", owner_id=9
   )

``owner_id`` and ``team_id`` are optional keyword-only arguments. Creation
sets the title and category first, then transfers ownership. To add text,
attachments or other content before handing over, create the experiment
without ``owner_id``, populate it, and call ``transfer_ownership()`` last.
Transferring may remove your read or write access.

Ownership is checked by reading back the record. If the transfer request
succeeds but read access is lost or the returned owner/team differs,
``OwnershipTransferError`` reports the record ID. Creation also raises this
error if its final transfer fails; the experiment has already been created
and is not deleted or automatically recreated. Inspect ``error.entity_id``
and its current owner before retrying. Direct transfer requests rejected by
the server propagate the API exception. There are no automatic retries.

Explore linked records
----------------------

Since v1.0.0rc1, ``link_graph()`` reads native eLabFTW links in both directions
for an experiment or resource. This example prints the links around one record.

.. code-block:: python

   experiment = client.load_experiment(ID=123)
   graph = experiment.link_graph()
   for source, target in sorted(graph.edges):
       print(source, graph.nodes[source], "→", target, graph.nodes[target])

Each key combines the eLabFTW type (``"experiments"`` or ``"items"``) and
the record ID. The default depth of one reads only the selected record.
Use ``depth=2`` to also read its immediate neighbours. The graph contains
the links visible to your account, including links between two records of
the same type. A URL pasted into the main text is ordinary text for this
purpose.

With the optional desktop browser installed, ``experiment.browse_relationships()``
opens the interactive diagram in a separate window. Resources have the same
two methods. See :doc:`attachment_browser`.

Attach a file
-------------

.. code-block:: python

   experiment.upload_file("measurement.csv")
   print(experiment.list_files())

   attachment = experiment.get_file("measurement.csv")
   if attachment is not None:
       experiment.download_file(attachment["id"], "downloads/measurement.csv")

By default, upload replaces an attachment with the same filename. Unchanged
contents can be skipped when the server provides a compatible hash. See
:doc:`background_uploads` for the replacement limitations.

For an image in the main text:

.. code-block:: python

   image = experiment.upload_inline_image("plot.png", alt="Measured signal")
   experiment.main_text = experiment.main_text + image

The image upload returns HTML; you choose where to insert it. It does not
replace the main text automatically.

Runnable example
----------------

``examples/experiments_and_resources.py`` combines the basic operations above.
It selects existing categories, statuses and tags when available. Run it from
the project root:

.. code-block:: console

   python examples/experiments_and_resources.py

Read the example before running or importing it: it creates real records.
Each run uses a timestamped experiment title. There are no command-line arguments.

.. literalinclude:: ../examples/experiments_and_resources.py
   :language: python
