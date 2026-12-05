"""Read-only, interactive display of an eLabFTW relationship graph."""

from __future__ import annotations

from collections import defaultdict, deque
from html import escape
from math import hypot

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QFont, QFontMetricsF, QPainter, QPainterPath, QPalette, QPen, QPolygonF
from PyQt6.QtWidgets import (
    QComboBox, QGraphicsPathItem, QGraphicsPolygonItem, QGraphicsRectItem, QGraphicsScene,
    QGraphicsView, QHBoxLayout, QLabel, QPushButton, QToolButton, QVBoxLayout, QWidget,
)

from .relationships import LinkGraph


def _record_label(key):
    kind, identifier = key
    return f"{'Experiment' if kind == 'experiments' else 'Resource'} #{identifier}"


def _positions(graph):
    """Assign shortest-path levels, with the root's incoming branches on its left."""
    incoming, outgoing = defaultdict(set), defaultdict(set)
    for source, target in graph.edges:
        outgoing[source].add(target)
        incoming[target].add(source)
    columns = {graph.root: 0}
    levels = defaultdict(list)
    queue = deque([graph.root])
    while queue:
        key = queue.popleft()
        column = columns[key]
        levels[column].append(key)
        for direction, adjacent in ((1, outgoing[key]), (-1, incoming[key])):
            for other in sorted(adjacent, key=lambda node: (graph.nodes[node].casefold(), node)):
                if other in columns:
                    continue
                step = direction if column == 0 else (1 if column > 0 else -1)
                columns[other] = column + step
                queue.append(other)
    return {key: (column, index - (len(keys) - 1) / 2)
            for column, keys in levels.items() for index, key in enumerate(keys)}


class _RecordCard(QGraphicsRectItem):
    def __init__(self, panel, key, title, size):
        super().__init__(QRectF(0, 0, *size))
        self.panel = panel
        self.key = key
        self.title = title or "(Untitled)"
        self.caption = _record_label(key)
        if key == panel.graph.root:
            self.caption += "  ·  Current"
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(f"<qt>{escape(self.caption)}<br>{escape(self.title)}</qt>")
        self.setZValue(1)

    def paint(self, painter, option, widget=None):
        rect = self.rect()
        palette = self.panel.palette()
        active = self.key == self.panel.selected
        border = QPalette.ColorRole.Highlight if active else QPalette.ColorRole.Mid
        painter.setPen(QPen(palette.color(border), 2 if active else 1))
        painter.setBrush(palette.base())
        painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 5, 5)
        area = rect.adjusted(9, 4, -9, -4)
        line_height = area.height() / 2
        painter.setPen(palette.color(QPalette.ColorRole.Text))
        painter.setFont(self.panel.font())
        align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        painter.drawText(QRectF(area.x(), area.y(), area.width(), line_height), align, self.caption)
        title_font = QFont(self.panel.font())
        title_font.setBold(True)
        painter.setFont(title_font)
        title = QFontMetricsF(title_font).elidedText(self.title, Qt.TextElideMode.ElideRight, area.width())
        painter.drawText(QRectF(area.x(), area.y() + line_height, area.width(), line_height), align, title)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.panel.select_record(self.key)
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.panel.open_requested.emit(*self.key)
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)


def _edge_curve(a, b, reciprocal, top):
    """Attach directed curves at card borders, separating reverse and same-level links."""
    dx = b.center().x() - a.center().x()
    if a == b:
        start = QPointF(a.right() - 24, a.top())
        end = QPointF(a.right(), a.top() + 14)
        first, last = start + QPointF(0, -30), end + QPointF(30, 0)
    elif abs(dx) > a.width() * 2:
        # Route across the top and down the gaps between columns.
        height = top - (43 if dx > 0 else 27)
        side = 1 if dx > 0 else -1
        offset = side * 8 if reciprocal else 0
        start = QPointF(a.right() if side == 1 else a.left(), a.center().y() + offset)
        end = QPointF(b.left() if side == 1 else b.right(), b.center().y() + offset)
        departure = start.x() + 16 * side
        arrival = end.x() - 16 * side
        path = QPainterPath(start)
        path.lineTo(departure, start.y())
        path.lineTo(departure, height)
        path.lineTo(arrival, height)
        path.lineTo(arrival, end.y())
        path.lineTo(end)
        return path, end, QPointF(side, 0)
    elif dx == 0:
        side = 1 if a.center().y() < b.center().y() else -1
        x = a.right() if side == 1 else a.left()
        start, end = QPointF(x, a.center().y()), QPointF(x, b.center().y())
        first, last = start + QPointF(35 * side, 0), end + QPointF(35 * side, 0)
    else:
        side = 1 if dx > 0 else -1
        offset = side * 8 if reciprocal else 0
        start = QPointF(a.right() if side == 1 else a.left(), a.center().y() + offset)
        end = QPointF(b.left() if side == 1 else b.right(), b.center().y() + offset)
        middle = (start.x() + end.x()) / 2
        first, last = QPointF(middle, start.y()), QPointF(middle, end.y())
    path = QPainterPath(start)
    path.cubicTo(first, last, end)
    return path, end, end - last


