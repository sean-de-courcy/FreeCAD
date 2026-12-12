# SPDX-License-Identifier: LGPL-2.1-or-later
# FreeCAD-CH (ops#1403, GUI overhaul row C1: the task panel made a card, in place)

"""Under the Onshape keymap a dialog is Onshape's card (notes/gui-overhaul-design.md, row C1):

- The overlay holding the Tasks panel is opaque: the first-start pack turns its `Transparent` off.
- Every dialog is one card under one title: the first box with a header keeps it and cannot fold,
  the other boxes lose their headers (TaskView::showDialog; PartDesign's feature dialogs choose
  their own title box). Covered here for Extrude, Fillet, a datum plane, a Fastened mate and
  Measure.
- The "Auto task" overlay is hidden, with no edge hint, whenever no dialog is open: after OK or
  Cancel no Tasks widget is left on screen, on a new settings folder (the pack) and on an existing
  one whose overlay is still transparent.
- The keys are unchanged: Enter in a value field commits the value and the dialog stays open;
  Enter on a check box accepts; the reject-role button cancels.
- FreeCAD's keymap keeps its box headers.

Designed model: a Body with a 10 x 20 rectangle sketch padded 5 (1000); the Fillet takes the
pad's vertical edge at (10, 20) with radius 1 (1000 - 5 (1 - pi/4) = 998.927); the datum plane
goes on the pad's top face (z 5). The Fastened mate's assembly holds two 10 mm cubes. The overlay
cases run FreeCAD.exe on new settings folders with a probe add-on that opens each dialog."""

import math
import os
import shutil
import subprocess
import tempfile
import time
import unittest

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtWidgets
from PySide6 import QtTest

from PartDesignTests.Scenarios import models
from PartDesignTests.TestCrossBodyGui import keepSiblingEraPath

KEYMAP = "User parameter:BaseApp/Preferences/General"  # the preference Keymap (ForkKeymap)
DIALOGS = ("extrude", "fillet", "plane", "fastened", "measure")
PAD = 1000.0
FILLETED = PAD - 5 * (1 - math.pi / 4)


