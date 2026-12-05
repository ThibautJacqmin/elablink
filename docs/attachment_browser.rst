Experimental attachment browser
===============================

The Attachment Browser is a desktop window for finding files in your
eLabFTW notebook. You can start with an experiment name, a sample, or an
instrument, see which files belong to it, and follow a link to the next
record. The browser is experimental in v1.0.0rc3.

What you can do in the browser
------------------------------

* **Find a record.** Search experiments and resources by name. Filter by
  your team's categories, statuses, and tags, then narrow the attachment
  list by filename. See `Search and open a record`_.
* **Explore relationships.** See incoming and outgoing links, expand a
  linked record to follow its neighbours, or double-click it to browse its
  files. See `Explore record links`_.
* **Preview attachments.** Inspect images and SVG figures, page through
  PDFs, search text or notebook cells, and browse the contents of ZIP
  archives. See `Preview and open`_ for every supported format.
* **Transfer files.** Upload files, download local copies, drag files in or
  out, or save several attachments together as a ZIP. See `Manage files`_.
* **Organize and share.** Rename, replace, or delete attachments when you
  have write access. Copy a link to a record or attachment to share with
  colleagues who can access it.
* **Manage local copies.** Keep files in a working folder or use the
  temporary cache. **Clear cache** shows the space in use and clears local
  cached downloads while preserving server attachments. See `Working folder and cache`_.

Two views of the same experiment
--------------------------------

Click **Optical resonance scan** in the left pane. Its seven attachments
appear in the middle. On the right, each arrow points from the experiment
to a record it references.

.. figure:: _static/attachment-browser.png
   :target: _static/attachment-browser.png
   :alt: Optical resonance scan is selected on the left. The attachment list includes an HDF5 acquisition, a Python script, a notebook, and an SVG. Three linked records appear on the right.

   The fictional scan links to the **Detector response** experiment and the
   **Optical resonator** and **Photodetector** resources. Double-click the
   photodetector card to browse the files attached to that instrument.

The files in the middle pane cover several stages of the analysis.
Select **fit-resonance.py** to read the fitting script, or **scan-analysis.ipynb**
to read the notebook cells. Selecting **resonance-raw.h5** offers **Open in
h5viewer** if you want to inspect the acquisition with the optional viewer.
Click **resonance-scan.svg** to preview the figure in the same window.
Click the experiment again to return to its link graph.

.. figure:: _static/attachment-browser-svg.png
   :target: _static/attachment-browser-svg.png
   :alt: The SVG preview shows the optical signal path and a simulated Lorentzian peak plotted against frequency detuning.

   The SVG shows the laser, resonator, and detector above a simulated
   Lorentzian transmission peak. The marked half-maximum points are 2 MHz
   apart. Use **Zoom area** to inspect the peak or **Fit** to see the whole figure.

The guided setup installs the **Python wrapper + Attachment Browser**
together. For the **Python wrapper only**, see :doc:`installation`.

.. contents:: On this page
   :depth: 1

Before installing
-----------------

* Start with a graphical desktop and Python 3.10 or newer. Browser setup
  installs the eLabLink core library, Qt and PDF preview support together
  in a dedicated environment. You can start on a computer that has never
  had eLabLink installed. The optional Labmate acquisition dependencies are
  a separate extra.
* Windows x64 users can use the setup ZIP described below. On macOS and Linux
  follow `macOS and Linux guided setup`_. For manual
  installation on any platform, download the `v1.0.0rc3 browser wheel
  <https://github.com/ThibautJacqmin/elablink/releases/download/v1.0.0rc3/elablink-1.0.0rc3-py3-none-any.whl>`_. Save it in your
  **Downloads** folder. Windows, macOS and Linux use the same eLabLink wheel.
  During installation pip downloads the matching Qt and PDF libraries for
  your operating system, Python version and processor.
* Sign in to your team's eLabFTW in a web browser. If your server requires
  the lab network or VPN, use that connection to access attachments. In your
  personal **Settings → API keys**, generate a key for this computer. A
  read-only key is sufficient for searching, previewing and downloading.
  Upload, rename, replace and delete require a write-enabled key and
  permission to edit the entry. See the `eLabFTW API key guide
  <https://doc.elabftw.net/docs/usage/api/>`_.

Your configuration file
-----------------------

The guided installers create this file for you or reuse one you already
have. For manual installation, save a plain-text file named
``elablink.conf`` with your own server address and personal API key.

