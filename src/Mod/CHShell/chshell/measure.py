# SPDX-License-Identifier: LGPL-2.1-or-later
"""The Measure panel (design 1.9): it follows the selection, as Onshape's does. Read-only."""

import math

import FreeCAD as App
import FreeCADGui as Gui
from PySide6 import QtCore, QtGui, QtWidgets

from . import util


def _q(value, unit):
    try:
        return App.Units.Quantity(value, unit).UserString
    except Exception:
        return "%.4g" % value


def length(v):
    return _q(v, App.Units.Length)


def area(v):
    return _q(v, App.Units.Area)


def volume(v):
    return _q(v, App.Units.Volume)


def angle(v):
    return _q(v, App.Units.Angle)


LIMIT = 40  # elements looked at per selection change

def picked():
    """[(label, shape)] of the selection: one entry per picked face, edge or vertex, or the
    whole object's shape when the object itself is picked."""
    out = []
    try:
        selection = Gui.Selection.getSelectionEx("", 0)
    except Exception:
        return out
    for sel in selection:
        obj = sel.Object
        subs = list(sel.SubElementNames or [])
        if not subs:
            subs = [""]
        for sub in subs:
            if len(out) >= LIMIT:  # a select-all: the panel shows the first few only
                return out
            try:
                shape = obj.getSubObject(sub)
            except Exception:
                shape = None
            try:
                if shape is None or shape.isNull():
                    continue
                shape.ShapeType
            except Exception:
                continue
            leaf = sub.split(".")[-1] if sub else ""
            owner = obj
            try:
                hit = obj.getSubObject(sub, retType=1)
                if hit is not None:
                    owner = hit
            except Exception:
                pass
            out.append(((owner.Label + (": " + leaf if leaf else "")), shape))
    return out


def describe(shape):
    """[(name, value)] for one shape."""
    rows = []
    kind = shape.ShapeType
    try:
        if kind == "Vertex":
            p = shape.Point
            rows.append(("X", length(p.x)))
            rows.append(("Y", length(p.y)))
            rows.append(("Z", length(p.z)))
        elif kind == "Edge":
            rows.append((util.tr("Length"), length(shape.Length)))
            curve = shape.Curve
            name = type(curve).__name__
            if name in ("Circle", "ArcOfCircle"):
                rows.append((util.tr("Radius"), length(curve.Radius)))
                rows.append((util.tr("Diameter"), length(2 * curve.Radius)))
        elif kind == "Face":
            rows.append((util.tr("Area"), area(shape.Area)))
            surface = shape.Surface
            name = type(surface).__name__
            if name == "Cylinder":
                rows.append((util.tr("Radius"), length(surface.Radius)))
                rows.append((util.tr("Diameter"), length(2 * surface.Radius)))
            elif name == "Sphere":
                rows.append((util.tr("Radius"), length(surface.Radius)))
            rows.append((util.tr("Perimeter"), length(sum(e.Length for e in shape.OuterWire.Edges))))
        else:
            if shape.Solids:
                rows.append((util.tr("Volume"), volume(shape.Volume)))
            if shape.Faces:
                rows.append((util.tr("Surface area"), area(shape.Area)))
            box = shape.BoundBox
            rows.append((util.tr("Size"), "%s x %s x %s" % (length(box.XLength), length(box.YLength), length(box.ZLength))))
            if shape.Solids:
                c = shape.CenterOfMass
                rows.append((util.tr("Center of mass"), "%s, %s, %s" % (length(c.x), length(c.y), length(c.z))))
    except Exception as err:
        rows.append((util.tr("Not measurable"), str(err)))
    return rows


def _direction(shape):
    try:
        if shape.ShapeType == "Edge" and type(shape.Curve).__name__ in ("Line", "LineSegment"):
            return shape.tangentAt(shape.FirstParameter)
        if shape.ShapeType == "Face" and type(shape.Surface).__name__ == "Plane":
            return shape.normalAt(0, 0)
    except Exception:
        pass
    return None


def between(a, b):
    """[(name, value)] between two shapes."""
    rows = []
    try:
        dist, points, _info = a.distToShape(b)
        rows.append((util.tr("Minimum distance"), length(dist)))
        if points:
            p, q = points[0]
            d = q - p
            rows.append(("dX", length(abs(d.x))))
            rows.append(("dY", length(abs(d.y))))
            rows.append(("dZ", length(abs(d.z))))
    except Exception as err:
        rows.append((util.tr("Distance"), str(err)))
    try:
        if a.ShapeType == "Vertex" and b.ShapeType == "Vertex":
            pass
        else:
            ca = a.CenterOfMass if hasattr(a, "CenterOfMass") else None
            cb = b.CenterOfMass if hasattr(b, "CenterOfMass") else None
            if ca is not None and cb is not None and a.ShapeType != "Vertex" and b.ShapeType != "Vertex":
                rows.append((util.tr("Center to center"), length((cb - ca).Length)))
    except Exception:
        pass
    da, db = _direction(a), _direction(b)
    if da is not None and db is not None:
        try:
            deg = math.degrees(da.getAngle(db))
            if a.ShapeType == b.ShapeType:
                deg = min(deg, 180.0 - deg) if a.ShapeType == "Edge" else deg
            rows.append((util.tr("Angle"), angle(deg)))
        except Exception:
            pass
    return rows


