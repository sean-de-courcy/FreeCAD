# SPDX-License-Identifier: LGPL-2.1-or-later

"""The tree's mark of a closed row for what is inside it (FreeCAD-CH, ops#1455, ops#1434;
notes/message-marks-design-1455.md section 2 in the ops repository, cases M1 to M14).

A guess, a partial result or a failure makes no pop-up of its own, so its mark has to be seen
without opening everything: a closed row shows the strongest mark it keeps from sight, as an
outline, where that is stronger than its own. An object hidden from the tree counts at the
nearest shown row above it, open or closed, and at the document's row where there is none.

Designed models, built by the tests (the reference solver on, V2): a 20 x 10 rectangle padded 10,
a fillet of radius 1 on its vertical edge at (20, 0); the rectangle is then drawn again the other
way round, so the fillet finds its edge by geometry only and computes with a warning. A failure is
a pocket "Up to face" with no face picked, or a sketch with a malformed constraint.

Off screen: QT_QPA_PLATFORM=offscreen, a fresh FREECAD_USER_HOME (notes/build.md)."""

import os
import stat
import tempfile
import unittest

import FreeCAD as App
import FreeCADGui as Gui
import Sketcher
from PySide import QtCore, QtWidgets

from PartDesignTests import TestFeaturesViewGui
from PartDesignTests.Scenarios import models
from PartDesignTests.Scenarios.harness import Z, edge
from PartDesignTests.TestExpressionFieldsGui import pump


def modelTree():
    """The first model tree that has rows (stale wrappers are passed over)."""
    for tree in Gui.getMainWindow().findChildren(QtWidgets.QTreeWidget):
        try:
            if tree.metaObject().className() == "Gui::TreeWidget" and tree.topLevelItemCount():
                return tree
        except RuntimeError:
            continue
    raise AssertionError("no model tree")


class Ring:
    """A feature that computes, or fails, and its row: the objects it claims, by name."""

    def __init__(self, obj, fails=False):
        obj.addProperty("App::PropertyStringList", "Claimed")
        self.fails = fails
        obj.Proxy = self

    def execute(self, obj):
        if self.fails:
            raise RuntimeError("made to fail")

    def dumps(self):
        return None

    def loads(self, state):
        return None


class RingRow:
    def __init__(self, view):
        self.obj = view.Object
        view.Proxy = self

    def claimChildren(self):
        return [self.obj.Document.getObject(name) for name in self.obj.Claimed]

    def dumps(self):
        return None

    def loads(self, state):
        return None


def withRow(read, *path):
    """read(row) of the row at path: labels from the document's row down. The rows above are held
    meanwhile: PySide drops a child item's wrapper with its parent's."""
    tree = modelTree()
    kept = [tree.invisibleRootItem()]
    for label in path:
        children = [kept[-1].child(i) for i in range(kept[-1].childCount())]
        found = [child for child in children if child.text(0) == label]
        if not found:
            raise AssertionError(f"no row {label} in {path}")
        kept.append(found[0])
    return read(kept[-1])