.. code-block:: ini

   API_HOST_URL=https://eln.example.org/api/v2
   API_KEY=replace-with-your-own-key
   UNIQUE_EXPERIMENTS_TITLES=true
   VERIFY_SSL=true

If you reach eLabFTW under a subpath such as ``https://lab.example.org/eln/``,
use ``https://lab.example.org/eln/api/v2``. The software uses the API key's
current team for filter choices by default. You can add ``TEAM_ID=3`` if
your administrator has given you a specific team ID.

Keep this file in your personal account. The desktop launchers below store
only its **path**. On a shared computer, each person should create a
configuration and shortcut under their own login.

Windows double-click installer
------------------------------

1. Download the `Windows x64 setup ZIP
   <https://github.com/ThibautJacqmin/elablink/releases/download/v1.0.0rc3/eLabLink-Attachment-Browser-Setup-1.0.0rc3-Windows-x64.zip>`_.
   The installer needs internet access and 64-bit Python 3.10
   or newer for Windows x64. It also supports Anaconda and Miniconda.
2. In File Explorer, right-click the ZIP, choose **Extract All**, then
   double-click **Install-eLabLink-Attachment-Browser.cmd** in the extracted folder. Keep the
   helper files and wheel together. With a custom Conda installation, you
   can also run the same file from **Anaconda Prompt**.
3. Follow the prompts to use your existing configuration or enter your
   HTTPS server address and personal API key. Setup installs eLabLink and
   its Qt and PDF dependencies in a private environment and checks that Qt
   6.12.1 actually loads before creating the desktop shortcut.
4. Open **eLabLink Attachment Browser** using the shortcut reported by setup.
   For a later release, extract its ZIP and run its launcher. Setup
   checks the new installation before replacing a managed shortcut.
   Setup can reuse the configuration from an older **eLabLink Attachments**
   shortcut. The new shortcut is named **eLabLink Attachment Browser**.
   Previously installed environments are kept for recovery.

The installer is for the attachment browser. KLayout and the optional
H5viewer application are separate installations. Keep an existing browser
environment if you use its H5viewer integration.

Windows manual installation and first launch
--------------------------------------------

1. Open **PowerShell**. These steps use standard Python from python.org.
   A clean Windows installation was tested with 64-bit CPython 3.12.10.
   Run the following commands there. The version line
   should show Python 3.10 or newer. If ``py`` is unavailable, install Python
   from `python.org <https://www.python.org/downloads/>`_ or substitute
   another installed Python 3.10+ interpreter.

   .. code-block:: powershell

      py -3 --version
      $browserDir = Join-Path $HOME 'eLabLink Browser'
      py -3 -m venv "$browserDir\venv"
      Set-Location -LiteralPath "$HOME\Downloads"
      & "$browserDir\venv\Scripts\python.exe" -m pip install ".\elablink-1.0.0rc3-py3-none-any.whl[browser]" "PyQt6==6.12.1" "PyQt6-Qt6==6.12.1"

2. Run ``notepad "$browserDir\elablink.conf"``. Paste the configuration
   above, fill in your values and save. If **Save As** opens, choose
   **All files** and the filename ``elablink.conf``. In Explorer you can
   turn on **View → Show → File name extensions** to verify the name.

3. Run the browser once from the same PowerShell session.

   .. code-block:: powershell

      & "$browserDir\venv\Scripts\elablink-attachments.exe" --config-path "$browserDir\elablink.conf"

   The **Experiments** tab on the left should display your experiments.
   Choose **Resources** to browse resources. Close the window after this first check.

Windows desktop shortcut (.lnk)
-------------------------------

A Windows shortcut remembers which executable to start, its arguments and a
working directory. These paths belong to the computer where you installed the
browser.

1. In PowerShell, print the two values for **this computer**. The first
   output line is **Target**. The second is **Start in**.

   .. code-block:: powershell

      $browserDir = Join-Path $HOME 'eLabLink Browser'
      $launcher = Join-Path $browserDir 'venv\Scripts\elablink-attachments.exe'
      $config = Join-Path $browserDir 'elablink.conf'
      '"{0}" --config-path "{1}"' -f $launcher, $config
      $browserDir

2. Right-click a blank area of the desktop, choose **New → Shortcut**,
   paste **Target** into **Type the location of the item**, choose **Next**,
   name it **eLabLink Attachment Browser**, and choose **Finish**.