def summary(shapes):
    """One line for the status bar, or ""."""
    if not shapes:
        return ""
    if len(shapes) == 1:
        rows = describe(shapes[0][1])
        return "  ".join("%s: %s" % r for r in rows[:3])
    if len(shapes) == 2:
        rows = between(shapes[0][1], shapes[1][1])
        return "  ".join("%s: %s" % r for r in rows[:1] + rows[-1:] if r)
    kinds = {s.ShapeType for _l, s in shapes}
    if kinds == {"Edge"}:
        return "%s: %s" % (util.tr("Total length"), length(sum(s.Length for _l, s in shapes)))
    if kinds == {"Face"}:
        return "%s: %s" % (util.tr("Total area"), area(sum(s.Area for _l, s in shapes)))
    return util.tr("%d selected") % len(shapes)


class _Observer:
    def __init__(self, later):
        self.later = later

    def addSelection(self, *_a):
        self.later()

    def removeSelection(self, *_a):
        self.later()

    def setSelection(self, *_a):
        self.later()

    def clearSelection(self, *_a):
        self.later()


class MeasurePanel(QtWidgets.QWidget):
    def __init__(self, shell, parent=None):
        super().__init__(parent)
        self.shell = shell
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(8, 0, 8, 8)
        self.hint = QtWidgets.QLabel(util.tr("Select faces, edges, points or parts to measure."), self)
        self.hint.setWordWrap(True)
        self.hint.setProperty("class", "ShellMuted")
        lay.addWidget(self.hint)
        self.tree = QtWidgets.QTreeWidget(self)
        self.tree.setObjectName("measureList")
        self.tree.setProperty("class", "ShellList")
        self.tree.setColumnCount(2)
        self.tree.setHeaderHidden(True)
        self.tree.setRootIsDecorated(False)
        self.tree.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.tree.header().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeToContents)
        self.tree.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        lay.addWidget(self.tree, 1)
        self.update_later = util.Later(self.refresh, self, 60)
        self._observer = None

    def opened(self):
        if self._observer is None:
            self._observer = _Observer(self.update_later)
            try:
                Gui.Selection.addObserver(self._observer, 0)
            except Exception:
                Gui.Selection.addObserver(self._observer)
        self.refresh()

    def closed(self):
        if self._observer is not None:
            try:
                Gui.Selection.removeObserver(self._observer)
            except Exception:
                pass
            self._observer = None

    def _section(self, text):
        item = QtWidgets.QTreeWidgetItem(self.tree, [text])
        item.setFirstColumnSpanned(True)
        font = self.tree.font()
        font.setBold(True)
        item.setFont(0, font)
        item.setFlags(QtCore.Qt.ItemIsEnabled)
        return item

    def _rows(self, rows):
        for name, value in rows:
            item = QtWidgets.QTreeWidgetItem(self.tree, ["  " + name, value])
            item.setToolTip(1, util.tr("Right-click to copy"))

    @util.guarded
    def refresh(self):
        self.tree.clear()
        shapes = picked()
        self.hint.setVisible(not shapes)
        if not shapes:
            return
        for label, shape in shapes[:8]:
            self._section(label)
            self._rows(describe(shape))
        if len(shapes) > 8:
            self._section(util.tr("... and %d more") % (len(shapes) - 8))
        if len(shapes) == 2:
            self._section(util.tr("Between the two"))
            self._rows(between(shapes[0][1], shapes[1][1]))
        elif len(shapes) > 2:
            kinds = {s.ShapeType for _l, s in shapes}
            self._section(util.tr("Total"))
            if kinds == {"Edge"}:
                self._rows([(util.tr("Length"), length(sum(s.Length for _l, s in shapes)))])
            elif kinds == {"Face"}:
                self._rows([(util.tr("Area"), area(sum(s.Area for _l, s in shapes)))])
            else:
                self._rows([(util.tr("Selected"), str(len(shapes)))])

    @util.guarded
    def _menu(self, pos):
        item = self.tree.itemAt(pos)
        if item is None or not item.text(1):
            return
        text = item.text(1)
        menu = QtWidgets.QMenu(self)
        copy = menu.addAction(util.tr("Copy value"))
        chosen = menu.exec(self.tree.viewport().mapToGlobal(pos))
        menu.deleteLater()
        if chosen is copy:
            QtWidgets.QApplication.clipboard().setText(text)