class _Arrow(QGraphicsPathItem):
    def __init__(self, a, b, reciprocal, top):
        path, end, tangent = _edge_curve(a, b, reciprocal, top)
        super().__init__(path)
        unit = tangent / hypot(tangent.x(), tangent.y())
        normal = QPointF(-unit.y(), unit.x())
        self.head = QGraphicsPolygonItem(QPolygonF([
            end, end - 9 * unit + 4 * normal, end - 9 * unit - 4 * normal,
        ]), self)
        self.head.setPen(QPen(Qt.PenStyle.NoPen))
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.head.setAcceptedMouseButtons(Qt.MouseButton.NoButton)

    def highlight(self, palette, active):
        role = QPalette.ColorRole.Highlight if active else QPalette.ColorRole.Mid
        color = palette.color(role)
        self.setPen(QPen(color, 1.8 if active else 1.4))
        self.head.setBrush(color)
        self.setZValue(0 if active else -1)


class _GraphView(QGraphicsView):
    def zoom(self, factor):
        current = self.transform().m11()
        target = min(3.0, max(min(0.08, current), current * factor))
        self.scale(target / current, target / current)

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier and event.angleDelta().y():
            self.zoom(1.25 if event.angleDelta().y() > 0 else 0.8)
            event.accept()
        else:
            super().wheelEvent(event)