3. Right-click the new or copied shortcut and open **Properties → Shortcut**.
   Set **Target** and **Start in** from step 1. Keep the executable path and
   the config path individually quoted in **Target**. **Start in** contains
   just the folder. For example, a user named Alex would see:

   .. code-block:: text

      Target
      "C:\Users\Alex\eLabLink Browser\venv\Scripts\elablink-attachments.exe" --config-path "C:\Users\Alex\eLabLink Browser\elablink.conf"

      Start in
      C:\Users\Alex\eLabLink Browser

4. Choose **Apply → OK**. Double-click the shortcut and single-click a
   record to check that its files appear. To use another server, create a
   second configuration, copy this shortcut, rename it and change the
   path after ``--config-path`` in **Target**.

**Adapting an existing Anaconda shortcut.** If you used the virtual
environment above, replace the old shortcut's entire **Target** with the one
from step 1. If you use Anaconda's Qt libraries, install the
browser into an activated environment with a matching Conda Qt and PyQt6
installation. Use that environment's ``python -m pip`` to install the wheel
with the ``[browser]`` extra. Test
``elablink-attachments --config-path "C:\full\path\elablink.conf"`` in its
activated Anaconda Prompt. For an installation containing Anaconda's
``cwp.py`` wrapper, the following is **one Target line**:

.. code-block:: text

   "C:\Miniconda\pythonw.exe" -I "C:\Miniconda\cwp.py" --no-console "C:\Miniconda\envs\lab" "C:\Miniconda\envs\lab\Scripts\elablink-attachments.exe" --config-path "C:\Users\Alex\eLabLink Browser\elablink.conf"

Substitute the installed base ``pythonw.exe``, base ``cwp.py``, environment
folder, environment launcher and configuration. The wrapper prepares the
Conda environment before starting Qt. If your Conda installation does not
supply this wrapper, the standard Python installation above gives you a
shortcut that directly targets the launcher. `Windows Shell Links
<https://learn.microsoft.com/en-us/windows/win32/shell/links>`_ describes
the shortcut format.

macOS and Linux guided setup
----------------------------

1. Download the `macOS/Linux setup archive
   <https://github.com/ThibautJacqmin/elablink/releases/download/v1.0.0rc3/eLabLink-Attachment-Browser-Setup-1.0.0rc3-macOS-Linux.tar.gz>`_
   and extract the ``.tar.gz`` file.
2. Open the extracted **eLabLink-Attachment-Browser-Setup** folder.

   * **macOS** — double-click **Install-eLabLink-Attachment-Browser.command**
     in Finder to start setup in Terminal.
   * **Linux**, or **macOS** if you prefer Terminal — open a terminal in
     the extracted folder and run:

     .. code-block:: sh

        sh ./Install-eLabLink-Attachment-Browser.command

3. Follow the prompts to reuse an existing ``.conf`` or enter your eLabFTW
   server address and personal API key. Setup installs the Python wrapper and
   browser together in a private environment, verifies Qt and PDF support,
   and creates the launcher.

   * **macOS** — open **eLabLink Attachment Browser** from the **Applications**
     folder in your home directory (``~/Applications``). You can drag the
     app into the Dock.
   * **Linux** — search for **eLabLink Attachment Browser** in your
     applications menu.

Setup needs an internet connection and Python 3.10 or newer with ``venv``.
On Debian or Ubuntu the latter is available as ``python3-venv``. The
bundled setup pins Qt 6.12.1. Its binary wheels support macOS 14+ on
Intel and Apple Silicon, and Linux with glibc 2.34+ on x86-64 or 2.39+
on ARM64. See the `Qt runtime wheels
<https://pypi.org/project/PyQt6-Qt6/6.12.1/#files>`_ for the supported
platforms.

New settings are saved privately under ``~/eLabLink Browser``. The
launcher stores the configuration path. If you already have a
``~/eLabLink Browser/elablink.conf`` from the manual setup, the
installer offers to reuse it. To upgrade, extract the new archive and run
the same installer. It offers the configuration from your managed launcher
and verifies the environment before updating the launcher.

Search and open a record
------------------------

The search panel on the left stays open, including when you launch the
browser for a specific record. Drag the divider to adjust its width.
Choose **Experiments** or **Resources**, then search by text, category,
status or tag. Category and status choices belong to the
current tab. Selecting several tags requires every tag to match. Selecting
several categories or statuses accepts any selected value within that filter.
Single-click a result to show its files, or focus it and press **Enter**.

The panel reads categories, statuses and tags from eLabFTW and displays
the team's category and status colours. Switch tabs or click the panel's
refresh button to pick up team changes. The filename filter above the
attachment list applies to the open record.

