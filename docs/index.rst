eLabLink: a Python wrapper for eLabFTW
======================================

.. container:: elablink-browser-previews

   .. figure:: _static/attachment-browser.png
      :name: browser-relationship-preview
      :target: _static/attachment-browser.png
      :alt: Attachment Browser showing the experiments and resources linked to a fictional optical resonance scan.

      Explore linked experiments and resources.

   .. figure:: _static/attachment-browser-svg.png
      :name: browser-svg-preview
      :target: _static/attachment-browser-svg.png
      :alt: Attachment Browser previewing a simulated Lorentzian resonance saved as an SVG.

      Preview an SVG spectrum alongside its files.

Choose your installation
------------------------

eLabLink v1.0.0rc3 is a release candidate. Choose one installation.

* **Python wrapper only.** Use eLabFTW from scripts and
  notebooks in your existing Python environment. See :doc:`installation`.
* **Python wrapper + experimental Attachment Browser.** Browse
  experiments, resources and their files from a desktop window. One setup
  installs both in a dedicated environment. See :doc:`attachment_browser`
  for the Windows setup ZIP and the macOS/Linux setup archive.

The `stable Python wrapper v0.2.0 <https://github.com/ThibautJacqmin/elablink/releases/tag/v0.2.0>`_ is also available.

Using the Attachment Browser
----------------------------

Open the browser from your desktop to find a file or follow the history
of a sample. Select an experiment or resource on the left to see its
attachments and linked records. Click a file for a preview, or double-click
a linked record to explore its files. The :doc:`attachment_browser` guide
covers searching, downloading, and uploading.

.. figure:: _static/attachment-browser.png
   :target: _static/attachment-browser.png
   :alt: A desktop browser displaying the files and linked records of a fictional optical resonance scan.

   The link graph for a fictional optics experiment. Click a card to
   select a linked experiment or resource.

.. figure:: _static/attachment-browser-svg.png
   :target: _static/attachment-browser-svg.png
   :alt: The same optics experiment with a simulated Lorentzian resonance displayed in the SVG preview.

   Select **resonance-scan.svg** to inspect the simulated spectrum in the same window.

Using the Python wrapper
------------------------

.. container:: elablink-intro

   .. container:: elablink-intro-text

      `eLabLink <https://github.com/ThibautJacqmin/elablink>`__ provides an intuitive,
      object-oriented Python interface to `eLabFTW <https://doc.elabftw.net/>`__.
      Experiments, resources, and their familiar GUI features are represented by
      Python objects, properties, and methods, allowing you to interact with your
      eLabFTW electronic lab notebook directly from Python. eLabLink lets you use your online
      scientific lab notebook directly in your Python experimental sequences.
      You can easily create an experiment or a resource, then edit its title, main text,
      steps, tags, custom fields, and attachments.

   .. figure:: _static/elablink-python-wrapper.png
      :figclass: elablink-intro-figure
      :alt: Python code uses eLabLink to create and update experiments and resources in eLabFTW.
      :target: _static/elablink-python-wrapper.png

.. code-block:: python

   experiment = Experiment(title="Laser calibration")
   experiment.main_text = "<p>Measure the laser power.</p>"
   experiment.add_step("Align the beam")
   experiment.add_comment("The signal is stable.")




eLabLink: a bridge between Labmate and eLabFTW
----------------------------------------------

eLabLink also integrates with `Labmate <https://kyrylo-gr.github.io/labmate/>`__, a Python framework for saving and analyzing experimental data.

Labmate saves measurement data together with the Python code used for acquisition and analysis in HDF5 (.h5) files. This allows you to reopen previous measurements and continue analyzing them without relying on variables still present in memory. The optional `h5viewer <https://github.com/kyrylo-gr/h5viewer>`__ application enables fast visualisation of HDF5 file contents and rerunning saved analysis code.

Labmate saves your measurement/analysis data and code locally. eLabLink extends
this workflow by automatically uploading the saved data files and
generated figures to an eLabFTW experiment, while retaining the local copies. Uploads run asynchronously in the background, so you can continue acquiring data without waiting for network transfers. It provides the experiment object, such that you can modify the experiment attributes within your Python experimental sequence.

Previously saved data/code can also be retrieved from eLabFTW and reopened for further analysis. New analysis results and figures can then be saved back to the same experiment.

.. figure:: _static/elablink-experimental-workflow.png
   :width: 100%
   :alt: Local acquisition and analysis with Labmate, optional h5viewer, and background uploads to eLabFTW through eLabLink, with data retrieval for further analysis.
   :target: _static/elablink-experimental-workflow.png

.. toctree::
   :hidden:
   :maxdepth: 2
   :caption: Get started

   Overview <self>
   installation
   experiments_and_resources

.. toctree::
   :hidden:
   :maxdepth: 2
   :caption: Acquisition with Labmate

   notebooks
   scripts
   background_uploads

.. toctree::
   :maxdepth: 1
   :caption: Experimental desktop tools

   attachment_browser

.. toctree::
   :hidden:
   :maxdepth: 2
   :caption: Reference

   features
   api
   about