class RelationshipPanel(QWidget):
    """Merge requested neighborhoods into the graph rooted at the browser's current record."""

    expand_requested = pyqtSignal(str, int)
    open_requested = pyqtSignal(str, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.graph = None
        self.selected = None
        self.cards = {}
        self.arrows = {}
        self._indices = {}
        self._loading = set()
        self._errors = {}
        self.scene = QGraphicsScene(self)
        self.view = _GraphView(self.scene)
        self.view.setAccessibleName("Record relationship diagram")
        self.view.setAccessibleDescription("Arrows point from each record to the records it links to.")
        self.view.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.view.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.view.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.records = QComboBox()
        self.records.setAccessibleName("Select a record in the diagram")
        self.records.setToolTip("Select a record to locate it in the diagram")
        self.records.setMinimumContentsLength(8)
        self.records.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.records.currentIndexChanged.connect(self._combo_changed)
        controls = QHBoxLayout()
        controls.addWidget(self.records, 1)
        for text, description, action in (
            ("−", "Zoom out", lambda: self.view.zoom(0.8)),
            ("+", "Zoom in", lambda: self.view.zoom(1.25)),
            ("Fit", "Fit the entire diagram", self.fit),
        ):
            button = QToolButton()
            button.setText(text)
            button.setAccessibleName(description)
            button.setToolTip(description)
            button.clicked.connect(action)
            controls.addWidget(button)
        self.expand_button = QPushButton("Expand links")
        self.expand_button.setToolTip("Show the selected record’s incoming and outgoing links")
        self.expand_button.clicked.connect(self._expand)
        self.open_button = QPushButton("Open attachments")
        self.open_button.setToolTip("Open the selected record’s attachments (or double-click its card)")
        self.open_button.clicked.connect(self._open)
        actions = QHBoxLayout()
        actions.addWidget(self.expand_button)
        actions.addWidget(self.open_button)
        actions.addStretch()
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.addLayout(controls)
        layout.addWidget(self.view, 1)
        layout.addLayout(actions)
        layout.addWidget(self.status)
        self._update_actions()

    def reset(self, root_type, root_id):
        self.selected = (root_type, root_id)
        self.graph = LinkGraph(root=self.selected, nodes={self.selected: ""}, edges=set(), expanded=set())
        self._loading.clear()
        self._errors.clear()
        self.view.resetTransform()
        self._redraw()

    def set_loading(self, entity_type, entity_id):
        key = (entity_type, entity_id)
        self._loading.add(key)
        self._errors.pop(key, None)
        self._update_actions()

    def set_error(self, entity_type, entity_id, message):
        key = (entity_type, entity_id)
        self._loading.discard(key)
        self._errors[key] = message
        self._update_actions()

    def add_graph(self, graph):
        initial = self.graph.root not in self.graph.expanded
        self.graph.merge(graph)
        self._loading.discard(graph.root)
        self._errors.pop(graph.root, None)
        self._redraw()
        if initial:
            # Keep large neighborhoods readable and scrollable on first display.
            self.fit()
            if self.view.transform().m11() < 0.72:
                self.view.resetTransform()
                self.view.scale(0.8, 0.8)
                self.view.centerOn(self.cards[self.graph.root])

    def _redraw(self):
        self.cards.clear()
        self.arrows.clear()
        self.scene.clear()
        metrics = QFontMetricsF(self.font())
        root_caption = f"{_record_label(self.graph.root)}  ·  Current"
        width = max(174.0, metrics.height() * 12, metrics.horizontalAdvance(root_caption) + 18)
        height = metrics.height() * 2 + 16
        positions = _positions(self.graph)
        for key, (x, y) in positions.items():
            card = _RecordCard(self, key, self.graph.nodes[key], (width, height))
            card.setPos(x * (width + 60), y * (height + 30))
            self.cards[key] = card
            self.scene.addItem(card)
        top = min(card.y() for card in self.cards.values())
        descriptions = defaultdict(list)
        for source, target in sorted(self.graph.edges):
            reverse = (target, source) in self.graph.edges
            edge = _Arrow(self.cards[source].sceneBoundingRect(), self.cards[target].sceneBoundingRect(), reverse, top)
            edge.highlight(self.palette(), self.selected in (source, target))
            self.arrows[source, target] = edge
            self.scene.addItem(edge)
            descriptions[source].append(f"Links to {_record_label(target)}")
            descriptions[target].append(f"Linked from {_record_label(source)}")
        self.scene.setSceneRect(self.scene.itemsBoundingRect().adjusted(-16, -16, 16, 16))
        self.records.blockSignals(True)
        self.records.clear()
        self._indices.clear()
        for key, card in self.cards.items():
            index = self.records.count()
            self._indices[key] = index
            self.records.addItem(f"{card.caption} — {card.title}", key)
            self.records.setItemData(index, ". ".join(descriptions[key]), Qt.ItemDataRole.AccessibleDescriptionRole)
        self.records.setCurrentIndex(self._indices[self.selected])
        self.records.blockSignals(False)
        self.records.setAccessibleDescription(self.records.currentData(Qt.ItemDataRole.AccessibleDescriptionRole))
        self.view.ensureVisible(self.cards[self.selected])
        self._update_actions()

    def fit(self):
        if self.cards:
            self.view.fitInView(self.scene.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)
            if self.view.transform().m11() > 1:
                self.view.resetTransform()
            self.view.centerOn(self.scene.sceneRect().center())

    def _combo_changed(self, index):
        if index >= 0:
            self.select_record(self.records.itemData(index))

    def select_record(self, key):
        index = self._indices[key]
        if self.records.currentIndex() != index:
            self.records.setCurrentIndex(index)
            return  # currentIndexChanged selects and centres the corresponding card.
        previous = self.selected
        self.selected = key
        self.records.setAccessibleDescription(self.records.currentData(Qt.ItemDataRole.AccessibleDescriptionRole))
        if previous != key:
            self.cards[previous].update()
            self.cards[key].update()
            for ends, arrow in self.arrows.items():
                if previous in ends or key in ends:
                    arrow.highlight(self.palette(), key in ends)
        self.view.ensureVisible(self.cards[key])
        self._update_actions()

    def _update_actions(self):
        key = self.selected
        loaded = self.graph is not None and key in self.graph.expanded
        error = self._errors.get(key)
        self.expand_button.setText("Retry links" if error else "Expand links")
        self.expand_button.setEnabled(key is not None and key not in self._loading and not loaded)
        self.open_button.setEnabled(key is not None)
        if error:
            message = f"Could not load links for {_record_label(key)}. {error}"
        elif key in self._loading:
            message = f"Loading links for {_record_label(key)}…"
        elif self.graph and self.graph.edges:
            nodes, edges = len(self.graph.nodes), len(self.graph.edges)
            message = f"{nodes} record{'s' if nodes != 1 else ''} · {edges} directed link{'s' if edges != 1 else ''}"
        elif loaded:
            message = "No linked records."
        else:
            message = ""
        self.status.setText(message)

    def _expand(self):
        if self.expand_button.isEnabled():
            self.expand_requested.emit(*self.selected)

    def _open(self):
        if self.selected is not None:
            self.open_requested.emit(*self.selected)