def pump(seconds=0.3):
    app = QtWidgets.QApplication.instance()
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def waitFor(condition, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if condition():
            return True
        pump(0.05)
    return bool(condition())


def className(widget):
    return widget.metaObject().className()


def taskView():
    for widget in Gui.getMainWindow().findChildren(QtWidgets.QWidget):
        if className(widget) == "Gui::TaskView::TaskView":
            return widget
    return None


def shownBoxes():
    """The task panel's visible boxes, top to bottom."""
    view = taskView()
    if view is None:
        return []
    boxes = [
        w
        for w in view.findChildren(QtWidgets.QWidget)
        if w.inherits("Gui::TaskView::TaskBox") and w.isVisible()
    ]
    return sorted(boxes, key=lambda w: w.mapToGlobal(QtCore.QPoint(0, 0)).y())


def header(box):
    """The box's own header (QSint::TaskHeader), or None."""
    for child in box.children():
        if isinstance(child, QtWidgets.QWidget) and className(child) == "QSint::TaskHeader":
            return child
    return None


def foldable(head):
    """Whether the header has its fold button (a label carrying the `fold` property)."""
    return any(label.property("fold") is not None for label in head.findChildren(QtWidgets.QLabel))


def headers():
    """(box index, header, foldable) of each visible header among the visible boxes."""
    shown = []
    for index, box in enumerate(shownBoxes()):
        head = header(box)
        if head is not None and head.isVisible():
            shown.append((index, head, foldable(head)))
    return shown


def dialogButton(role):
    """The task panel's visible button of `role` (QDialogButtonBox.ButtonRole)."""
    view = taskView()
    if view is None:
        return None
    for box in view.findChildren(QtWidgets.QDialogButtonBox):
        for button in box.buttons():
            if button.isVisible() and box.buttonRole(button) == role:
                return button
    return None


def edgeAt(shape, x, y):
    """The name of the shape's vertical edge through (x, y)."""
    for i, edge in enumerate(shape.Edges, 1):
        a, b = edge.Vertexes[0].Point, edge.Vertexes[-1].Point
        if abs(a.x - x) < 1e-6 and abs(a.y - y) < 1e-6 and abs(b.x - x) < 1e-6 and abs(b.y - y) < 1e-6:
            return "Edge%d" % i
    raise AssertionError("no vertical edge at (%g, %g)" % (x, y))


def faceAtZ(shape, z):
    """The name of the shape's horizontal face at height z."""
    for i, face in enumerate(shape.Faces, 1):
        box = face.BoundBox
        if abs(box.ZMin - z) < 1e-6 and abs(box.ZMax - z) < 1e-6:
            return "Face%d" % i
    raise AssertionError("no face at z %g" % z)


class Card:
    """The five dialogs on designed models, opened in the running GUI. Each opener leaves its
    dialog open and returns what it made (or None); `close(ok)` ends it by its accept-role or
    reject-role button."""

    def __init__(self):
        self.docs = []

    def cleanup(self):
        if Gui.Control.activeDialog():
            Gui.Control.closeDialog()
            pump(0.2)
        try:
            import JointObject

            if JointObject.activeTask is not None:
                JointObject.activeTask.reject()
        except ImportError:
            pass
        for name in self.docs:
            if name in App.listDocuments():
                guiDoc = Gui.getDocument(name)
                if guiDoc and guiDoc.getInEdit():
                    guiDoc.resetEdit()
                App.closeDocument(name)
        self.docs = []
        pump(0.2)

    def studio(self):
        doc = models.newDocument("TaskCard")
        self.docs.append(doc.Name)
        body = models.body(doc)
        profile = models.sketch(doc, "Profile", models.rectangle(0, 0, 10, 20), body)
        doc.recompute()
        App.setActiveDocument(doc.Name)
        Gui.setActiveDocument(doc.Name)
        Gui.activateView("Gui::View3DInventor", True)
        Gui.ActiveDocument.ActiveView.setActiveObject("pdbody", body)
        Gui.Selection.clearSelection()
        return doc, body, profile

    def padded(self):
        doc, body, profile = self.studio()
        pad = models.pad(body, profile, 5)
        doc.recompute()
        assert abs(pad.Shape.Volume - PAD) < 1e-6, pad.Shape.Volume
        return doc, body, pad

    def opened(self, what):
        pump(0.5)
        Gui.Control.showTaskView()
        if not waitFor(lambda: Gui.Control.activeDialog()):
            raise AssertionError("no %s dialog" % what)
        pump(0.3)

    def extrude(self):
        doc, body, profile = self.studio()
        Gui.Selection.addSelection(doc.Name, profile.Name)
        Gui.runCommand("PartDesign_Pad")
        self.opened("Extrude")
        [pad] = [o for o in doc.Objects if o.isDerivedFrom("PartDesign::Pad")]
        return pad

    def fillet(self):
        doc, body, pad = self.padded()
        Gui.Selection.addSelection(doc.Name, body.Name, pad.Name + "." + edgeAt(pad.Shape, 10, 20))
        Gui.runCommand("PartDesign_Fillet")
        self.opened("Fillet")
        [fillet] = [o for o in doc.Objects if o.isDerivedFrom("PartDesign::Fillet")]
        return fillet

    def plane(self):
        doc, body, pad = self.padded()
        Gui.Selection.addSelection(doc.Name, body.Name, pad.Name + "." + faceAtZ(pad.Shape, 5))
        Gui.runCommand("PartDesign_Plane")
        self.opened("datum plane")
        [plane] = [o for o in doc.Objects if o.isDerivedFrom("PartDesign::Plane")]
        return plane

    def fastened(self):
        if "AssemblyWorkbench" not in Gui.listWorkbenches():
            raise unittest.SkipTest("no Assembly")
        import CommandCreateJoint
        import JointObject

        doc = App.newDocument("TaskCardAssembly")
        self.docs.append(doc.Name)
        Gui.activateWorkbench("AssemblyWorkbench")
        assembly = doc.addObject("Assembly::AssemblyObject", "Assembly")
        assembly.Type = "Assembly"
        assembly.newObject("Assembly::JointGroup", "Joints")
        for name, x in (("A", 0.0), ("B", 20.0)):
            box = assembly.newObject("Part::Box", name)
            box.Length = box.Width = box.Height = 10
            box.Placement.Base.x = x
        doc.recompute()
        Gui.setActiveDocument(doc.Name)
        Gui.ActiveDocument.setEdit(assembly.Name)
        if not waitFor(lambda: Gui.ActiveDocument.getInEdit() is not None):
            raise AssertionError("the assembly is not in edit")
        CommandCreateJoint.activateJoint(0)
        if not waitFor(lambda: JointObject.activeTask is not None):
            raise AssertionError("no Fastened dialog")
        self.opened("Fastened")
        return None

    def measure(self):
        import MeasureGui  # noqa: F401  Std_Measure

        self.padded()
        Gui.runCommand("Std_Measure")
        self.opened("Measure")
        return None

    def close(self, ok):
        role = QtWidgets.QDialogButtonBox.AcceptRole if ok else QtWidgets.QDialogButtonBox.RejectRole
        button = dialogButton(role)
        if button is None:
            raise AssertionError("no %s button" % ("accept" if ok else "reject"))
        QtTest.QTest.mouseClick(button, QtCore.Qt.LeftButton)
        if not waitFor(lambda: not Gui.Control.activeDialog()):
            raise AssertionError("the dialog stayed open")
        pump(0.5)


class TestTaskCardGui(unittest.TestCase):
    """In this GUI: one title per dialog, the keys, FreeCAD's keymap as the control."""

    def setUp(self):
        keepSiblingEraPath(self)
        group = App.ParamGet(KEYMAP)
        had = group.GetString("Keymap") if "Keymap" in group.GetStrings() else None
        group.RemString("Keymap")  # the default: Onshape's
        self.addCleanup(lambda: group.SetString("Keymap", had) if had is not None else group.RemString("Keymap"))
        Gui.activateWorkbench("PartDesignWorkbench")
        self.card = Card()
        self.addCleanup(self.card.cleanup)

    def assertOneTitle(self, name):
        shown = headers()
        self.assertGreater(len(shownBoxes()), 0, name + ": no box shown")
        self.assertEqual(len(shown), 1, "%s: %d box headers" % (name, len(shown)))
        self.assertFalse(shown[0][2], name + ": the title folds")

    # -- one title, no other headers ---------------------------------------------------------

    def testExtrudeHasOneTitle(self):
        self.card.extrude()
        self.assertOneTitle("Extrude")

    def testFilletHasOneTitle(self):
        self.card.fillet()
        self.assertOneTitle("Fillet")

    def testDatumPlaneHasOneTitle(self):
        self.card.plane()
        self.assertOneTitle("datum plane")
        self.assertEqual(headers()[0][0], 0, "the title is not the first box's")

    def testFastenedMateHasOneTitle(self):
        self.card.fastened()
        # the Assembly solver's messages box (a contextual panel, headerless) may sit above it
        self.assertOneTitle("Fastened")
        titles = [b.text() for b in headers()[0][1].findChildren(QtWidgets.QToolButton) if b.text()]
        self.assertEqual(titles, ["Joint"], "the untitled form takes its .ui's title")

    def testMeasureHasOneTitle(self):
        self.card.measure()
        self.assertOneTitle("Measure")
        self.assertEqual(headers()[0][0], 0, "the title is not the first box's")

    def testFreeCADKeymapKeepsTheHeaders(self):
        """The control: under FreeCAD's keymap the Extrude dialog keeps a header on each box,
        and they fold."""
        App.ParamGet(KEYMAP).SetString("Keymap", "FreeCAD")
        pump(0.1)
        self.card.extrude()
        boxes = shownBoxes()
        shown = headers()
        self.assertGreater(len(boxes), 1)
        self.assertEqual(len(shown), len(boxes))
        self.assertTrue(all(fold for _, _, fold in shown))

    def testAPythonDialogKeepsOnlyItsFirstTitle(self):
        """A Python dialog of two forms: the first form's title stays, the second loses it."""

        class Panel:
            def __init__(self):
                self.form = [QtWidgets.QWidget(), QtWidgets.QWidget()]
                for form, title in zip(self.form, ("First", "Second")):
                    form.setWindowTitle(title)
                    QtWidgets.QVBoxLayout(form).addWidget(QtWidgets.QLineEdit(form))

            def accept(self):
                Gui.Control.closeDialog()
                return True

            def reject(self):
                Gui.Control.closeDialog()
                return True

        self.card.studio()
        Gui.Control.showDialog(Panel())
        self.card.opened("Python")
        shown = headers()
        self.assertEqual(len(shown), 1)
        self.assertEqual(shown[0][0], 0)
        self.assertFalse(shown[0][2])
        self.card.close(ok=False)

    # -- the keys --------------------------------------------------------------------------

    def enterIn(self, widget):
        widget.setFocus(QtCore.Qt.OtherFocusReason)
        pump(0.3)
        QtTest.QTest.keyClick(widget, QtCore.Qt.Key_Return)
        pump(0.5)

    def visible(self, kind, name):
        for widget in Gui.getMainWindow().findChildren(kind, name):
            if widget.isVisible():
                return widget
        return None

    def testEnterInTheExtrudeDepthCommitsAndStaysOpen(self):
        pad = self.card.extrude()
        length = self.visible(QtWidgets.QWidget, "lengthEdit")
        self.assertIsNotNone(length, "no depth field")
        length.setProperty("rawValue", 7.0)
        self.enterIn(length)
        self.assertTrue(Gui.Control.activeDialog(), "Enter in the depth closed the dialog")
        self.assertAlmostEqual(pad.Length.Value, 7.0, places=6)
        self.card.close(ok=True)
        self.assertAlmostEqual(pad.Shape.Volume, 1400.0, places=6)

    def testEnterInTheFilletRadiusCommitsAndStaysOpen(self):
        fillet = self.card.fillet()
        radius = self.visible(QtWidgets.QWidget, "filletRadius")
        self.assertIsNotNone(radius, "no radius field")
        radius.setProperty("rawValue", 1.0)
        self.enterIn(radius)
        self.assertTrue(Gui.Control.activeDialog(), "Enter in the radius closed the dialog")
        self.card.close(ok=True)
        self.assertAlmostEqual(fillet.Radius.Value, 1.0, places=6)
        self.assertAlmostEqual(fillet.Shape.Volume, FILLETED, places=4)

    def testEnterOnTheExtrudeCheckBoxAccepts(self):
        pad = self.card.extrude()
        box = self.visible(QtWidgets.QCheckBox, "checkBoxReversed")
        self.assertIsNotNone(box, "no Reversed check box")
        self.enterIn(box)
        self.assertTrue(waitFor(lambda: not Gui.Control.activeDialog()), "Enter left the dialog open")
        self.assertFalse(pad.Reversed)
        self.assertTrue(pad.isValid(), pad.getStatusString())

    def testEnterOnTheDatumPlaneCheckBoxAccepts(self):
        plane = self.card.plane()
        flip = self.visible(QtWidgets.QCheckBox, "checkBoxFlip")
        self.assertIsNotNone(flip, "no Flip sides check box in the plane dialog")
        doc, name, flipped = plane.Document, plane.Name, plane.MapReversed
        self.enterIn(flip)
        self.assertTrue(waitFor(lambda: not Gui.Control.activeDialog()), "Enter left the dialog open")
        self.assertIn(name, [o.Name for o in doc.Objects], "Enter dropped the plane")
        self.assertEqual(doc.getObject(name).MapReversed, flipped, "Enter toggled Flip sides")

    def assertCancels(self, opener, typeId):
        made = opener()
        doc = App.ActiveDocument
        self.card.close(ok=False)
        if typeId:
            self.assertEqual([o.Name for o in doc.Objects if o.isDerivedFrom(typeId)], [])
        return made

    def testCancelDropsANewExtrude(self):
        self.assertCancels(self.card.extrude, "PartDesign::Pad")

    def testCancelDropsANewFillet(self):
        self.assertCancels(self.card.fillet, "PartDesign::Fillet")

    def testCancelDropsANewDatumPlane(self):
        self.assertCancels(self.card.plane, "PartDesign::Plane")

    def testCancelDropsANewFastenedMate(self):
        self.card.fastened()
        doc = App.ActiveDocument
        self.card.close(ok=False)
        self.assertEqual([o.Name for o in doc.Objects if hasattr(o, "JointType")], [])

    def testCloseEndsMeasure(self):
        self.card.measure()
        doc = App.ActiveDocument
        self.card.close(ok=False)
        self.assertEqual([o.Name for o in doc.Objects if o.TypeId.startswith("Measure::")], [])


# -- the overlay, on new settings folders ----------------------------------------------------

# The probe: an add-on in the settings folder whose InitGui.py, once the event loop runs, opens
# the five dialogs (overlayProbe below), writes what the Tasks overlay showed and exits hard, so
# nothing is saved and no prompt is shown
PROBE = r'''
import os
from PySide import QtCore


def run():
    out = os.environ["FC_TASKCARD_PROBE_OUT"]
    try:
        from PartDesignTests import TestTaskCardGui

        TestTaskCardGui.overlayProbe(out)
    except Exception as error:  # noqa: BLE001  reported, not raised: the probe must exit
        import traceback

        with open(out, "a", encoding="utf-8") as f:
            f.write("error=%s\n" % traceback.format_exc().replace("\n", " | "))
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.windll.kernel32
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.TerminateProcess.argtypes = (wintypes.HANDLE, wintypes.UINT)
        kernel32.TerminateProcess(kernel32.GetCurrentProcess(), 0)
    os._exit(0)


QtCore.QTimer.singleShot(0, run)
'''

# An existing settings folder from before C1: the pack's Tasks overlay, still transparent
EXISTING_CFG = """<?xml version="1.0" encoding="utf-8" standalone="no" ?>
<FCParameters>
  <FCParamGroup Name="Root">
    <FCParamGroup Name="BaseApp">
      <FCParamGroup Name="MainWindow">
        <FCParamGroup Name="DockWindows">
          <FCParamGroup Name="OverlayLeft">
            <FCText Name="Widgets">Tasks,</FCText>
            <FCBool Name="AutoHide" Value="0"/>
            <FCBool Name="EditHide" Value="0"/>
            <FCBool Name="EditShow" Value="0"/>
            <FCBool Name="TaskShow" Value="1"/>
            <FCBool Name="Transparent" Value="1"/>
            <FCInt Name="Width" Value="320"/>
          </FCParamGroup>
          <FCParamGroup Name="OverlayRight">
            <FCText Name="Widgets"></FCText>
          </FCParamGroup>
        </FCParamGroup>
      </FCParamGroup>
      <FCParamGroup Name="Preferences">
        <FCParamGroup Name="General">
          <FCText Name="AutoloadModule">PartDesignWorkbench</FCText>
        </FCParamGroup>
      </FCParamGroup>
    </FCParamGroup>
  </FCParamGroup>
</FCParameters>
"""


def tasksOverlay():
    """The overlay panel holding the Tasks panel, or None."""
    tasks = Gui.getMainWindow().findChild(QtWidgets.QWidget, "Tasks")
    if tasks is None:
        return None
    for panel in Gui.getMainWindow().findChildren(QtWidgets.QTabWidget):
        if className(panel) == "Gui::OverlayTabWidget" and panel.isAncestorOf(tasks):
            return panel
    return None


def overlayState():
    """`<overlay>,<tasks shown>,<edge hint shown>,<transparent>` of the Tasks overlay."""
    panel = tasksOverlay()
    if panel is None:
        return "none"
    tasks = Gui.getMainWindow().findChild(QtWidgets.QWidget, "Tasks")
    hints = [
        w
        for w in Gui.getMainWindow().findChildren(QtWidgets.QWidget)
        if className(w) == "Gui::OverlayProxyWidget" and w.isVisible()
    ]
    transparent = [
        a.isChecked() for a in panel.actions() if a.data() == "OBTN Transparent"
    ]
    return "overlay,%s,%s,%s" % (
        tasks.isVisible(),
        bool(hints),
        transparent[0] if transparent else "?",
    )


def overlayProbe(out):
    """Run in a FreeCAD started on a new settings folder: the overlay's state with no dialog,
    with each dialog open (and its headers), and after its accept or reject button."""
    Gui.activateWorkbench("PartDesignWorkbench")
    pump(1.0)
    card = Card()
    lines = []
    try:
        doc, body, profile = card.studio()
        pump(1.0)
        lines.append("idle=" + overlayState())
        card.cleanup()
        for name in DIALOGS:
            getattr(card, name)()
            pump(1.0)
            shown = headers()
            lines.append(
                "%s.open=%s;headers=%d;folds=%s"
                % (name, overlayState(), len(shown), any(fold for _, _, fold in shown))
            )
            card.close(ok=name in ("extrude", "fillet", "plane"))
            pump(1.0)
            lines.append("%s.closed=%s" % (name, overlayState()))
            card.cleanup()
    finally:
        with open(out, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")


def freecadExecutable():
    name = "FreeCAD.exe" if os.name == "nt" else "FreeCAD"
    path = os.path.join(App.getHomePath(), "bin", name)
    return path if os.path.isfile(path) else None


class TestTaskCardOverlayGui(unittest.TestCase):
    """FreeCAD.exe on a new settings folder: the pack's Tasks overlay as the user gets it."""

    def setUp(self):
        self.homes = []

    def tearDown(self):
        for home in self.homes:
            shutil.rmtree(home, ignore_errors=True)

    def runProbe(self, userCfg=None):
        exe = freecadExecutable()
        if exe is None:
            self.skipTest("no FreeCAD executable beside the build")
        home = tempfile.mkdtemp(prefix="taskcard-")
        self.homes.append(home)
        probeDir = os.path.join(home, "Mod", "TaskCardProbe")
        os.makedirs(probeDir)
        with open(os.path.join(probeDir, "InitGui.py"), "w", encoding="utf-8") as f:
            f.write(PROBE)
        if userCfg is not None:
            with open(os.path.join(home, "user.cfg"), "w", encoding="utf-8") as f:
                f.write(userCfg)
        out = os.path.join(home, "probe.txt")
        env = dict(os.environ)
        env["FREECAD_USER_HOME"] = home
        env["FC_TASKCARD_PROBE_OUT"] = out
        env.setdefault("QT_QPA_PLATFORM", "offscreen")
        subprocess.run(
            [exe], env=env, timeout=300, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        self.assertTrue(os.path.isfile(out), "the probe didn't report")
        with open(out, encoding="utf-8") as f:
            probe = dict(line.rstrip("\n").split("=", 1) for line in f if "=" in line)
        self.assertNotIn("error", probe, probe.get("error"))
        return probe

    def assertCard(self, probe, transparent):
        """No Tasks widget and no edge hint with no dialog open; each dialog shown in the
        overlay with one title that doesn't fold; none left after it closes."""
        hidden = "overlay,False,False,%s" % transparent
        self.assertEqual(probe.get("idle"), hidden, "a Tasks widget with no dialog open")
        for name in DIALOGS:
            self.assertEqual(
                probe.get(name + ".open"),
                "overlay,True,False,%s;headers=1;folds=False" % transparent,
                name,
            )
            self.assertEqual(probe.get(name + ".closed"), hidden, name + ": left behind")

    def testNewSettingsFolderGetsAnOpaqueCard(self):
        """The first-start pack: the Tasks overlay is opaque."""
        self.assertCard(self.runProbe(), transparent=False)

    def testExistingTransparentOverlayIsHiddenWhenIdle(self):
        """A settings folder from before C1 keeps its transparent overlay (S1's reset turns it
        off), but it too is hidden with no dialog open."""
        self.assertCard(self.runProbe(EXISTING_CFG), transparent=True)
