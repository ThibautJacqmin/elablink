# eLabLink

<img src="docs/_static/elablink-logo.png" align="right" width="88" alt="eLabLink logo">

Use Python to work with eLabFTW experiments and resources, or browse their attachments and links in a desktop window.

## Choose your installation

The Python wrapper and the Attachment Browser are both stable in **eLabLink 1.4.0**. Both installation options require Python 3.10 or newer.

1. **Python wrapper only** — for scripts, Spyder, or Jupyter. Run this in the Python environment you use for your work, then configure your eLabFTW server address and API key. [Download the Python wheel](https://github.com/ThibautJacqmin/elablink/releases/download/v1.4.0/elablink-1.4.0-py3-none-any.whl) · [Connection guide](https://github.com/ThibautJacqmin/elablink/blob/v1.4.0/docs/installation.rst#create-your-configuration)

   ```console
   python -m pip install "https://github.com/ThibautJacqmin/elablink/releases/download/v1.4.0/elablink-1.4.0-py3-none-any.whl"
   ```

2. **Python wrapper + Attachment Browser** — for searching records, following links, and previewing files in a desktop window. Browser setup installs both in its own Python environment.

   - On **Windows x64**, download and extract the setup ZIP, then double-click `Install-eLabLink-Attachment-Browser.cmd`. Setup uses 64-bit Python and can reuse your eLabFTW configuration or prompt for your server address and API key. [Download the Windows setup ZIP](https://github.com/ThibautJacqmin/elablink/releases/download/v1.4.0/eLabLink-Attachment-Browser-Setup-1.4.0-Windows-x64.zip)
   - On **macOS or Linux**, extract the setup archive and run the included installer. It reuses or creates your configuration and adds the browser to Finder or your Linux applications menu. [Download the macOS/Linux setup archive](https://github.com/ThibautJacqmin/elablink/releases/download/v1.4.0/eLabLink-Attachment-Browser-Setup-1.4.0-macOS-Linux.tar.gz) · [Setup guide](https://github.com/ThibautJacqmin/elablink/blob/v1.4.0/docs/attachment_browser.rst#macos-and-linux-guided-setup)

## Try it in Python

After connecting, try this with the ID of an experiment you can read. It prints the title and attachment filenames.

```python
from elablink import Client

experiment = Client().load_experiment(ID=301)
print(experiment.title)
for attachment in experiment.list_files():
    print(attachment["real_name"])
```

You can also [preview and edit a heading, accordion, paragraph or table](docs/body_editing.rst) on an experiment or resource. Start with `experiment.body_outline()` to see the available sections.

The [guide to large records](docs/body_workflows.rst) covers rich lists and tables, figures, batch edits and revision comparisons.

## In the Attachment Browser

Search for an experiment or resource on the left, or filter by category, status, and tags. Click a result to see its files in the middle and its linked records on the right. Click a file to preview it, or double-click a linked record to browse its attachments. [Illustrated browser guide](https://github.com/ThibautJacqmin/elablink/blob/v1.4.0/docs/attachment_browser.rst)

![The fictional Optical resonance scan experiment with links to Detector response, Optical resonator, and Photodetector](docs/_static/attachment-browser.png)

<details>
<summary>Preview the simulated Lorentzian resonance as an SVG</summary>

![Selecting resonance-scan.svg displays an optical setup and a simulated Lorentzian peak versus laser frequency detuning](docs/_static/attachment-browser-svg.png)

</details>

[Supported preview formats](https://github.com/ThibautJacqmin/elablink/blob/v1.4.0/docs/attachment_browser.rst#preview-and-open)

[Full documentation](https://elablink.readthedocs.io) · [Examples](examples) · [Labmate acquisition guide](docs/notebooks.rst) · [Release notes](https://github.com/ThibautJacqmin/elablink/blob/v1.4.0/CHANGELOG.rst)

Maintained by Thibaut Jacqmin. [Credits](docs/about.rst) · [Citation](CITATION.cff) · [MIT licence](LICENSE)
