# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1408, GUI overhaul row C2: form rules; Extrude, Revolve, Fillet, Chamfer)
"""A feature dialog's form has three kinds of row (notes/gui-overhaul-design.md, row C2): always
shown; gated, a check box whose controls show while it is ticked; and "More", a fold at the bottom
for what Onshape's dialog doesn't show (CardForm.h).
- Extrude: Result, Profile, the end type with a flip icon beside it, Depth; gated: Starting
  offset, Symmetric, Draft, Second end position, Direction; then the preview slider. Opened for
  edit, a gate whose value isn't off opens ticked (a start offset, a custom direction).
- Revolve: the end type with its flip icon; More holds the start and Recompute on change, open
  when the start isn't the profile's plane.
- Fillet and Chamfer: More holds Use all edges, open when it is on.
- The form writes nothing the user didn't touch: opened for edit and accepted, or a gate ticked and
  unticked, every property is as it was, and so is the volume.
Designed model: a Body with a 10 x 20 rectangle sketch at the origin, padded 5 (1000 mm^3); the
Revolve turns that sketch about its vertical axis (a full turn: pi 10^2 20 = 6283.185); the
Fillet and the Chamfer take the pad's vertical edge at (10, 20), size 1."""

import math
import unittest

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtWidgets

from PartDesignTests.Scenarios import models
from PartDesignTests.TestTaskCardGui import Card, edgeAt, pump, taskView, waitFor

PAD = 1000.0
REVOLVED = math.pi * 10**2 * 20
# Properties that change without the form: what a recompute or the open itself updates
VOLATILE = {"Shape", "AddSubShape", "SuppressedShape", "InternalShape", "Label2", "Placement"}


def find(cls, name):
    view = taskView()
    return view.findChild(cls, name) if view is not None else None


def shown(cls, name):
    widget = find(cls, name)
    return widget is not None and widget.isVisible()


