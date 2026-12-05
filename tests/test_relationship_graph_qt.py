"""Offline tests for the attachment browser's interactive relationship diagram."""

import importlib.util
import os
import unittest


HAS_QT = importlib.util.find_spec("PyQt6") is not None
if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QSignalSpy, QTest
    from PyQt6.QtWidgets import QApplication

    from elablink._relationship_graph_qt import RelationshipPanel
    from elablink.relationships import LinkGraph


@unittest.skipUnless(HAS_QT, "PyQt6 is not installed")
class RelationshipPanelTests(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.panel = RelationshipPanel()
        self.addCleanup(self.panel.close)
        self.panel.resize(850, 500)
        self.panel.show()
        self.app.processEvents()
        self.root = ("experiments", 2)
        self.source = ("experiments", 5)
        self.target = ("items", 2)
        self.panel.reset(*self.root)

    def add_neighbors(self):
        self.panel.add_graph(LinkGraph(
            self.root, {self.root: "Main <sample>", self.source: "Protocol", self.target: "Sample A"},
            {(self.source, self.root), (self.root, self.target)}, expanded={self.root},
        ))

    def test_incoming_outgoing_expansion_cycles_and_shared_ids(self):
        self.add_neighbors()
        panel = self.panel
        self.assertLess(panel.cards[self.source].x(), panel.cards[self.root].x())
        self.assertLess(panel.cards[self.root].x(), panel.cards[self.target].x())
        self.assertIn("&lt;sample&gt;", panel.cards[self.root].toolTip())
        self.assertFalse(panel.expand_button.isEnabled())
        panel.select_record(self.target)
        fourth = ("items", 3)
        expansion = LinkGraph(self.target, {self.target: "Sample A", self.root: "Main <sample>",
                                           self.source: "Protocol", fourth: "Slice"},
                              {(self.target, self.root), (self.target, self.source), (self.target, fourth),
                               (self.target, self.target)}, expanded={self.target})
        panel.add_graph(expansion)
        panel.add_graph(expansion)
        self.assertEqual(len(panel.cards), 4)
        self.assertEqual(len(panel.arrows), 6)
        self.assertEqual(panel.selected, self.target)
        self.assertEqual(panel.graph.root, self.root)
        self.assertLess(panel.cards[self.target].x(), panel.cards[fourth].x())
        self.assertNotEqual(panel.arrows[self.root, self.target].path().pointAtPercent(0.5),
                            panel.arrows[self.target, self.root].path().pointAtPercent(0.5))
        loop = panel.arrows[self.target, self.target]
        self.assertFalse(loop.path().isEmpty())
        arrowhead = loop.head.polygon()
        self.assertEqual(loop.path().currentPosition(), arrowhead.first())
        for key in panel.cards:
            for other in panel.cards:
                if key != other:
                    self.assertFalse(panel.cards[key].sceneBoundingRect().intersects(
                        panel.cards[other].sceneBoundingRect()))

    def test_select_expand_and_open_from_mouse_or_native_controls(self):
        self.add_neighbors()
        panel = self.panel
        expand = QSignalSpy(panel.expand_requested)
        opened = QSignalSpy(panel.open_requested)
        position = panel.view.mapFromScene(panel.cards[self.target].sceneBoundingRect().center())
        QTest.mouseClick(panel.view.viewport(), Qt.MouseButton.LeftButton, pos=position)
        self.assertEqual(panel.selected, self.target)
        panel.expand_button.click()
        self.assertEqual(list(expand[0]), list(self.target))
        QTest.mouseDClick(panel.view.viewport(), Qt.MouseButton.LeftButton, pos=position)
        self.assertEqual(list(opened[0]), list(self.target))
        panel.records.setCurrentIndex(panel.records.findData(self.source))
        panel.open_button.click()
        self.assertEqual(list(opened[1]), list(self.source))
        self.assertIn("Links to Experiment #2", panel.records.currentData(Qt.ItemDataRole.AccessibleDescriptionRole))

    def test_retry_empty_reset_and_readable_large_graph(self):
        panel = self.panel
        panel.set_loading(*self.root)
        self.assertFalse(panel.expand_button.isEnabled())
        panel.set_error(*self.root, "Connection refused")
        self.assertIn("Connection refused", panel.status.text())
        self.assertTrue(panel.expand_button.isEnabled())
        self.assertEqual(panel.expand_button.text(), "Retry links")
        panel.add_graph(LinkGraph(self.root, {self.root: "Just me"}, set(), expanded={self.root}))
        self.assertIn("No linked records", panel.status.text())
        panel.reset(*self.target)
        nodes = {("items", i): str(i) for i in range(1, 200)}
        panel.add_graph(LinkGraph(self.target, nodes, {(self.target, key) for key in nodes if key != self.target},
                                  expanded={self.target}))
        self.assertGreater(panel.view.transform().m11(), 0.7)
        self.assertGreater(panel.view.verticalScrollBar().maximum(), 0)
        panel.fit()
        self.assertLess(panel.view.transform().m11(), 0.5)
        self.assertEqual(panel.records.count(), len(nodes))
