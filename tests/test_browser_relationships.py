"""Offline record-link navigation and worker lifecycle in the attachment browser."""

from contextlib import redirect_stderr
from io import StringIO
import importlib.util
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch


HAS_QT = importlib.util.find_spec("PyQt6") is not None
if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QSignalSpy, QTest
    from PyQt6.QtWidgets import QApplication
    import elablink._attachment_browser_qt as browser
    from elablink.relationships import LinkGraph
    from tests.test_attachment_browser_qt import FakeStore


@unittest.skipUnless(HAS_QT, "PyQt6 is not installed")
class RelationshipBrowserTests(unittest.TestCase):
    root = ("experiments", 9)
    sample = ("items", 9)

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.store = FakeStore(self.directory)
        self.store.rows = []
        self.release = threading.Event()
        self.entered = threading.Event()
        self.blocked = None
        self.error = None
        self.reads = []
        self.patch("elablink._attachment_record_picker_qt._RecordList._refresh")
        self.client = self.patch("elablink._attachment_browser_qt.Client")
        self.patch("elablink._attachment_browser_qt.build_link_graph", side_effect=self.read)

    def patch(self, name, **kwargs):
        patcher = patch(name, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def read(self, client, entity_type, entity_id, *, depth):
        key = (entity_type, entity_id)
        self.reads.append((key, depth, threading.get_ident()))
        if self.blocked == key:
            self.entered.set()
            if not self.release.wait(5):
                raise TimeoutError("Test reader timed out")
        if self.error is not None:
            raise self.error
        return LinkGraph(root=key, nodes={self.root: "Run", self.sample: "Sample"},
                         edges={(self.root, self.sample)}, expanded={key})

    def start_window(self, record=root, *, relationships=False):
        self.window = browser.AttachmentBrowser(
            "unused.conf", *record, cache_directory=self.directory / "cache",
            store_factory=lambda: self.store, relationships=relationships,
        )
        self.window._store_factory = lambda *args: lambda: self.store
        self.addCleanup(self.close_window)
        self.panel = self.window.relationship_panel
        self.window.show()
        if record[1]:
            self.wait_for(lambda: self.store.calls and not self.window.busy)

    def wait_for(self, condition, timeout=4):
        deadline = time.monotonic() + timeout
        while not condition() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.002)
        self.assertTrue(condition(), "The Qt operation did not finish")

    def close_window(self):
        self.release.set()
        self.wait_for(lambda: not self.window.busy)
        self.window.close()
        self.wait_for(self.window._workers_stopped)
        self.app.processEvents()

    def click_record(self, record):
        picker = self.window.record_picker
        picker.set_entity_type(record[0])
        page = picker.currentWidget()
        if not page.results.count():
            page._add_result({"id": record[1], "title": "Test record"})
        item = page.results.item(0)
        QTest.mouseClick(page.results.viewport(), Qt.MouseButton.LeftButton,
                         pos=page.results.visualItemRect(item).center())

    def test_record_click_shows_graph_without_attachments(self):
        self.start_window((None, None))
        action = self.window.relationship_action
        self.assertFalse(action.isEnabled())
        self.client.assert_not_called()
        self.click_record(self.root)
        self.wait_for(lambda: action.isEnabled())
        self.assertTrue(action.toolTip())
        self.assertFalse(action.icon().isNull())
        self.wait_for(lambda: self.root in self.panel.graph.expanded)
        self.assertIs(self.window.preview_stack.currentWidget(), self.panel)
        self.assertEqual(self.panel.graph.expanded, {self.root})
        self.assertEqual(self.reads[0][:2], (self.root, 1))
        self.assertNotEqual(self.reads[0][2], threading.get_ident())
        self.panel.select_record(self.sample)
        self.panel.expand_button.click()
        self.window._request_neighbors(*self.sample)
        self.wait_for(lambda: self.sample in self.panel.graph.expanded)
        action.trigger()
        self.assertEqual([key for key, _, _ in self.reads], [self.root, self.sample])
        self.panel.open_button.click()
        self.wait_for(lambda: self.window._record == self.sample and not self.window.busy)
        self.assertIs(self.window.preview_stack.currentWidget(), self.window.preview)
        self.assertIn("Resource 9", self.window.heading.text())

    def test_clicking_current_resource_restores_graph_after_file_preview(self):
        self.store.rows = [{"id": 7, "real_name": "sample.h5", "filesize": 3}]
        self.start_window()
        self.click_record(self.sample)
        self.wait_for(lambda: self.sample in self.panel.graph.expanded and not self.window.busy)
        self.assertIs(self.window.preview_stack.currentWidget(), self.panel)
        item = self.window.table.topLevelItem(0)
        QTest.mouseClick(self.window.table.viewport(), Qt.MouseButton.LeftButton,
                         pos=self.window.table.visualItemRect(item).center())
        self.assertIs(self.window.preview_stack.currentWidget(), self.window.preview)
        requests = QSignalSpy(self.window.relationships_requested)
        self.click_record(self.sample)
        self.assertIs(self.window.preview_stack.currentWidget(), self.panel)
        self.assertEqual(len(requests), 0)

    def test_file_click_returns_to_preview_and_delayed_reads_preserve_it(self):
        self.store.rows = [{"id": 7, "real_name": "sample.h5", "filesize": 3}]
        self.blocked = self.root
        self.start_window(relationships=True)
        self.wait_for(self.entered.is_set)
        item = self.window.table.topLevelItem(0)
        QTest.mouseClick(self.window.table.viewport(), Qt.MouseButton.LeftButton,
                         pos=self.window.table.visualItemRect(item).center())
        self.release.set()
        self.wait_for(lambda: self.root in self.panel.graph.expanded)
        self.assertIs(self.window.preview_stack.currentWidget(), self.window.preview)
        self.window.relationship_action.trigger()
        self.window._show_archive(Path("pending.zip"), [])
        self.assertIs(self.window.preview_stack.currentWidget(), self.panel)
        self.panel.open_button.click()
        self.assertIs(self.window.preview_stack.currentWidget(), self.window.archive_panel)

    def test_record_switch_while_reading_and_close_ignore_old_results(self):
        self.blocked = self.root
        self.start_window(relationships=True)
        self.wait_for(self.entered.is_set)
        old_token = self.window._relationship_cancel
        self.window.open_record(*self.sample)
        self.wait_for(lambda: self.window._record == self.sample and not self.window.busy)
        self.assertIs(self.window.preview_stack.currentWidget(), self.panel)
        self.assertTrue(old_token.is_set())
        self.assertEqual(self.panel.graph.root, self.sample)
        self.window.close()
        self.assertTrue(self.window._close_requested)
        self.assertTrue(self.window._relationship_thread.isRunning())
        self.release.set()
        self.wait_for(self.window._workers_stopped)
        self.assertEqual(self.panel.graph.expanded, set())
        self.assertEqual([key for key, _, _ in self.reads], [self.root])

    def test_failed_neighborhood_can_be_retried_and_f5_reloads_root(self):
        self.error = TimeoutError("test timeout")
        self.start_window(relationships=True)
        self.wait_for(lambda: "test timeout" in self.panel.status.text())
        self.error = None
        self.panel.expand_button.click()
        self.wait_for(lambda: self.root in self.panel.graph.expanded)
        self.window.refresh_action.trigger()
        self.wait_for(lambda: self.root in self.panel.graph.expanded and not self.window.busy)
        self.assertIs(self.window.preview_stack.currentWidget(), self.panel)
        self.assertEqual([key for key, _, _ in self.reads], [self.root] * 3)

    def test_cli_relationships_requires_a_record(self):
        with redirect_stderr(StringIO()) as message, self.assertRaises(SystemExit) as failure:
            browser.main(["--relationships"])
        self.assertEqual(failure.exception.code, 2)
        self.assertIn("--relationships requires --entity-type and --entity-id", message.getvalue())

    def test_cli_starts_relationship_view_for_the_requested_resource(self):
        create = self.patch("elablink._attachment_browser_qt.AttachmentBrowser")
        self.patch("elablink._attachment_browser_qt.resolve_config_path", return_value="lab.conf")
        self.patch("elablink._attachment_browser_qt.resolve_browser_folder", return_value=None)
        with patch.object(QApplication, "exec", return_value=0):
            result = browser.main(["--entity-type", "items", "--entity-id", "42", "--relationships"])
        self.assertEqual(result, 0)
        create.assert_called_once_with("lab.conf", "items", 42, None, folder=None, relationships=True)
        create.return_value.show.assert_called_once()