def formRows():
    """The visible rows of the feature's form, top to bottom: the words of each row's label,
    check box or field (one row per height)."""
    view = taskView()
    rows = {}
    kinds = (QtWidgets.QLabel, QtWidgets.QAbstractButton, QtWidgets.QComboBox,
             QtWidgets.QAbstractSpinBox, QtWidgets.QSlider)
    for widget in view.findChildren(QtWidgets.QWidget):
        if not widget.isVisible():
            continue
        name = widget.metaObject().className()
        if name == "PartDesignGui::ReferenceField":
            text = widget.objectName()
        elif isinstance(widget, kinds) and not isinstance(widget, QtWidgets.QDialogButtonBox):
            text = widget.text() if hasattr(widget, "text") and isinstance(
                widget, (QtWidgets.QLabel, QtWidgets.QAbstractButton)) else widget.objectName()
        else:
            continue
        # inside a reference field, a button box, or the card's title: not a form row
        parent, skip = widget.parentWidget(), False
        while parent is not None and parent is not view:
            parentName = parent.metaObject().className()
            if parentName in ("PartDesignGui::ReferenceField", "QDialogButtonBox",
                              "QSint::TaskHeader", "QSint::ActionLabel"):
                skip = True
                break
            parent = parent.parentWidget()
        if skip or name in ("QSint::ActionLabel", "Gui::ExpressionLabel") or isinstance(
                widget.parentWidget(), (QtWidgets.QAbstractSpinBox, QtWidgets.QComboBox)):
            continue
        if isinstance(widget, QtWidgets.QPushButton) and isinstance(widget.parentWidget(), QtWidgets.QDialogButtonBox):
            continue
        y = widget.mapTo(view, QtCore.QPoint(0, widget.height() // 2)).y()
        key = next((k for k in rows if abs(k - y) <= 6), y)
        rows.setdefault(key, []).append(text)
    return [rows[k] for k in sorted(rows)]


def plain(value):
    """A property's value as comparable text: objects by name, shapes left out (None)."""
    if hasattr(value, "ShapeType") or type(value).__name__ in ("Shape", "Solid", "Compound"):
        return None
    if hasattr(value, "Name") and hasattr(value, "TypeId"):
        return value.Name
    if isinstance(value, (list, tuple)):
        return type(value)(plain(v) for v in value)
    return value


def dump(obj):
    """The object's properties as text, without the volatile ones and shapes."""
    values = {}
    for name in obj.PropertiesList:
        if name in VOLATILE:
            continue
        try:
            value = plain(getattr(obj, name))
        except Exception:
            continue
        if value is not None:
            values[name] = repr(value)
    return values


class TestCardFormGui(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.card = Card()

    def tearDown(self):
        self.card.cleanup()

    # -- models ----------------------------------------------------------------------------------

    def pad(self, **properties):
        doc, body, pad = self.card.padded()
        for name, value in properties.items():
            setattr(pad, name, value)
        doc.recompute()
        self.assertTrue(pad.isValid(), pad.getStatusString())
        return doc, body, pad

    def revolution(self, **properties):
        doc, body, profile = self.card.studio()
        feature = body.newObject("PartDesign::Revolution", "Revolution")
        feature.Profile = profile
        feature.ReferenceAxis = (profile, ["V_Axis"])
        feature.Angle = 360
        for name, value in properties.items():
            setattr(feature, name, value)
        doc.recompute()
        self.assertTrue(feature.isValid(), feature.getStatusString())
        return doc, feature

    def dressUp(self, kind, **properties):
        doc, body, pad = self.card.padded()
        feature = body.newObject("PartDesign::" + kind, kind)
        feature.Base = (pad, [edgeAt(pad.Shape, 10, 20)])
        for name, value in properties.items():
            setattr(feature, name, value)
        doc.recompute()
        self.assertTrue(feature.isValid(), feature.getStatusString())
        return doc, feature

    def edit(self, feature):
        Gui.getDocument(feature.Document.Name).setEdit(feature.Name)
        self.card.opened(feature.Name)

    def acceptUntouched(self, feature):
        """Opened for edit and accepted without input: every property and the volume as before."""
        before, volume = dump(feature), feature.Shape.Volume
        self.edit(feature)
        self.card.close(ok=True)
        feature.Document.recompute()
        self.assertEqual(dump(feature), before)
        self.assertAlmostEqual(feature.Shape.Volume, volume, places=6)

    # -- Extrude ---------------------------------------------------------------------------------

    def testFreshExtrudeRows(self):
        """A new Extrude: Result, Profile, Starting offset, End type and its flip icon, Depth,
        Symmetric, Draft, Second end position, Direction, the preview slider; nothing else."""
        self.card.extrude()
        rows = formRows()
        self.assertEqual(len(rows), 10, rows)
        flat = [text for row in rows for text in row]
        for words in ("Starting offset", "End type", "Depth", "Symmetric", "Draft",
                      "Second end position", "Direction", "fieldProfile"):
            self.assertIn(words, flat, rows)
        for hidden in ("Opposite direction", "Direction/edge", "Draft angle", "Recompute on change"):
            self.assertNotIn(hidden, flat, rows)
        [endRow] = [row for row in rows if "End type" in row]
        self.assertIn("", endRow, "no flip icon beside the end type: %r" % rows)
        flip = find(QtWidgets.QCheckBox, "checkBoxReversed")
        self.assertTrue(flip.isVisible())
        self.assertFalse(flip.icon().isNull())
        self.assertEqual(flip.toolTip(), "Opposite direction")

    def testFlipIconFlipsTheExtrude(self):
        pad = self.card.extrude()
        flip = find(QtWidgets.QCheckBox, "checkBoxReversed")
        flip.click()
        pump(0.3)
        self.assertTrue(pad.Reversed)
        flip.click()
        pump(0.3)
        self.assertFalse(pad.Reversed)

    def testDraftGateShowsItsAngle(self):
        """Draft ticked shows the draft angle; unticked, it hides and the taper is what it was."""
        pad = self.card.extrude()
        self.assertFalse(shown(QtWidgets.QWidget, "taperEdit"))
        draft = find(QtWidgets.QCheckBox, "checkBoxDraft")
        draft.click()
        pump(0.2)
        self.assertTrue(shown(QtWidgets.QWidget, "taperEdit"))
        draft.click()
        pump(0.2)
        self.assertFalse(shown(QtWidgets.QWidget, "taperEdit"))
        self.assertEqual(pad.TaperAngle.Value, 0)

    def testDirectionGate(self):
        """Direction unticked hides the direction box; ticked shows it; ticked and unticked
        writes nothing."""
        pad = self.card.extrude()
        self.assertFalse(shown(QtWidgets.QComboBox, "directionCB"))
        before = dump(pad)
        gate = find(QtWidgets.QCheckBox, "checkBoxDirection")
        gate.click()
        pump(0.2)
        self.assertTrue(shown(QtWidgets.QComboBox, "directionCB"))
        gate.click()
        pump(0.2)
        self.assertFalse(shown(QtWidgets.QComboBox, "directionCB"))
        self.assertEqual(dump(pad), before)

    def testDirectionUntickRestoresTheDirection(self):
        """A custom direction chosen under the gate goes when the gate is unticked."""
        pad = self.card.extrude()
        gate = find(QtWidgets.QCheckBox, "checkBoxDirection")
        gate.click()
        pump(0.2)
        combo = find(QtWidgets.QComboBox, "directionCB")
        [custom] = [i for i in range(combo.count()) if combo.itemText(i) == "Custom direction"]
        combo.setCurrentIndex(custom)
        combo.activated.emit(custom)
        pump(0.2)
        self.assertTrue(pad.UseCustomVector)
        gate.click()
        pump(0.3)
        self.assertFalse(pad.UseCustomVector)
        self.card.close(ok=True)
        self.assertFalse(pad.UseCustomVector)
        self.assertTrue(pad.isValid(), pad.getStatusString())

    def testStartOffsetOpensTicked(self):
        doc, body, pad = self.pad(StartType="Offset", StartOffset=2)
        self.edit(pad)
        box = find(QtWidgets.QCheckBox, "checkBoxStartingOffset")
        self.assertTrue(box.isChecked())
        self.assertTrue(shown(QtWidgets.QWidget, "startOffsetEdit"))
        self.assertFalse(find(QtWidgets.QCheckBox, "checkBoxDirection").isChecked())

    def testCustomDirectionOpensTicked(self):
        doc, body, pad = self.pad(UseCustomVector=True, Direction=App.Vector(0, 1, 1))
        self.edit(pad)
        self.assertTrue(find(QtWidgets.QCheckBox, "checkBoxDirection").isChecked())
        self.assertTrue(shown(QtWidgets.QComboBox, "directionCB"))

    def testExtrudeAcceptedUntouched(self):
        doc, body, pad = self.pad(StartType="Offset", StartOffset=2, TaperAngle=3)
        self.acceptUntouched(pad)

    # -- Revolve ---------------------------------------------------------------------------------

    def testRevolveMoreHoldsTheStart(self):
        doc, feature = self.revolution()
        self.edit(feature)
        more = find(QtWidgets.QToolButton, "cardMoreToggle")
        self.assertIsNotNone(more)
        self.assertTrue(more.isVisible())
        self.assertFalse(shown(QtWidgets.QComboBox, "startMode"))
        self.assertFalse(shown(QtWidgets.QCheckBox, "checkBoxUpdateView"))
        more.click()
        pump(0.2)
        self.assertTrue(shown(QtWidgets.QComboBox, "startMode"))
        self.assertTrue(shown(QtWidgets.QCheckBox, "checkBoxUpdateView"))

    def testRevolveWithAStartOffsetOpensMore(self):
        doc, feature = self.revolution(StartType="Offset", StartOffset=10)
        self.edit(feature)
        self.assertTrue(shown(QtWidgets.QComboBox, "startMode"))

    def testRevolveFlipIconBesideTheEndType(self):
        doc, feature = self.revolution(Angle=90)
        self.edit(feature)
        flip = find(QtWidgets.QCheckBox, "checkBoxReversed")
        self.assertTrue(flip.isVisible())
        self.assertEqual(flip.text(), "")
        self.assertFalse(flip.icon().isNull())
        mode = find(QtWidgets.QComboBox, "changeMode")
        self.assertTrue(mode.isVisible())
        middle = lambda w: w.mapTo(taskView(), QtCore.QPoint(0, w.height() // 2)).y()
        self.assertLessEqual(abs(middle(flip) - middle(mode)), 6, "the flip icon isn't beside the end type")

    def testRevolveAcceptedUntouched(self):
        doc, feature = self.revolution(Angle=90)
        self.acceptUntouched(feature)

    # -- Fillet, Chamfer -------------------------------------------------------------------------

    def checkMore(self, kind):
        doc, feature = self.dressUp(kind)
        self.edit(feature)
        self.assertFalse(shown(QtWidgets.QCheckBox, "checkBoxUseAllEdges"))
        self.assertTrue(shown(QtWidgets.QCheckBox, "checkBoxTangentPropagation"))
        find(QtWidgets.QToolButton, "cardMoreToggle").click()
        pump(0.2)
        self.assertTrue(shown(QtWidgets.QCheckBox, "checkBoxUseAllEdges"))

    def testFilletMoreHoldsUseAllEdges(self):
        self.checkMore("Fillet")

    def testChamferMoreHoldsUseAllEdges(self):
        self.checkMore("Chamfer")

    def testUseAllEdgesOpensMore(self):
        for kind in ("Fillet", "Chamfer"):
            doc, feature = self.dressUp(kind, UseAllEdges=True)
            self.edit(feature)
            self.assertTrue(shown(QtWidgets.QCheckBox, "checkBoxUseAllEdges"), kind)
            self.card.close(ok=False)

    def testDressUpsAcceptedUntouched(self):
        for kind in ("Fillet", "Chamfer"):
            doc, feature = self.dressUp(kind)
            self.acceptUntouched(feature)


if __name__ == "__main__":
    unittest.main()
