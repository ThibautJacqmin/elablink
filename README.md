# eLabLink

<img src="docs/_static/elablink-logo.png" alt="An open physics laboratory notebook, an atom and a laser beam" width="180">

Work with your eLabFTW notebook from Python.

## Choose your installation

eLabLink **v1.0.0rc2** offers two installation choices. The [stable Python wrapper v0.2.0](https://github.com/ThibautJacqmin/elablink/releases/tag/v0.2.0) is also available.

1. **Python wrapper only.** To try the release candidate in scripts or notebooks, run this in your Python 3.10+ project environment on Windows, macOS or Linux.

   ```console
   python -m pip install "https://github.com/ThibautJacqmin/elablink/releases/download/v1.0.0rc2/elablink-1.0.0rc2-py3-none-any.whl"
   ```

   [Configure the Python wrapper](docs/installation.rst)

2. **Python wrapper + experimental Attachment Browser.** Choose this to search eLabFTW records and manage attachments in a desktop window. One setup installs both in a dedicated Python environment. On Windows x64, extract the ZIP and double-click `Install-eLabLink-Attachment-Browser.cmd`. On macOS or Linux, use the wheel and the platform instructions. [Windows setup ZIP](https://github.com/ThibautJacqmin/elablink/releases/download/v1.0.0rc2/eLabLink-Attachment-Browser-Setup-1.0.0rc2-Windows-x64.zip) · [Browser setup for all platforms](docs/attachment_browser.rst)

## Using the Python wrapper

eLabLink turns familiar eLabFTW concepts into Python objects: an `Experiment`
for an experiment, a `Resource` for a sample or instrument, and properties and
methods for notes, steps, tags, files and links. It is a practical interface to
these parts of eLabFTW, not a replacement for every feature of its GUI.

```python
from elablink import Experiment, Resource

experiment = Experiment(title="Laser calibration")
experiment.main_text = "<p>Measure the laser power.</p>"
experiment.add_step("Align the beam")
experiment.add_comment("The signal is stable.")

laser = Resource(title="Blue laser")
laser.set_extra_fields({"Wavelength (nm)": 405})
experiment.link_resource(laser.ID)
```

These calls modify your server immediately. First install the project and
configure your connection once in the project root:
[installation](docs/installation.rst).
The [experiment and resource guide](docs/experiments_and_resources.rst) explains
loading existing records, editing properties and attaching files.

## Acquisition and analysis with Labmate

[Labmate](https://kyrylo-gr.github.io/labmate/) separates data acquisition from
analysis and keeps the saved data and code together. eLabLink adds a second
copy in eLabFTW: local saves happen first, then network uploads run in the
background, so a slow server does not hold up the next acquisition cell.
Labmate stores the acquisition/analysis cell code or script source with the
data in HDF5. Measurements stored on eLabFTW can later be downloaded and reopened
for analysis, without changing Labmate.

[h5viewer](https://github.com/kyrylo-gr/h5viewer) is an optional application for
browsing these local HDF5 files and rerunning saved analyses.

```python
from elablink import AcquisitionAnalysisManager

aqm = AcquisitionAnalysisManager("data")
```

Use Labmate's usual acquisition and analysis calls. To reanalyse a measurement
from eLabFTW instead, select its experiment ID and exact HDF5 attachment filename:

```python
aqm.analysis_cell(experiment_id=123, filename="run.h5")
```

eLabLink reuses the local file already associated with that server, experiment
and attachment, or downloads it if no associated file exists. Local changes take
precedence: an existing working copy is not overwritten by a newer server copy.
When a download is needed, it must finish before analysis. Subsequent
`save_fig()` calls queue the updated HDF5 file and figure for that same experiment.

Use `aqm.close()` to finish
pending uploads; closing does not save unsaved analysis changes. After a save or
a remote analysis open, `aqm.experiment.add_step("Measurement complete")`
also queues a note without waiting for the network. No configuration paths are
needed in measurement code. See the
[notebook guide](docs/notebooks.rst), [script guide](docs/scripts.rst) and
[upload behaviour](docs/background_uploads.rst).

## Three examples

- [Experiments and resources](examples/experiments_and_resources.py): create
  records, edit their properties and link them.
- [Labmate notebook](examples/labmate_notebook.ipynb): acquire a sinusoid and
  save its plot in Jupyter or VS Code.
- [Labmate script](examples/labmate_acquisition.py): the same workflow in Python,
  including access to the eLabFTW experiment.

## Development and documentation

For an editable development install from this checkout:

```console
python -m pip install --use-pep517 -e .
```

Python 3.10 or newer is required. Labmate is optional for the direct eLabFTW
interface; the acquisition guides explain its installation. In a notebook,
use `%pip` in the kernel's environment and restart the kernel after installing.

The [documentation](https://elablink.readthedocs.io) is hosted on Read the Docs. Build it locally with
Python 3.12:

```console
python -m pip install --use-pep517 -e . -r docs/requirements.txt
python -m sphinx -W --keep-going -b html docs docs/_build/html
```

Open `docs/_build/html/index.html`. Building the documentation does not run the
examples or contact a server.

See the [release notes](CHANGELOG.rst) for compatibility and known limitations.

## Experimental desktop attachment browser

The optional browser in **1.0.0rc2** lets you search experiments and resources
and manage their attached files from a desktop window. Click a record in the
search results to see its incoming and outgoing links. Click an attachment to
preview it, then click the record again to return to the diagram.
[Attachment browser setup and usage](docs/attachment_browser.rst)

## Author and acknowledgements

eLabLink is written and maintained by **Thibaut Jacqmin**. See
[authorship](AUTHORS.rst), [credits](docs/about.rst), [citation](CITATION.cff)
and the [MIT licence](LICENSE).

eLabFTW, elabapi-python, Labmate and h5viewer are independent projects with
their own authors and licences. eLabLink is not an official product of those projects.