From a project using this release candidate, you can open a known record in
a separate browser window.

.. code-block:: python

   from elablink import Experiment

   experiment = Experiment(ID=123)
   experiment.browse_files()

Resources support the same ``resource.browse_files()`` method. When using a
shortcut you can open an entry directly by appending two arguments to the
launcher command, for example ``--entity-type experiments --entity-id 123``.
Use ``--entity-type items`` for a resource.

Explore record links
--------------------

Click an experiment or resource in the search results to see its links in
the right-hand preview pane, even for records with no attachments. Click a
file to preview it. To return to the diagram, click the same record again
or use **Show record links** in the toolbar.

Each arrow points from the record that holds the link
to the record it references. A record linked in both directions appears
once with arrows in both directions.

Select a card, then click **Expand links** to load that record's neighbours.
The drop-down above the diagram also selects a record by name and ID.
Double-click a card or choose **Open attachments** to browse its files.
Drag the divider to give the diagram more room, or use **Fit** to see it all.

From Python or Spyder, call ``experiment.browse_relationships()`` or
``resource.browse_relationships()`` to open directly in this view. A
shortcut can also append ``--relationships`` to its record type and ID
arguments, for example ``--entity-type items --entity-id 42 --relationships``.

If installation or launch fails
-------------------------------

* **pip cannot find the wheel.** Check its exact filename and Downloads
  location. Use the wheel for this prerelease, including the ``[browser]``
  suffix in the pip command. If pip cannot find a compatible Qt wheel,
  check your Python version, operating system and CPU architecture.
* **A shortcut opens and disappears.** On macOS or Linux, rerun the guided
  setup from Terminal to see its environment checks and the launcher path.
  For a manual Windows installation, run
  ``& "$browserDir\venv\Scripts\python.exe" -m elablink._attachment_browser_qt --config-path "$browserDir\elablink.conf"``
  in PowerShell, with ``$browserDir`` set as above. Check both paths and
  ensure the configuration is a plain-text ``.conf`` file.
* **Windows reports “DLL load failed while importing QtCore”.** Check which
  Python created the environment. If it came from Conda, combining it with
  another Qt runtime can load incompatible DLLs. The Windows virtual
  environment instructions above use the Python Software Foundation
  distribution. Alternatively, use a matched Qt/PyQt6 installation in an
  activated Conda environment and its Conda-aware shortcut.
* **The window opens but entries do not load.** Verify that you can reach
  the server from this computer (including the VPN if applicable). Check
  the API URL, the user's key and the team. An empty result can also reflect
  the selected filters or the user's permissions. For a certificate error,
  confirm the hostname and your lab's certificate trust setup with your
  administrator.
* **Qt reports an xcb or display error on Linux.** Start the browser in a
  graphical desktop session. For a missing X11 runtime, install the packages
  identified in the error. For example, on a minimal Debian or Ubuntu X11
  desktop the following installs common Qt plugin dependencies:

  .. code-block:: sh

     sudo apt install libegl1 libgl1 libx11-xcb1 libxkbcommon-x11-0 \
       libxcb-cursor0 libxcb-icccm4 libxcb-keysyms1 libxcb-randr0 \
       libxcb-render0 libxcb-shape0 libxcb-shm0 libxcb-sync1 libxcb-xfixes0

  On other distributions use the equivalent runtime packages. See
  `Qt's X11 requirements <https://doc.qt.io/qt-6/linux-requirements.html>`_.

Manage files
------------

.. list-table::
   :header-rows: 1
   :widths: 25 75

   * - Feature
     - How to use it
   * - Preview
     - Select a file to see its contents in the right panel.
   * - Open
     - Double-click a file, or choose **Open**.
   * - Upload / download
     - Use **Upload** to send files or **Save as…** to save local copies.
   * - Drag and drop
     - Drag files between the browser and your computer, in either direction.
   * - Copy / paste
     - Select files and use **Ctrl+C** / **Ctrl+V** on Windows and Linux, or
       **Command+C** / **Command+V** on macOS.
   * - Rename
     - Right-click → **Rename**, or press **F2**.
   * - Delete
     - Right-click → **Delete**, or press **Suppr/Delete**, then confirm.
   * - Find / sort
     - Filter by filename; click a column header to sort, including by extension.
   * - ZIP archives
     - Browse and extract contents, or use **Save selected as ZIP…**.
   * - Share links
     - Copy attachment or experiment/resource links from the second toolbar row.
   * - Keyboard shortcuts
     - Press **F1** to show the shortcut guide in the right panel.

