Installation and configuration
==============================

Choose one of the two eLabLink v1.0.0 installations. Both require Python 3.10 or newer.

1. **Python wrapper only.** For scripts, Spyder, or notebooks, install the
   wrapper in your project environment with the command below.
   `Download the Python wheel (.whl) <https://github.com/ThibautJacqmin/elablink/releases/download/v1.0.0/elablink-1.0.0-py3-none-any.whl>`_.
2. **Python wrapper + Attachment Browser.** Choose the installer for your
   operating system. It installs both in a dedicated environment.
   See the :doc:`attachment_browser` guide for setup instructions.

   * `Download the Windows x64 installer (.zip) <https://github.com/ThibautJacqmin/elablink/releases/download/v1.0.0/eLabLink-Attachment-Browser-Setup-1.0.0-Windows-x64.zip>`_.
   * `Download the macOS and Linux installer (.tar.gz) <https://github.com/ThibautJacqmin/elablink/releases/download/v1.0.0/eLabLink-Attachment-Browser-Setup-1.0.0-macOS-Linux.tar.gz>`_.

Install the Python wrapper only
-------------------------------

Use the Python environment that runs your scripts or notebooks. On Windows,
macOS and Linux, this command installs core v1.0.0 and its API dependencies.

.. code-block:: console

   python -m pip install "https://github.com/ThibautJacqmin/elablink/releases/download/v1.0.0/elablink-1.0.0-py3-none-any.whl"

To check which version that environment uses:

.. code-block:: console

   python -c "from importlib.metadata import version; print(version('elablink'))"

For an editable development install, run this from the eLabLink project folder:

.. code-block:: console

   python -m pip install --use-pep517 -e .

``-e`` selects editable mode. Edits to the checkout take effect the next time Python loads the package.

Create your configuration
-------------------------

Download the `example configuration <https://github.com/ThibautJacqmin/elablink/blob/v1.0.0/elablink.conf.example>`_
(or copy it from your checkout) and save it as ``elablink.conf``.
Enter your server address and a personal API key from eLabFTW. A read-only
key is sufficient for reading records. Editing requires a write-enabled key.

.. code-block:: ini

   API_HOST_URL=https://your-elabftw-server.example/api/v2
   API_KEY=replace-with-your-api-key
   UNIQUE_EXPERIMENTS_TITLES=true
   VERIFY_SSL=true
   TEAM_ID=1

Use HTTPS. ``VERIFY_SSL`` accepts only ``true`` or ``false``. An HTTP server
requires an explicit ``ALLOW_INSECURE_HTTP=true`` setting.

With ``UNIQUE_EXPERIMENTS_TITLES=true``, creating another experiment with the same exact title raises ``DuplicateTitle``  

TEAM_ID is optional and selects the team used to retrieve categories, statuses and tags. If not set, eLabLink tries to identify the current team.

The configuration file location is declared in the root ``pyproject.toml``:

.. code-block:: toml

   [tool.elablink]
   config_path = "/path_of_conf_file/elablink.conf"

For advanced use outside this project, ``Client(config_path="...")`` and the acquisition manager's ``config_path`` argument remain available.

Add Labmate for acquisition/analysis
------------------------------------

The acquisition manager requires Labmate 0.10.10 or newer. Install it in the
same environment as eLabLink:

.. code-block:: console

   python -m pip install "labmate>=0.10.10" matplotlib

Set the Labmate data directory when creating the acquisition manager: ``AcquisitionAnalysisManager("data")``.