class TestMarksInsideGui(unittest.TestCase):
    def setUp(self):
        self.doc = models.newDocument("MarksInside")
        self.doc.HistoryAlgorithm = "V2"
        self.doc.ReferenceSolver = True
        self.view = App.ParamGet("User parameter:BaseApp/Preferences/TreeView")
        self.samePlace = self.view.GetBool("ShowSamePlaceWarnings", True)
        Gui.activateView("Gui::View3DInventor", True)
        Gui.Selection.clearSelection()

    def tearDown(self):
        self.view.SetBool("ShowSamePlaceWarnings", self.samePlace)
        Gui.Selection.clearSelection()
        App.closeDocument(self.doc.Name)
        pump()

    # ------------------------------------------------------------------------------- helpers

    def open(self, on, *path):
        withRow(lambda row: row.setExpanded(on), self.doc.Label, *path)
        pump()

    def inside(self, *path):
        """The line of the row's tooltip about what is inside it, or empty."""
        tip = withRow(lambda row: row.data(0, QtCore.Qt.ToolTipRole), self.doc.Label, *path)
        lines = [line for line in str(tip or "").split("\n") if line.startswith("Inside: ")]
        self.assertLessEqual(len(lines), 1)
        return lines[0] if lines else ""

    def picture(self, *path):
        """The row's icon, to compare with itself in another state."""
        image = withRow(lambda row: row.icon(0).pixmap(16, 16).toImage(), self.doc.Label, *path)
        return [image.pixel(x, y) for x in range(image.width()) for y in range(image.height())]

    def guessed(self, body, name="", x=0):
        """A fillet in body that finds its edge by geometry: a warning (yellow)."""
        doc = self.doc
        profile = models.sketch(doc, "Profile" + name, models.rectangle(x, 0, x + 20, 10), body)
        pad = models.pad(body, profile, 10, "Pad" + name)
        doc.recompute()
        fillet = body.newObject("PartDesign::Fillet", "Fillet" + name)
        fillet.Base = (pad, edge("line", direction=Z, through=(x + 20, 0, 0)).one(pad.Shape))
        fillet.Radius = 1
        doc.recompute()
        profile.deleteAllGeometry()
        profile.addGeometry(
            models.polygon([(x + 20, 10), (x + 20, 0), (x, 0), (x, 10)]), False
        )
        doc.recompute()
        pump()
        self.assertIn("Warning", fillet.State)
        self.assertNotIn("Invalid", fillet.State)
        self.assertNotIn("Warning", body.State)
        return pad, fillet

    def failing(self, body):
        """A pocket in body that fails; the Body passes its base on and doesn't fail itself."""
        square = models.sketch(self.doc, "Square", models.rectangle(2, 2, 4, 4), body, z=10)
        pocket = models.pocket(body, square, 3)
        pocket.Type = "UpToFace"
        self.doc.recompute()
        pump()
        self.assertIn("Invalid", pocket.State)
        self.assertNotIn("Invalid", body.State)
        return pocket

    # --------------------------------------------------------------------------------- cases

    def testAClosedBodyShowsAGuessInside(self):
        """M1, M2, M9: closed, the Body has the mark; opened, only the fillet; accepted, none."""
        body = models.body(self.doc)
        pad, fillet = self.guessed(body)
        self.open(True)
        self.open(False, "Body")
        self.assertEqual(self.inside("Body"), "Inside: 1 warning (Fillet)")
        closed = self.picture("Body")
        self.open(True, "Body")
        self.assertEqual(self.inside("Body"), "")
        self.assertNotEqual(self.picture("Body"), closed)
        self.open(False, "Body")
        self.assertEqual(self.picture("Body"), closed)
        App.acceptReference(fillet, "Base", 0)
        self.doc.recompute()
        pump()
        self.assertNotIn("Warning", fillet.State)
        self.assertEqual(self.inside("Body"), "")
        self.assertNotEqual(self.picture("Body"), closed)

    def testAClosedPartShowsWhatItsBodyHolds(self):
        """M3, M10: Part closed over a Body never opened; opened, the Body has it."""
        part = self.doc.addObject("App::Part", "Part")
        body = models.body(self.doc)
        part.addObject(body)
        self.guessed(body)
        self.open(True)
        self.open(False, "Part")
        self.assertEqual(self.inside("Part"), "Inside: 1 warning (Fillet)")
        self.open(True, "Part")
        self.assertEqual(self.inside("Part"), "")
        self.assertEqual(self.inside("Part", "Body"), "Inside: 1 warning (Fillet)")

    def testAFailureIsStrongerThanAWarning(self):
        """M5: both inside: the count names both, the failed one first, and the picture is not
        that of a warning alone."""
        body = models.body(self.doc)
        self.guessed(body)
        self.open(True)
        self.open(False, "Body")
        warned = self.picture("Body")
        self.failing(body)
        self.open(False, "Body")  # a new feature opens its Body's row
        self.assertEqual(self.inside("Body"), "Inside: 1 failed, 1 warning (Pocket, Fillet)")
        self.assertNotEqual(self.picture("Body"), warned)

    def testAFailedSketchUnderItsClosedFeature(self):
        """M4: the sketch under a closed Pad."""
        body = models.body(self.doc)
        sketch = models.sketch(self.doc, "BadSketch", models.rectangle(0, 0, 10, 10), body)
        sketch.addConstraint(Sketcher.Constraint("Distance", 0, 10))
        sketch.addConstraint(Sketcher.Constraint("Midpoint", 0, 1, 0))  # malformed (ops#640)
        models.pad(body, sketch, 10, "BadPad")
        self.doc.recompute()
        pump()
        self.assertIn("Invalid", sketch.State)
        self.open(True)
        self.open(True, "Body")
        self.open(False, "Body", "BadPad")
        self.assertEqual(self.inside("Body", "BadPad"), "Inside: 1 failed (BadSketch)")
        self.open(True, "Body", "BadPad")
        self.assertEqual(self.inside("Body", "BadPad"), "")

    def testAnObjectHiddenFromTheTreeKeepsAMark(self):
        """M8: the fillet hidden from the tree: the Body has its mark, open or closed. The Body
        hidden too: the document's row has it. With "Show hidden" on, the rows show their own."""
        body = models.body(self.doc)
        pad, fillet = self.guessed(body)
        self.open(True)
        self.open(True, "Body")
        plain = self.picture("Body")
        fillet.ViewObject.ShowInTree = False
        pump()
        self.assertEqual(self.inside("Body"), "Inside: 1 warning (Fillet)")
        self.assertNotEqual(self.picture("Body"), plain)
        self.assertEqual(self.inside(), "")
        self.open(False, "Body")
        self.assertEqual(self.inside("Body"), "Inside: 1 warning (Fillet)")
        fillet.ViewObject.ShowInTree = True
        body.ViewObject.ShowInTree = False
        pump()
        self.assertEqual(self.inside(), "Inside: 1 warning (Fillet)")
        self.doc.ShowHidden = True
        pump()
        self.assertEqual(self.inside(), "")

    def testTheFeaturesListCountsAndShowsAWarning(self):
        """The shell's Features list: a closed folder over the warned fillet reads as a warning,
        an open one doesn't; the "!" button is there, names the count and, pressed, shows only
        that row."""
        if TestFeaturesViewGui.features() is None:
            self.skipTest("no shell")
        Gui.activateWorkbench("PartDesignWorkbench")
        self.assertTrue(TestFeaturesViewGui.showLists(self.doc))
        view = TestFeaturesViewGui.features()
        waitFor = TestFeaturesViewGui.waitFor
        status = TestFeaturesViewGui.STATUS
        body = models.body(self.doc)
        pad, fillet = self.guessed(body)

        def row(label):
            return TestFeaturesViewGui.rowItem(label, view.list)

        def folder(label):
            items = [view.list.item(i) for i in range(view.list.count())]
            return next((item for item in items if item.text() == label), None)

        self.assertTrue(waitFor(lambda: row("Fillet") and row("Fillet").data(status) == "warning"))
        self.assertTrue(waitFor(lambda: not view.warnings.isHidden()))
        self.assertIn("1 feature", view.warnings.toolTip())
        self.addCleanup(view.warnings.setChecked, False)
        try:
            for closed in (True, False):
                view._save_folders(
                    [{"name": "Kept", "members": ["Pad", "Fillet"], "closed": closed}]
                )
                label = ("▸" if closed else "▾") + " Kept (2)"
                self.assertTrue(waitFor(lambda: folder(label)))
                self.assertEqual(folder(label).data(status) or "", "warning" if closed else "")
        finally:
            view._save_folders([])  # kept in the preferences, by document
        view.warnings.click()
        pump()
        shown = [
            view.list.item(i).text()
            for i in range(view.list.count())
            if not view.list.item(i).isHidden()
            and not TestFeaturesViewGui.isBar(view.list.item(i))
        ]
        self.assertEqual(shown, ["Fillet"])

    def testTheSamePlacePreferenceRedrawsTheRowsAbove(self):
        """M7: the fillet's edge is found again in the same place, so its mark goes with the
        preference, in the rows above it too, and comes back with it."""
        body = models.body(self.doc)
        self.guessed(body)
        self.open(False)
        for on in (False, True):
            self.view.SetBool("ShowSamePlaceWarnings", on)
            pump()
            self.assertEqual(self.inside(), "Inside: 1 warning (Fillet)" if on else "")

    def testTheSamePlaceLevelComesBack(self):
        """The fillet reads a sketch of a Body that is moved: its warning is then more than "same
        place", and shows with that preference off. The Body moved back, it is hidden again."""
        body = models.body(self.doc)
        pad, fillet = self.guessed(body)
        other = self.doc.addObject("PartDesign::Body", "Other")
        away = models.sketch(self.doc, "Away", models.rectangle(50, 0, 60, 10), other)
        fillet.addProperty("App::PropertyLink", "Reads")
        fillet.Reads = away
        self.doc.recompute()
        self.view.SetBool("ShowSamePlaceWarnings", False)
        self.open(False)
        self.assertIn("Warning", fillet.State)
        self.assertEqual(self.inside(), "")
        for apart in (True, False):
            other.Placement = App.Placement(App.Vector(0, 0, 7 if apart else 0), App.Rotation())
            self.doc.recompute()
            pump()
            self.assertEqual("placed apart" in fillet.getStatusString(), apart)
            self.assertIn("found again in the same place", fillet.getStatusString())
            self.assertEqual(self.inside(), "Inside: 1 warning (Fillet)" if apart else "")

    def testASketchUnderTwoClosedPadsMarksBoth(self):
        """M6"""
        body = models.body(self.doc)
        sketch = models.sketch(self.doc, "BadSketch", models.rectangle(0, 0, 10, 10), body)
        sketch.addConstraint(Sketcher.Constraint("Distance", 0, 10))
        sketch.addConstraint(Sketcher.Constraint("Midpoint", 0, 1, 0))  # malformed (ops#640)
        for name in ("PadA", "PadB"):
            models.pad(body, sketch, 10, name)
        self.doc.recompute()
        pump()
        self.assertIn("Invalid", sketch.State)
        self.open(True)
        self.open(True, "Body")
        for name in ("PadA", "PadB"):
            self.open(False, "Body", name)
        for name in ("PadA", "PadB"):
            self.assertEqual(self.inside("Body", name), "Inside: 1 failed (BadSketch)")

    def testARingOfClaimsEnds(self):
        """M13: Top claims Left, Left claims Right, Right claims Left; Right fails."""
        for name, fails in (("Top", False), ("Left", False), ("Right", True)):
            obj = self.doc.addObject("App::FeaturePython", name)
            Ring(obj, fails)
            RingRow(obj.ViewObject)
        self.doc.Right.Claimed = ["Left"]
        self.doc.Left.Claimed = ["Right"]
        self.doc.Top.Claimed = ["Left"]
        self.doc.recompute()
        pump()
        self.assertIn("Invalid", self.doc.Right.State)
        self.open(True)
        self.open(False, "Top")
        self.assertEqual(self.inside("Top"), "Inside: 1 failed (Right)")

    def claiming(self, *names):
        """A feature Outer that claims new features of these names, its row closed."""
        for name in ("Outer", *names):
            obj = self.doc.addObject("App::FeaturePython", name)
            Ring(obj)
            RingRow(obj.ViewObject)
        self.doc.Outer.Claimed = list(names)
        self.failOnly()
        self.open(True)

    def failOnly(self, *names):
        """Recomputes with these features failing and no other, and leaves Outer's row closed."""
        for obj in self.doc.Objects:
            obj.Proxy.fails = obj.Name in names
            obj.touch()
        self.doc.recompute()
        pump()
        self.assertEqual({o.Name for o in self.doc.Objects if "Invalid" in o.State}, set(names))
        if withRow(lambda row: row.isExpanded(), self.doc.Label, "Outer"):
            self.open(False, "Outer")  # the tree goes to a feature that failed, and opens its row

    def testAMarkGoesWhileTheRowStaysClosed(self):
        """The failure inside mended, then back: the closed row follows both ways."""
        self.claiming("Inner")
        plain = self.picture("Outer")
        self.failOnly("Inner")
        marked = self.picture("Outer")
        self.assertNotEqual(marked, plain)
        self.failOnly()
        self.assertEqual(self.picture("Outer"), plain)
        self.assertEqual(self.inside("Outer"), "")
        self.failOnly("Inner")
        self.assertEqual(self.picture("Outer"), marked)

    def testARowsOwnMarkAndTheOneInsideChangeTogether(self):
        """In one recompute the failure moves from inside the closed row to the row itself, and
        back: the row shows its own mark, then the outline."""
        self.claiming("Inner")
        self.failOnly("Outer")
        own = self.picture("Outer")
        self.failOnly("Inner")
        outline = self.picture("Outer")
        self.assertNotEqual(own, outline)
        self.assertEqual(self.inside("Outer"), "Inside: 1 failed (Inner)")
        self.failOnly("Outer")
        self.assertEqual(self.picture("Outer"), own)
        self.failOnly("Inner")
        self.assertEqual(self.picture("Outer"), outline)

    def testADeletedObjectTakesItsMarkAlong(self):
        """The failed feature deleted: the rows above it lose the mark, and a new failed one
        brings it back."""
        self.claiming("Inner", "Other")
        plain = self.picture("Outer")
        self.failOnly("Inner")
        marked = self.picture("Outer")
        self.doc.Outer.Claimed = ["Other"]
        self.doc.removeObject("Inner")
        self.doc.recompute()
        pump()
        self.assertEqual(self.picture("Outer"), plain)
        self.assertEqual(self.inside("Outer"), "")
        self.failOnly("Other")
        self.assertEqual(self.picture("Outer"), marked)
        self.assertEqual(self.inside("Outer"), "Inside: 1 failed (Other)")

    def testAReadOnlyDocumentsRowKeepsItsOwnTip(self):
        """The document's row says that its file is read-only, and what it holds."""
        self.guessed(models.body(self.doc))
        folder = tempfile.mkdtemp(prefix="readonly1455-")
        self.addCleanup(os.rmdir, folder)
        path = os.path.join(folder, "readonly.FCStd")
        self.addCleanup(os.remove, path)
        self.doc.saveAs(path)
        App.closeDocument(self.doc.Name)
        os.chmod(path, stat.S_IREAD)
        self.addCleanup(os.chmod, path, stat.S_IREAD | stat.S_IWRITE)
        self.doc = App.openDocument(path)
        pump()
        self.open(False)
        self.assertEqual(self.inside(), "Inside: 1 warning (Fillet)")
        tip = withRow(lambda row: row.data(0, QtCore.Qt.ToolTipRole), self.doc.Label)
        self.assertEqual(tip.count("read-only file"), 1, tip)

    def testAClosedDocumentShowsWhatItHolds(self):
        body = models.body(self.doc)
        self.guessed(body)
        self.open(True)
        self.assertEqual(self.inside(), "")
        opened = self.picture()
        self.open(False)
        self.assertEqual(self.inside(), "Inside: 1 warning (Fillet)")
        self.assertNotEqual(self.picture(), opened)

    def testALinkDoesNotShowItsOriginalsMark(self):
        """M12: the mark is at the original."""
        body = models.body(self.doc)
        self.guessed(body)
        links = [self.doc.addObject("App::Link", f"Shown{i}") for i in range(3)]
        for link in links:
            link.LinkedObject = body
        self.doc.recompute()
        self.open(True)
        self.open(False, "Body")
        for link in links:
            self.assertEqual(self.inside(link.Label), "")
        self.assertEqual(self.inside("Body"), "Inside: 1 warning (Fillet)")

    def testManyNamesAreCut(self):
        """Four guesses in a Part: three names."""
        part = self.doc.addObject("App::Part", "Part")
        for i in range(4):
            body = self.doc.addObject("PartDesign::Body", f"Body{i}")
            part.addObject(body)
            self.guessed(body, f"N{i}", 100 * i)
        self.open(True)
        self.open(False, "Part")
        self.assertEqual(
            self.inside("Part"), "Inside: 4 warnings (FilletN0, FilletN1, FilletN2, ...)"
        )