File shortcuts apply when the attachment list has focus. Multiple selection is
supported. Transfers run in the background. Keep the mouse pressed while an
uncached file downloads during a drag. Deletion removes server attachments
and keeps local copies. Replacing attachments also asks for confirmation.

Preview and open
----------------

Click a filename to preview it in the right pane. The browser supports
the following inline previews.

.. list-table::
   :header-rows: 1
   :widths: 44 56

   * - File extensions
     - What you see
   * - Images: ``.png``, ``.jpg``, ``.jpeg``, ``.bmp``, ``.gif``, ``.tif``, ``.tiff``, ``.webp``
     - A still image, using the image readers available in Qt. For an animated or multipage image, the preview shows the first frame.
   * - Vector graphics: ``.svg``
     - The rendered figure, with the same zoom and pan controls as an image.
   * - Documents: ``.pdf``
     - One rendered page at a time. Use the page buttons to move through the document.
   * - Text and code: ``.txt``, ``.md``, ``.py``, ``.yaml``, ``.yml``, ``.json``, ``.xml``
     - Searchable source text, including the original Markdown or code.
   * - Delimited data: ``.csv``, ``.tsv``
     - Searchable text with the original commas or tabs.
   * - Jupyter notebooks: ``.ipynb``
     - The source of Markdown, code, and raw cells in a format-4 notebook. The preview omits saved outputs and does not execute cells.
   * - Archives: ``.zip``
     - A tree of filenames and folders. **Extract to local folder…** saves the contents to your computer.

Automatic previews are limited to 20 MiB per attachment. Text previews show
up to 256 KiB and 2,000 lines, with up to 4,000 characters per line.
The notebook reader accepts files up to 8 MiB. Use **Ctrl+F** (macOS
**Command+F**) to search text. For a larger SVG or ZIP, choose **Open**
to render the figure or browse the archive.

For figures, drag a rectangle with **Zoom area**, use the **+/− buttons**, or
scroll the mouse wheel. **Pan** or the middle mouse button moves the image;
**Fit** resets the view and **Escape** cancels a zoom rectangle.

**Files that open in another application.** Select a lowercase ``.h5``
file to see the **Open in h5viewer** button. GDS layouts (``.gds``) open
in KLayout. Both viewers require a separate installation. **Open** uses
the associated desktop application for presentations such as ``.pptx``,
word-processing documents, and spreadsheets. For LaTeX source (``.tex``),
use **Save as…** and open the file in your editor. Upload a file again to
save local edits on eLabFTW.

Working folder and cache
------------------------

To keep downloaded files in a working folder:

.. code-block:: python

   experiment.browse_files(folder=r"D:\Lab\My experiment")

You can also choose **Working folder…** in the toolbar. Local edits are
preserved. **Refresh local copy from server…** asks before replacing a file.
Uploading local edits remains an explicit action.

For a default folder, add this to the root ``pyproject.toml``:

.. code-block:: toml

   [tool.elablink]
   config_path = "elablink.conf"
   browser_folder = "attachments"

Relative folders are resolved from that project file. Without a working folder,
the browser caches files locally. On Windows, the attachment cache is in
``%TEMP%\elablink-attachments``. On macOS it is in
``~/Library/Caches/elablink/attachments``, and on Linux it is in
``$XDG_CACHE_HOME/elablink/attachments`` (default ``~/.cache/elablink/attachments``).

The size below **Clear cache** in the upper-right corner is the total for all
experiments and resources in this browser cache. Click the button and confirm
to clear those local downloads. To clear only the selected record, use
**Cached downloads…** in the second toolbar row. Both actions preserve working
files, **Save as…** copies and attachments on eLabFTW.

H5 files downloaded from experiments also get a small ``run.h5.elablink.json``
file. Keep it beside the H5 file: the notebook manager uses it to save later
analyses back to the same experiment.

File uploads use a five-minute socket timeout to accommodate larger files.
After a timeout, refresh the list before retrying: the server may have received
the attachment. Uploads are not automatically retried by the browser.

The window opens on the computer running Python, including a local Jupyter
kernel. This browser is intended for ordinary attachments. Renaming Labmate
acquisition files does not update their associated local files.

Optional h5viewer
-----------------

Install the optional ``h5viewer`` in the same environment if you want its
specialized H5 view. Selecting an H5 attachment provides **Open in
h5viewer**. Use a version compatible with your installed Labmate for
reanalysis. See the `h5viewer project <https://github.com/kyrylo-gr/h5viewer>`_.
